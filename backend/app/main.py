"""chikitsa -- a clinical records assistant.

Authorization lives in :mod:`app.scoping`, not in a prompt. Safety lives in
:mod:`app.agent.guardrails`, and fails closed. Whether the answer is actually
about the person who was asked for lives in :mod:`app.agent.grounding`.
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import agent, auth, clinic, health

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

# Fails here rather than on the first request, so a misconfigured deployment
# does not look healthy until someone signs in.
settings.resolved_secret()

app = FastAPI(
    title="chikitsa API",
    description="Clinical records assistant with scoped tool calling.",
    version="1.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

# In development, accept localhost on any port. Vite silently moves to 5174
# when 5173 is taken, and a blocked preflight surfaces in the browser as a
# network error -- so a fresh clone reports "the backend isn't running" while
# the backend is running perfectly. Production keeps the explicit list.
_cors: dict = {"allow_origins": settings.origins}
if settings.debug:
    _cors = {"allow_origin_regex": r"https?://(localhost|127\.0\.0\.1)(:\d+)?"}

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    **_cors,
)

app.include_router(auth.router)
app.include_router(clinic.router)
app.include_router(agent.router)
app.include_router(health.router)


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {
        "service": "chikitsa",
        "docs": "/api/docs",
        "health": "/api/health/",
    }
