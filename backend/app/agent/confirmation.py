"""Human confirmation for a tool that changes the database.

The problem this solves is narrow and real. A model that can call
``write_prescription`` will eventually call it because a sentence was
ambiguous -- "she's still on the salbutamol, two puffs" read as an
instruction rather than as history. Scoping does not help here: the doctor
*is* entitled to write that prescription, so every authorization check passes
and the wrong record is created correctly.

So a mutating tool is **proposed, not executed**. The orchestrator stops at
the first one, describes it in a sentence, and hands back a token. Nothing
reaches the database until a person sends that token back.

Two design notes worth defending:

*The confirmed action runs mechanically, not through the model again.* The
token names the tool and the arguments, and :mod:`app.routers.agent` calls
the handler directly with the session's own scope. Giving the model a second
turn after a person has agreed to a specific action would let it agree to a
different one.

*The token is signed, not stored.* It carries ``{user, tool, arguments,
expiry}`` under an HMAC of ``SECRET_KEY``, so tampering with the dosage
invalidates it, and a token issued to one account cannot be replayed by
another. What signing alone does not prevent is the same user replaying their
own token inside its five-minute life. That is deliberate rather than
overlooked: the handlers are the backstop -- a second ``record_diagnosis``
hits the unique constraint on the visit, a second ``book_appointment`` hits
the slot index, and ``complete_appointment`` is idempotent. A stored
nonce table would close it properly and is the right next step if these grow
to include something genuinely not idempotent.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any

from app.config import settings

#: Long enough to read the proposal and decide; short enough that a token
#: found later in a log is of no use.
TTL_SECONDS = 300


class ConfirmationError(Exception):
    """The token is absent, altered, expired, or for someone else."""


@dataclass(frozen=True)
class PendingAction:
    """A write the agent wants to make, and has not made."""

    tool: str
    arguments: dict[str, Any]
    summary: str
    token: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "arguments": self.arguments,
            "summary": self.summary,
            "token": self.token,
        }


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: bytes) -> str:
    return _b64(hmac.new(settings.secret_key.encode(), body, hashlib.sha256).digest())


def issue(user_id: int, tool: str, arguments: dict[str, Any]) -> str:
    """Sign a proposal. ``sort_keys`` so the same proposal signs identically."""
    payload = {
        "u": user_id,
        "t": tool,
        "a": arguments,
        "x": int(time.time()) + TTL_SECONDS,
    }
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return f"{_b64(body)}.{_sign(body)}"


def redeem(token: str, user_id: int) -> tuple[str, dict[str, Any]]:
    """Verify a token and return ``(tool, arguments)``.

    Every failure raises, and none of them says which failure it was. A
    confirmation flow that distinguishes "expired" from "not yours" tells an
    attacker which half of a guess was right.
    """
    try:
        encoded_body, signature = str(token or "").split(".", 1)
        body = _unb64(encoded_body)
    except (ValueError, AttributeError, base64.binascii.Error):
        raise ConfirmationError("that confirmation is no longer valid")

    # compare_digest, not ==: a plain comparison leaks the signature one byte
    # at a time through how long it takes to fail.
    if not hmac.compare_digest(_sign(body), signature):
        raise ConfirmationError("that confirmation is no longer valid")

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise ConfirmationError("that confirmation is no longer valid")

    if payload.get("u") != user_id or int(payload.get("x", 0)) < int(time.time()):
        raise ConfirmationError("that confirmation is no longer valid")

    tool = payload.get("t")
    arguments = payload.get("a")
    if not isinstance(tool, str) or not isinstance(arguments, dict):
        raise ConfirmationError("that confirmation is no longer valid")
    return tool, arguments


#: How each write is described to the person being asked. Written here rather
#: than by the model: the sentence someone reads before agreeing to a clinical
#: change should not itself be generated text.
_SUMMARIES = {
    "book_appointment": "Book an appointment with doctor {doctor_id} at {scheduled_for}.",
    "cancel_appointment": "Cancel appointment {appointment_id}.",
    "record_diagnosis": "Record a diagnosis of {condition} on appointment {appointment_id}.",
    "write_prescription": (
        "Prescribe {medicine}, {dosage}, for {duration_days} days, "
        "against diagnosis {diagnosis_id}."
    ),
    "complete_appointment": "Mark appointment {appointment_id} as completed.",
}


class _Blanks(dict):
    """Renders a missing argument as "?" instead of raising.

    The model may omit an optional argument, and a template that explodes over
    it would turn a confirmable proposal into a 500.
    """

    def __missing__(self, key: str) -> str:
        return "?"


def describe(tool: str, arguments: dict[str, Any]) -> str:
    template = _SUMMARIES.get(tool)
    if template is None:
        return f"Run {tool} with {json.dumps(arguments, default=str)}."
    return template.format_map(_Blanks(arguments))


#: What the person is told afterwards, built from the tool's own return value.
#: Also fixed text: having survived the confirmation gate, a write should not
#: then be reported back in a sentence a model wrote.
_DONE = {
    "book_appointment": "Booked: {doctor}, {scheduled_for}.",
    "cancel_appointment": "Appointment {id} is cancelled.",
    "record_diagnosis": "Recorded for {patient}: {condition} ({icd10_code}).",
    "write_prescription": (
        "Prescribed for {patient}: {medicine}, {dosage}, for {duration_days} days."
    ),
    "complete_appointment": "Appointment {id} is completed for {patient}.",
}


def report(tool: str, result: Any) -> str:
    template = _DONE.get(tool)
    if template is None or not isinstance(result, dict):
        return "Done."
    return template.format_map(_Blanks(result))
