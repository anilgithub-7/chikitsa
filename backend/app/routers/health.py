import httpx
from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.agent import llm
from app.config import settings
from app.deps import DbSession
from app.schemas import HealthOut

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health/", response_model=HealthOut)
def health(db: DbSession, response: Response) -> HealthOut:
    """Readiness, including whether the models the agent needs are reachable.

    A missing guard model is a failure, not a warning: the agent refuses every
    request without one, so reporting the service healthy would be a lie.

    The provider is whatever ``MODEL_PROVIDER`` says, so this checks the one
    actually in use rather than assuming a local Ollama.
    """
    checks = {"database": "error", "provider": "unknown",
              "chat_model": "unknown", "guard_model": "unknown"}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["database"] = f"error: {exc}"

    provider = llm.provider_name()
    try:
        names = _available_models(provider)
        checks["provider"] = "ok"
        # A provider that does not list models is not a failure; it just means
        # the only way to learn a model is missing is to call it.
        if names is None:
            checks["chat_model"] = checks["guard_model"] = "unverified"
        else:
            checks["chat_model"] = "ok" if settings.chat_model in names else "missing"
            checks["guard_model"] = "ok" if settings.guard_model in names else "missing"
    except Exception as exc:  # noqa: BLE001
        checks["provider"] = f"error: {exc}"
        checks["chat_model"] = checks["guard_model"] = "unknown"

    if not all(v in ("ok", "unverified") for v in checks.values()):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthOut(**checks)


def _available_models(provider: str) -> set[str] | None:
    """Model ids the provider reports, or None if it will not say."""
    if provider == llm.OLLAMA:
        import ollama

        listed = ollama.Client(host=settings.ollama_host, timeout=5).list()
        return {m.get("name") or m.get("model", "") for m in listed.get("models", [])}

    if provider == llm.OPENAI:
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        url = settings.openai_base_url.rstrip("/") + "/models"
        reply = httpx.get(
            url,
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            timeout=5,
        )
        if reply.status_code >= 400:
            raise RuntimeError(f"provider returned HTTP {reply.status_code}")
        return {m.get("id", "") for m in (reply.json().get("data") or [])}

    raise RuntimeError(f"unknown model provider {provider!r}")
