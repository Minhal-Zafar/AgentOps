"""Chat model setup. Only Gemini: Groq was dropped because its free tier (8k tokens/minute) needs a trimmed context."""
import os

from dotenv import load_dotenv

load_dotenv()

DEFAULTS = {"gemini": "gemini-3.5-flash-lite"}  # full Flash gave 503s on the free tier


def resolve_model(provider: str, model: str | None = None) -> str:
    return model or os.getenv(f"{provider.upper()}_MODEL") or DEFAULTS[provider]


def get_llm(provider: str = "gemini", model: str | None = None):
    model = resolve_model(provider, model)
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        from .memory import RedisRateLimiter

        # free tier allows 15 requests/minute per model, counted across all our processes
        rpm = float(os.getenv("GEMINI_RPM", "14"))
        return ChatGoogleGenerativeAI(model=model, google_api_key=os.environ["GEMINI_API_KEY"],
                                      temperature=0, max_retries=4, timeout=120,
                                      rate_limiter=RedisRateLimiter(f"gemini:{model}", rpm))
    raise ValueError(f"unknown provider {provider}")
