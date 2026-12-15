"""Connection-string normalisation.

Every one of these is a real string a hosting provider hands out, and each
failure mode is a crash at boot rather than a clear error.
"""

import pytest

from app.db import normalise_url


@pytest.mark.parametrize("given,expected", [
    # Render and Heroku hand out this one; SQLAlchemy dropped the alias.
    ("postgres://u:p@h:5432/d", "postgresql+psycopg://u:p@h:5432/d"),
    # Correct scheme, but the bare prefix selects psycopg2, which is not
    # installed here.
    ("postgresql://u:p@h:5432/d", "postgresql+psycopg://u:p@h:5432/d"),
    # Already right: must not be mangled into a double prefix.
    ("postgresql+psycopg://u:p@h/d", "postgresql+psycopg://u:p@h/d"),
    # SQLite is left alone entirely.
    ("sqlite:///./chikitsa.db", "sqlite:///./chikitsa.db"),
    ("sqlite://", "sqlite://"),
])
def test_urls_normalise(given, expected):
    assert normalise_url(given) == expected


def test_normalising_twice_changes_nothing():
    once = normalise_url("postgres://u:p@h/d")
    assert normalise_url(once) == once


def test_a_password_containing_the_scheme_is_not_corrupted():
    url = "postgres://user:postgres://weird@host/db"
    assert normalise_url(url).startswith("postgresql+psycopg://user:")
    assert normalise_url(url).endswith("@host/db")
