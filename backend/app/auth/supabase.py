"""Create accounts through Supabase's admin API. Public signup is turned off there."""

import uuid

import httpx

from app.config import Settings


class SignupError(Exception):
    """The message is shown to the user."""


class SupabaseAdmin:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        if settings.supabase_url is None or settings.supabase_secret_key is None:
            raise RuntimeError("SUPABASE_URL and SUPABASE_SECRET_KEY must be set")
        self._url = f"{settings.supabase_url.rstrip('/')}/auth/v1/admin/users"
        self._key = settings.supabase_secret_key.get_secret_value()
        self._client = client

    async def create_user(self, email: str, password: str) -> uuid.UUID:
        response = await self._client.post(
            self._url,
            headers={"apikey": self._key, "Authorization": f"Bearer {self._key}"},
            json={"email": email, "password": password, "email_confirm": True},
            timeout=15,
        )
        if response.status_code == 422:
            code = response.json().get("error_code")
            if code == "email_exists":
                raise SignupError("This email already has an account. Please log in.")
            if code == "weak_password":
                raise SignupError("This password is too weak. Please choose another one.")
            raise SignupError("This email or password was not accepted.")
        response.raise_for_status()
        return uuid.UUID(response.json()["id"])
