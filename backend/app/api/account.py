"""Signup and the user's own limits. Login happens between the browser and Supabase."""

import logging

import httpx
from fastapi import APIRouter, HTTPException

from app.api.deps import ServicesDep, UserDep
from app.api.schemas import Me, Signup
from app.auth.supabase import SignupError
from app.database.users import LimitError

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/auth/signup", status_code=201)
async def sign_up(body: Signup, services: ServicesDep) -> dict[str, str]:
    if not services.signups.allow():
        raise HTTPException(429, "Too many signups right now. Please try again later.")
    try:
        await services.users.sign_up(
            body.email, lambda: services.admin.create_user(body.email, body.password)
        )
    except LimitError as error:
        raise HTTPException(403, str(error)) from error
    except SignupError as error:
        raise HTTPException(409, str(error)) from error
    except httpx.HTTPError as error:
        logger.exception("Supabase did not create the user")
        raise HTTPException(502, "The account could not be created. Please try again.") from error
    return {"email": body.email}


@router.get("/me")
async def me(user: UserDep, services: ServicesDep) -> Me:
    return Me(
        email=user.email,
        reports_left_today=await services.users.reports_left(user.id),
        daily_limit=services.settings.daily_reports_per_user,
    )
