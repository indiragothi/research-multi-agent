import time
import uuid
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.auth.supabase import SignupError, SupabaseAdmin
from app.auth.tokens import InvalidTokenError, TokenVerifier
from app.config import Settings

pytestmark = pytest.mark.anyio

URL = "https://project.supabase.co"
KEY = ec.generate_private_key(ec.SECP256R1())
USER_ID = uuid.uuid4()


def token(key=KEY, algorithm="ES256", **changes) -> str:
    claims = {
        "sub": str(USER_ID),
        "email": "a@example.com",
        "aud": "authenticated",
        "iss": f"{URL}/auth/v1",
        "exp": time.time() + 60,
    }
    return jwt.encode({**claims, **changes}, key, algorithm=algorithm)


@pytest.fixture
def verifier() -> TokenVerifier:
    result = TokenVerifier(URL)
    public = SimpleNamespace(key=KEY.public_key())
    result._keys = SimpleNamespace(get_signing_key_from_jwt=lambda _: public)
    return result


async def test_valid_token(verifier) -> None:
    user = await verifier.verify(token())
    assert (user.id, user.email) == (USER_ID, "a@example.com")


@pytest.mark.parametrize(
    "bad",
    [
        token(exp=time.time() - 60),
        token(aud="anon"),
        token(iss="https://other.supabase.co/auth/v1"),
        token(key=ec.generate_private_key(ec.SECP256R1())),
        token(key="x" * 32, algorithm="HS256"),
        token(key=None, algorithm="none"),
        token(sub="not-an-id"),
        "nonsense",
    ],
)
async def test_bad_tokens_are_refused(verifier, bad) -> None:
    with pytest.raises(InvalidTokenError):
        await verifier.verify(bad)


def admin(response: httpx.Response) -> SupabaseAdmin:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: response))
    settings = Settings(_env_file=None, supabase_url=URL, supabase_secret_key="secret")
    return SupabaseAdmin(settings, client)


async def test_create_user() -> None:
    created = admin(httpx.Response(200, json={"id": str(USER_ID)}))
    assert await created.create_user("a@example.com", "password") == USER_ID
    used = admin(httpx.Response(422, json={"error_code": "email_exists"}))
    with pytest.raises(SignupError, match="already"):
        await used.create_user("a@example.com", "password")
    broken = admin(httpx.Response(500))
    with pytest.raises(httpx.HTTPStatusError):
        await broken.create_user("a@example.com", "password")
