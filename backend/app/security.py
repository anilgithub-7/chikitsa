"""Passwords and bearer tokens.

Argon2id for passwords: the 2015 Password Hashing Competition winner, and
memory-hard, which a GPU cannot parallelise away the way it can with PBKDF2.

Tokens are random, opaque, and stored as a SHA-256 hash. Storing them in the
clear would mean a database read hands over working credentials -- the same
reason a password is not stored in the clear. The hash needs no salt or work
factor because the input is already 256 bits of entropy, so there is nothing
to guess.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AuthToken, User

_hasher = PasswordHasher()

# Verified on every failed lookup so that a missing username and a wrong
# password take the same time. Without it, response timing tells an attacker
# which usernames exist.
_DUMMY_HASH = _hasher.hash("timing-equalisation-placeholder")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        # Still do the work, then fail.
        try:
            _hasher.verify(_DUMMY_HASH, password)
        except Exception:  # noqa: BLE001
            pass
        return False
    try:
        _hasher.verify(password_hash, password)
        return True
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        # InvalidHashError subclasses ValueError, not VerificationError, so it
        # has to be named explicitly or a corrupt hash becomes a 500.
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def authenticate(db: Session, username: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        verify_password(password, None)   # equalise timing
        return None
    if not verify_password(password, user.password_hash):
        return None
    if not user.is_active:
        return None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        db.commit()
    return user


# --- tokens ---------------------------------------------------------------


def _digest(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue_token(db: Session, user: User) -> tuple[str, datetime]:
    raw = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(hours=settings.token_ttl_hours)
    db.add(AuthToken(token_hash=_digest(raw), user_id=user.id, expires_at=expires))
    db.commit()
    return raw, expires


def resolve_token(db: Session, raw: str) -> User | None:
    """Look a token up, rejecting one that has expired.

    The hash is compared in constant time even though it is looked up by
    index, so a near-miss cannot be distinguished by timing.
    """
    if not raw:
        return None
    digest = _digest(raw)
    record = db.scalar(select(AuthToken).where(AuthToken.token_hash == digest))
    if record is None:
        return None
    if not hmac.compare_digest(record.token_hash, digest):
        return None

    expires = record.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= datetime.now(timezone.utc):
        db.delete(record)
        db.commit()
        return None

    return record.user if record.user and record.user.is_active else None


def revoke_tokens(db: Session, user: User) -> int:
    records = db.scalars(select(AuthToken).where(AuthToken.user_id == user.id)).all()
    for record in records:
        db.delete(record)
    db.commit()
    return len(records)
