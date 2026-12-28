import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api.deps import Services, get_services
from app.api.schemas import RunSummary
from app.auth.supabase import SignupError
from app.auth.tokens import AuthUser, InvalidTokenError
from app.config import Settings
from app.database.users import LimitError
from app.main import app

ALICE = AuthUser(uuid.uuid4(), "alice@example.com")
BOB = AuthUser(uuid.uuid4(), "bob@example.com")
QUESTION = {"question": "Does RAG reduce hallucinations?"}


class Backend:
    """Stands in for the database, Supabase and the background runs."""

    def __init__(self) -> None:
        self.owners: dict[uuid.UUID, uuid.UUID] = {}
        self.waiting: set[uuid.UUID] = set()
        self.approved: list[list[str]] = []
        self.full = False
        self.known = {ALICE.id, BOB.id}

    async def verify(self, token):
        users = {"alice": ALICE, "bob": BOB}
        if token not in users:
            raise InvalidTokenError
        return users[token]

    async def create_user(self, email, password):
        if email == "used@example.com":
            raise SignupError("This email already has an account.")
        return uuid.uuid4()

    async def exists(self, user_id):
        return user_id in self.known

    async def join(self, user_id, email):
        if self.full:
            raise LimitError("All places are taken.")
        self.known.add(user_id)

    async def sign_up(self, email, create):
        if self.full:
            raise LimitError("All places are taken.")
        await create()

    async def start_report(self, user_id, question):
        if self.full:
            raise LimitError("You have used all your reports for today.")
        run_id = uuid.uuid4()
        self.owners[run_id] = user_id
        self.waiting.add(run_id)
        return run_id

    async def reports_left(self, user_id):
        return 2

    async def status(self, run_id, user_id):
        return "awaiting_approval" if self.owners.get(run_id) == user_id else None

    async def run(self, run_id, user_id):
        return None

    async def runs(self, user_id):
        now = datetime.now(UTC)
        return [
            RunSummary(id=i, question="q", status="done", created_at=now, finished_at=now)
            for i, owner in self.owners.items()
            if owner == user_id
        ]

    async def approve(self, run_id, user_id):
        found = run_id in self.waiting
        self.waiting.discard(run_id)
        return found

    async def delete(self, run_id, user_id):
        del self.owners[run_id]

    # run manager
    def plan(self, run_id, question): ...

    def research(self, run_id, sub_questions):
        self.approved.append(sub_questions)

    async def settle(self, run_id): ...

    async def forget(self, run_id): ...

    async def watch(self, run_id):
        yield {"step": "plan", "message": "Planning\nnow"}
        yield None


@pytest.fixture
def backend():
    fake = Backend()
    settings = Settings(_env_file=None, signup_attempts_per_hour=3)
    services = Services(settings, fake, fake, fake, fake, fake)
    app.dependency_overrides[get_services] = lambda: services
    yield fake
    app.dependency_overrides.clear()


client = TestClient(app)
AS_ALICE = {"Authorization": "Bearer alice"}
AS_BOB = {"Authorization": "Bearer bob"}


def start() -> str:
    response = client.post("/runs", json=QUESTION, headers=AS_ALICE)
    assert response.status_code == 201
    return response.json()["id"]


def test_routes_need_a_login(backend) -> None:
    run = f"/runs/{uuid.uuid4()}"
    routes = [("GET", "/me"), ("GET", "/runs"), ("POST", "/runs"), ("GET", run), ("DELETE", run)]
    routes += [("POST", f"{run}/approve"), ("GET", f"{run}/events")]
    for method, path in routes:
        assert client.request(method, path).status_code == 401, path
        headers = {"Authorization": "Bearer wrong"}
        assert client.request(method, path, headers=headers).status_code == 401, path


def test_another_users_run_does_not_exist(backend) -> None:
    run = f"/runs/{start()}"
    body = {"sub_questions": ["What is RAG?"]}
    assert client.get(run, headers=AS_BOB).status_code == 404
    assert client.get(f"{run}/events", headers=AS_BOB).status_code == 404
    assert client.post(f"{run}/approve", json=body, headers=AS_BOB).status_code == 404
    assert client.delete(run, headers=AS_BOB).status_code == 404
    assert client.get("/runs", headers=AS_BOB).json() == []
    assert len(client.get("/runs", headers=AS_ALICE).json()) == 1
    assert client.delete(run, headers=AS_ALICE).status_code == 204


def test_a_report_can_be_approved_once(backend) -> None:
    path = f"/runs/{start()}/approve"
    assert client.post(path, json={"sub_questions": []}, headers=AS_ALICE).status_code == 422
    body = {"sub_questions": ["  What is RAG?  "]}
    assert client.post(path, json=body, headers=AS_ALICE).status_code == 202
    assert client.post(path, json=body, headers=AS_ALICE).status_code == 409
    assert backend.approved == [["What is RAG?"]]


def test_progress_stream(backend) -> None:
    text = client.get(f"/runs/{start()}/events", headers=AS_ALICE).text
    clock, _, rest = text.partition("\n\n")
    assert clock.startswith('event: clock\ndata: {"now": ')
    assert rest == (
        'event: progress\ndata: {"step": "plan", "message": "Planning\\nnow"}\n\n'
        ": waiting\n\n"
        'event: end\ndata: {"status": "awaiting_approval"}\n\n'
    )


def test_limits_give_a_clear_message(backend) -> None:
    backend.full = True
    response = client.post("/runs", json=QUESTION, headers=AS_ALICE)
    assert (response.status_code, "reports" in response.json()["detail"]) == (429, True)
    new = {"email": "New@Example.com", "password": "long enough"}
    assert client.post("/auth/signup", json=new).status_code == 403
    # An account that was made in Supabase also needs a free place.
    backend.known.discard(BOB.id)
    assert client.get("/me", headers=AS_BOB).status_code == 403


def test_signup(backend) -> None:
    new = {"email": "New@Example.com", "password": "long enough"}
    response = client.post("/auth/signup", json=new)
    assert (response.status_code, response.json()) == (201, {"email": "new@example.com"})
    used = {**new, "email": "used@example.com"}
    assert client.post("/auth/signup", json=used).status_code == 409
    assert client.post("/auth/signup", json={**new, "password": "short"}).status_code == 422
    assert client.post("/auth/signup", json=new).status_code == 201
    assert client.post("/auth/signup", json=new).status_code == 429
    assert client.get("/me", headers=AS_ALICE).json()["reports_left_today"] == 2
