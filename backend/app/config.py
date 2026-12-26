"""Settings read from environment variables and the local .env file."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    # Connections and keys
    database_url: SecretStr | None = None
    google_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    # A public address, such as the GitHub repo. Wikipedia search is off without it.
    wikipedia_contact: str | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    frontend_origin: str = "http://localhost:5173"

    # Models. Names starting with "gemini" go to Google, all others go to Groq.
    planner_model: str = "openai/gpt-oss-20b"
    extractor_model: str = "gemini-3.5-flash-lite"
    writer_model: str = "openai/gpt-oss-120b"
    verifier_model: str = "gemini-3.1-flash-lite"
    fallback_model: str = "qwen/qwen3.8-27b"
    verifier_fallback_model: str = "gemini-3.5-flash-lite"
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 1024

    # LLM limits
    groq_max_request_tokens: int = 7000
    max_output_tokens: int = 2500
    llm_max_attempts: int = 3
    llm_max_wait_seconds: float = 65


@lru_cache
def get_settings() -> Settings:
    return Settings()
