"""Configuration loading and provider resolution."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SYSTEM_PROMPT = "You are a helpful, concise, and friendly AI assistant."


@dataclass(frozen=True)
class Settings:
    """Application runtime settings loaded from environment variables."""

    provider: str
    gemini_api_key: str
    gemini_model: str
    openai_api_key: str
    openai_model: str
    openai_base_url: str
    anthropic_api_key: str
    anthropic_model: str
    system_prompt: str
    access_password: str
    db_path: Path


def load_settings() -> Settings:
    """Load settings from `.env` and process environment variables."""
    env_file = os.getenv("CHATBOT_ENV_FILE")
    load_dotenv(env_file if env_file else BASE_DIR / ".env", override=False)

    db_env = os.getenv("CHATBOT_DB_PATH")
    db_path = Path(db_env) if db_env else BASE_DIR / "data" / "chatbot.db"

    return Settings(
        provider=os.getenv("CHATBOT_PROVIDER", "auto").strip().lower() or "auto",
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
        openai_base_url=(
            os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
            or "https://api.openai.com/v1"
        ),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(),
        anthropic_model=(
            os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514").strip()
            or "claude-sonnet-4-20250514"
        ),
        system_prompt=os.getenv("CHATBOT_SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT).strip()
        or DEFAULT_SYSTEM_PROMPT,
        access_password=os.getenv("CHATBOT_ACCESS_PASSWORD", "").strip(),
        db_path=db_path,
    )


def resolve_provider(
    requested_provider: str | None,
    settings: Settings,
    api_key_override: str | None = None,
) -> str:
    """Determine the concrete provider (`gemini`, `openai`, `claude`, or `demo`)."""
    choice = (requested_provider or settings.provider or "auto").strip().lower()
    if choice in {"gemini", "openai", "claude", "demo"}:
        return choice
    if api_key_override:
        if api_key_override.startswith("sk-ant-"):
            return "claude"
        return "openai" if api_key_override.startswith("sk-") else "gemini"
    if settings.gemini_api_key:
        return "gemini"
    if settings.openai_api_key:
        return "openai"
    if settings.anthropic_api_key:
        return "claude"
    return "demo"


def default_model_for(provider: str, settings: Settings) -> str:
    """Return the configured default model name for a provider."""
    if provider == "gemini":
        return settings.gemini_model
    if provider == "openai":
        return settings.openai_model
    if provider == "claude":
        return settings.anthropic_model
    return "demo-assistant"
