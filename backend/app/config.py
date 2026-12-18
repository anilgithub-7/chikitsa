"""Settings, read from the environment.

There is no fallback that writes a generated secret to disk. A key sitting in
the working tree is one `git add .` away from being published, and a published
key has to be rotated, not deleted.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BASE_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    secret_key: str = ""
    debug: bool = False

    database_url: str = f"sqlite:///{BASE_DIR / 'chikitsa.db'}"

    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174"
    )

    # "ollama" runs the models on this machine; "openai" talks to any
    # OpenAI-compatible endpoint (Groq, OpenRouter, Together, OpenAI). The
    # second is what makes the backend deployable: the two local models are
    # ~3.5 GB of weights and no free host will run them.
    model_provider: str = "ollama"

    ollama_host: str = "http://localhost:11434"
    openai_base_url: str = "https://api.groq.com/openai/v1"
    openai_api_key: str = ""

    chat_model: str = "qwen2.5:3b-instruct"
    guard_model: str = "llama-guard3:1b"
    # Reads a photographed prescription. Its output is always a draft a
    # clinician must verify, never a clinical record, so a small model is an
    # acceptable trade here in a way it would not be if it wrote directly.
    vision_model: str = "qwen2.5vl:3b"
    guard_timeout: float = 45.0
    ocr_timeout: float = 180.0
    # A phone photo is 2-5 MB. Ten leaves room without inviting someone to
    # post a video.
    max_upload_mb: int = 10
    agent_timeout: float = 60.0
    max_tool_calls: int = 5

    # Signing up as a clinician grants read access to other people's
    # medical records, so it cannot be self-asserted. A clinic issues this
    # code out of band; empty means clinician self-signup is closed, which
    # is the correct default for a deployment nobody has configured.
    clinician_signup_code: str = ""

    token_ttl_hours: int = 12
    agent_rate_per_minute: int = 20
    auth_rate_per_minute: int = 10

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def resolved_secret(self) -> str:
        if self.secret_key:
            return self.secret_key
        if not self.debug:
            raise RuntimeError(
                "SECRET_KEY is not set. Copy .env.example to .env and set it; see "
                "the README. Refusing to start with a guessable key."
            )
        return "dev-only-insecure-key-not-for-deployment"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
