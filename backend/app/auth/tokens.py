"""Check the access token that Supabase gives to a logged-in user."""

import asyncio
import uuid
from dataclasses import dataclass

import jwt

# Only public-key signatures. Accepting a shared-secret algorithm here would let anyone
# sign a token with the public key.
ALGORITHMS = ["ES256", "RS256"]


class InvalidTokenError(Exception):
    pass


@dataclass(frozen=True)
class AuthUser:
    id: uuid.UUID
    email: str


class TokenVerifier:
    def __init__(self, supabase_url: str) -> None:
        self._issuer = f"{supabase_url.rstrip('/')}/auth/v1"
        # Downloads the public keys once and keeps them, so most checks need no network.
        self._keys = jwt.PyJWKClient(f"{self._issuer}/.well-known/jwks.json", timeout=10)

    async def verify(self, token: str) -> AuthUser:
        """Raises InvalidTokenError, or PyJWKClientConnectionError if Supabase is not reachable."""
        try:
            key = await asyncio.to_thread(self._keys.get_signing_key_from_jwt, token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=ALGORITHMS,
                audience="authenticated",
                issuer=self._issuer,
                options={"require": ["exp", "sub"]},
            )
            return AuthUser(uuid.UUID(claims["sub"]), claims["email"])
        except jwt.PyJWKClientConnectionError:
            raise
        except (jwt.PyJWTError, KeyError, ValueError) as error:
            raise InvalidTokenError(type(error).__name__) from error
