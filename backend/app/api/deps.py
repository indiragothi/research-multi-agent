"""Things that the routes need."""

import logging
from collections import deque
from dataclasses import dataclass, field
from time import monotonic
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.agent.manager import RunManager
from app.auth.supabase import SupabaseAdmin
from app.auth.tokens import AuthUser, InvalidTokenError, TokenVerifier
from app.config import Settings
from app.database.history import HistoryRepository
from app.database.users import LimitError, UserRepository

logger = logging.getLogger(__name__)


class RateLimit:
    """At most `limit` attempts per hour for everyone together.

    An address based limit is easy to avoid, because a client can invent its forwarded address.
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._times: deque[float] = deque()

    def allow(self) -> bool:
        now = monotonic()
        while self._times and self._times[0] < now - 3600:
            self._times.popleft()
        if len(self._times) >= self._limit:
            return False
        self._times.append(now)
        return True


@dataclass
class Services:
    settings: Settings
    tokens: TokenVerifier
    admin: SupabaseAdmin
    users: UserRepository
    history: HistoryRepository
    manager: RunManager
    signups: RateLimit = field(init=False)

    def __post_init__(self) -> None:
        self.signups = RateLimit(self.settings.signup_attempts_per_hour)


def get_services(request: Request) -> Services:
    return request.app.state.services


ServicesDep = Annotated[Services, Depends(get_services)]
bearer = HTTPBearer(auto_error=False)


async def current_user(
    services: ServicesDep,
    header: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> AuthUser:
    if header is None:
        raise HTTPException(401, "Please log in.")
    try:
        user = await services.tokens.verify(header.credentials)
    except InvalidTokenError as error:
        raise HTTPException(401, "Your login has expired. Please log in again.") from error
    except jwt.PyJWKClientConnectionError as error:
        logger.exception("cannot load the public keys")
        raise HTTPException(503, "Login cannot be checked right now.") from error
    if not await services.users.exists(user.id):
        try:
            await services.users.join(user.id, user.email)
        except LimitError as error:
            raise HTTPException(403, str(error)) from error
    return user


UserDep = Annotated[AuthUser, Depends(current_user)]
