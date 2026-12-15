# Backend image. Render, Fly, Cloud Run and a plain `docker run` all work from
# this; nothing in it is host-specific.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first, so a code change does not reinstall them.
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY backend /app/backend
WORKDIR /app/backend

# Render and Cloud Run both inject PORT; 8000 is the fallback for local runs.
ENV PORT=8000
EXPOSE 8000

# Migrations run at start rather than at build: the build has no database.
CMD ["sh", "-c", "python -m alembic upgrade head && exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
