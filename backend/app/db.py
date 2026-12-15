"""Engine, session factory, and the FastAPI dependency that hands one out.

``check_same_thread`` is off for SQLite because TestClient and uvicorn both
touch the connection from more than one thread; ``StaticPool`` keeps an
in-memory test database alive across those threads instead of giving each one
an empty one.
"""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings


class Base(DeclarativeBase):
    pass


def normalise_url(url: str) -> str:
    """Make a hosting provider's connection string usable by SQLAlchemy.

    Render, Heroku and several others hand out ``postgres://``. SQLAlchemy
    removed that alias, so it fails at import with "Can't load plugin:
    sqlalchemy.dialects:postgres" -- a boot crash, several deploys in, that
    looks nothing like the misspelling it is. ``postgresql://`` alone is also
    not enough here: the driver installed is psycopg 3, and the bare prefix
    selects psycopg2.
    """
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def build_engine(url: str | None = None):
    url = normalise_url(url or settings.database_url)
    if url.startswith("sqlite"):
        in_memory = ":memory:" in url
        return create_engine(
            url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool if in_memory else None,
            future=True,
        )
    # Postgres: recycle before the usual 8-hour server timeout, and check a
    # connection is alive rather than handing out a dead one from the pool.
    return create_engine(url, pool_pre_ping=True, pool_recycle=1800, future=True)


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
