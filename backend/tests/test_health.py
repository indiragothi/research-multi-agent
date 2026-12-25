from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app

client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_deps_without_keys_reports_what_is_missing() -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, database_url=None, nvidia_api_key=None
    )
    try:
        response = client.get("/health/deps")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json() == {
        "database": "DATABASE_URL is not set",
        "embedding": "NVIDIA_API_KEY is not set",
    }
