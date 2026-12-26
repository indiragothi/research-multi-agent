"""Build a LangChain chat model that returns a validated Pydantic object."""

from langchain_core.runnables import Runnable
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from pydantic import BaseModel

from app.config import Settings


def is_gemini(model: str) -> bool:
    return model.startswith("gemini")


def structured_model(model: str, schema: type[BaseModel], settings: Settings) -> Runnable:
    """The result is a dict with `raw`, `parsed` and `parsing_error`.

    Retries are off here because the LLM runner handles them.
    """
    if is_gemini(model):
        if settings.google_api_key is None:
            raise RuntimeError("GOOGLE_API_KEY is not set")
        chat = ChatGoogleGenerativeAI(
            model=model,
            api_key=settings.google_api_key,
            max_output_tokens=settings.max_output_tokens,
            max_retries=1,
            timeout=60,
        )
    else:
        if settings.groq_api_key is None:
            raise RuntimeError("GROQ_API_KEY is not set")
        chat = ChatGroq(
            model=model,
            api_key=settings.groq_api_key,
            max_tokens=settings.max_output_tokens,
            max_retries=0,
            timeout=60,
            # Thinking tokens count against the small Groq limit.
            reasoning_effort="low" if "gpt-oss" in model else None,
        )
    return chat.with_structured_output(schema, method="json_schema", include_raw=True)
