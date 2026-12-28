"""Settings read from environment variables and the local .env file."""

import os
from functools import lru_cache
from typing import Self

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    # Connections and keys
    database_url: SecretStr | None = None
    google_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    # Optional. Paper search works without a key, but with a small daily limit for each IP address.
    openalex_api_key: SecretStr | None = None
    # A public address, such as the GitHub repo. Wikipedia search is off without it.
    wikipedia_contact: str | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    frontend_origin: str = "http://localhost:5173"
    supabase_url: str | None = None
    supabase_secret_key: SecretStr | None = None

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

    # Limits for one report
    min_sub_questions: int = 3
    max_sub_questions: int = 5
    max_sources_per_sub_question: int = 5
    max_quotes_per_search: int = 5
    max_chunks_per_report: int = 60
    max_search_rounds: int = 2
    max_llm_calls: int = 20
    # write 1, verify 4, rewrite 1, verify again 2, conflicts 1. Long reports need all of these, so
    # the two checks of the conflicts are skipped if no calls are left.
    calls_reserved_for_writing: int = 9
    max_run_seconds: float = 600
    seconds_reserved_for_writing: float = 180

    # Limits for users
    max_users: int = 10
    daily_reports_per_user: int = 3
    global_daily_reports: int = 8
    day_timezone: str = "Asia/Kolkata"
    signup_attempts_per_hour: int = 20
    # The free model limits are shared, so more reports at once would only slow each other down.
    max_parallel_reports: int = 2
    retention_days: int = 7

    # Tracing
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "research-agent"

    @model_validator(mode="after")
    def verifier_is_independent(self) -> Self:
        writers = {self.writer_model, self.fallback_model}
        if writers & {self.verifier_model, self.verifier_fallback_model}:
            raise ValueError("a model must not check claims that it may have written")
        return self


def configure_tracing(settings: Settings) -> None:
    """LangSmith reads environment variables only, so pass the values from .env on to it."""
    enabled = settings.langsmith_tracing and settings.langsmith_api_key is not None
    os.environ["LANGSMITH_TRACING"] = str(enabled).lower()
    if enabled:
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key.get_secret_value()
        os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project


@lru_cache
def get_settings() -> Settings:
    return Settings()
