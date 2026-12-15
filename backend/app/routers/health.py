from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.config import settings
from app.deps import DbSession
from app.schemas import HealthOut

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health/", response_model=HealthOut)
def health(db: DbSession, response: Response) -> HealthOut:
    """Readiness, including whether the models the agent needs are present.

    A missing guard model is a failure, not a warning: the agent refuses every
    request without one, so reporting the service healthy would be a lie.
    """
    checks = {"database": "error", "ollama": "unknown",
              "chat_model": "unknown", "guard_model": "unknown"}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["database"] = f"error: {exc}"

    try:
        import ollama

        listed = ollama.Client(host=settings.ollama_host, timeout=5).list()
        names = {m.get("name") or m.get("model", "") for m in listed.get("models", [])}
        checks["ollama"] = "ok"
        checks["chat_model"] = "ok" if settings.chat_model in names else "missing"
        checks["guard_model"] = "ok" if settings.guard_model in names else "missing"
    except Exception as exc:  # noqa: BLE001
        checks["ollama"] = f"error: {exc}"
        checks["chat_model"] = checks["guard_model"] = "unknown"

    if not all(v == "ok" for v in checks.values()):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthOut(**checks)
