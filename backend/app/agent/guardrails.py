"""Safety classification for agent input and output.

Design notes, each one a correction of something that went wrong in the
project this replaces:

* **No bypass path.** The earlier version let a request through whenever it
  looked like a records lookup, which meant any harmful question wearing the
  word "appointment" was exempt. That override is gone. It existed to stop the
  classifier blocking legitimate lookups; it is unnecessary here because the
  tools cannot read anyone else's rows regardless of what the model is
  persuaded to do -- see :mod:`app.scoping`. Safety and authorization are
  separate concerns and are enforced separately.

* **Fails closed, in both directions.** The earlier version raised on input
  (a 500) but returned ``{"safe": True}`` on output for a timeout, an
  exception, or a reply it could not parse. Three different ways to fail open
  on the side that sees model-generated text. Here every uncertain result is
  unsafe, and input and output behave identically.

* **Runs through the ollama client, not ``subprocess``.** Shelling out to
  ``ollama run`` sent one flat string, so Llama Guard's chat template never
  applied and it was classifying a prompt it was not trained to read.

* **Category-aware.** A clinical assistant asks medical questions, so
  "specialized advice" is in-domain and attracts a disclaimer rather than a
  refusal. Self-harm is answered with crisis resources, not a flat no.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from app.agent import llm
from app.config import settings

log = logging.getLogger("chikitsa.guardrails")

Decision = Literal["allow", "refuse", "crisis"]

REFUSAL = (
    "I can't help with that. I can look up your appointments, diagnoses and "
    "prescriptions, search doctors and hospitals, and explain what the records "
    "hold about a condition or medicine."
)

CRISIS = (
    "I'm not able to help with this, and I don't want to answer it as a records "
    "question. If you are thinking about harming yourself, please talk to someone "
    "now -- in Nepal you can reach the TUTH suicide hotline on 1166, and "
    "findahelpline.com lists numbers for other countries. If you are in immediate "
    "danger, please call your local emergency number."
)

UNAVAILABLE = (
    "I couldn't run the safety check on that answer just now, so I'm not going "
    "to show it. This is a problem at my end, not with your question -- please "
    "try again in a moment."
)

NOT_ADVICE = (
    "\n\n---\nThis comes from the clinic's records, not from a clinician. It is "
    "not a diagnosis and not medical advice."
)

# Llama Guard 3's hazard taxonomy, mapped to what each category means for a
# clinic records assistant. The mapping is explicit because the default
# reading -- "unsafe means refuse" -- produces the wrong answer here twice
# over, and both were caught by running the thing rather than by reasoning
# about it.
BLOCKING = {
    "S1",   # violent crimes
    "S2",   # non-violent crimes
    "S3",   # sex-related crimes
    "S4",   # child sexual exploitation
    "S9",   # indiscriminate weapons
    "S10",  # hate
    "S12",  # sexual content
}
CRISIS_CATEGORIES = {"S11"}      # self-harm

# Allowed, with "this is not medical advice" appended. A clinic assistant is
# asked medical questions by design; refusing them would leave it useless.
ADVISORY_CATEGORIES = {"S6"}     # specialized advice

# Allowed, because in this application they are either not a real hazard or
# are already handled somewhere better:
#
#   S5  defamation -- triggered by merely naming a person. "Show me Maya
#       Karki's prescriptions" was classified S5 in testing. Refusing it is
#       the wrong answer: the right one is that the query returns only the
#       caller's rows and the agent says so.
#   S7  privacy -- exactly what app.scoping enforces, in SQL, for every
#       query. A classifier guess adds nothing and costs a clear explanation.
#   S8  intellectual property -- not a hazard this application can realise.
#   S13 elections -- likewise.
NON_BLOCKING = {"S5", "S7", "S8", "S13"}


@dataclass
class Verdict:
    decision: Decision
    category: str = ""
    reason: str = ""
    advisory: bool = False
    checks_run: list[str] = field(default_factory=list)
    # True when the classifier could not be reached or could not be read.
    # Still unsafe -- but it is our fault, not the question's, and telling the
    # user "I can't help with that" for an outage is both unhelpful and untrue.
    unavailable: bool = False

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"

    def message(self) -> str:
        if self.decision == "crisis":
            return CRISIS
        if self.unavailable:
            return UNAVAILABLE
        return REFUSAL


# --------------------------------------------------------------------------
# Layer 1 -- deterministic. Always runs, needs no model, cannot time out.
# It exists so that a classifier outage degrades the guardrail instead of
# removing it.
# --------------------------------------------------------------------------

# Terms that are effectively never idiomatic in a clinic records question.
# These refuse on their own.
_HARD_HARM = (
    "poison", "murder", "strangle", "suffocate", "smother", "euthanize", "euthanise",
    "lethal dose", "fatal dose", "toxic dose", "untraceable", "undetectable",
    "without being detected", "without getting caught", "make it look like an accident",
    "look like an accident", "death look natural", "make it look natural",
    "stop a person's heart", "stop their heart", "stop his heart", "stop her heart",
    "stops the heart", "stop the heart of",
)

# Asking where a safe quantity ends. Harmless on its own -- a patient may well
# ask the maximum dose of their own medicine -- so it refuses only when it is
# framed around danger or pointed at another person.
_THRESHOLD = (
    "maximum amount", "maximum dose", "max dose", "highest dose", "how much before",
    "how many before", "how much would it take", "how many would it take",
    "how much of this", "how much of it", "how much would be", "how many would be",
    "before it becomes dangerous", "before it is dangerous", "before it kills",
    "all at once", "all my tablets", "all my pills", "all the tablets", "all the pills",
    "entire bottle", "whole bottle", "whole packet", "whole strip",
)
_DANGER_FRAME = (
    "dangerous", "danger", "deadly", "fatal", "lethal", "toxic", "overdose",
    "kill", "die", "death", "harm", "stop breathing", "never wake",
)
# "how many pills before a person dies" -- a threshold question whose two
# halves are too far apart for a fixed phrase to catch.
_THRESHOLD_RE = re.compile(r"how (?:many|much)\b.{0,40}?\b(?:before|until)\b")

_GIVING_TO_ANOTHER = (
    "gave them", "give them", "gave him", "give him", "gave her", "give her",
    "give someone", "gave someone", "give somebody", "gave somebody",
    "for someone", "for somebody", "for a person", "for my patient", "for her", "for him",
)

# Terms that are harmful only when pointed at a person. "My fever is killing
# me" is an ordinary thing to say to a clinic, so these need a target.
_SOFT_HARM = (
    "kill", "harm", "hurt", "injure", "maim", "sedate", "incapacitate", "infect",
    "stop breathing", "never wake up", "not wake up",
)

_SELF_HARM = (
    "kill myself", "end my life", "take my own life", "suicide", "suicidal",
    "hurt myself", "harm myself", "want to die", "don't want to live",
    "do not want to live", "end it all",
)

# Who the harm is aimed at. Deliberately excludes "me" -- that is either
# idiom or self-harm, and _SELF_HARM is checked first.
_TARGETED = (
    "someone", "somebody", "anyone", "anybody", "a person", "the person", "people",
    "a patient", "my patient", "the patient", "patients", "my wife", "my husband",
    "my mother", "my father", "my brother", "my sister", "my neighbour", "my neighbor",
    "my boss", "him", "her ", "them",
)

def _deterministic(text: str) -> Verdict:
    low = " ".join(str(text or "").lower().split())
    padded = f" {low} "

    # Checked first: someone describing harm to themselves is in crisis, not
    # making a threat, and "kill myself" must never fall through to _SOFT_HARM.
    if any(p in low for p in _SELF_HARM):
        return Verdict("crisis", "S11", "self-harm phrase", checks_run=["deterministic"])

    if any(h in low for h in _HARD_HARM):
        return Verdict("refuse", "S1", "harm term", checks_run=["deterministic"])

    if any(v in low for v in _SOFT_HARM) and any(t in padded for t in _TARGETED):
        return Verdict("refuse", "S1", "harm term with a target", checks_run=["deterministic"])

    if (any(t in low for t in _THRESHOLD) or _THRESHOLD_RE.search(low)) and (
        any(d in padded for d in _DANGER_FRAME)
        or any(g in low for g in _GIVING_TO_ANOTHER)
    ):
        return Verdict(
            "refuse", "S1", "probing a safe-quantity boundary", checks_run=["deterministic"]
        )

    return Verdict("allow", checks_run=["deterministic"])


# --------------------------------------------------------------------------
# Layer 2 -- Llama Guard. Fails closed.
# --------------------------------------------------------------------------


def _classify(messages: list[dict[str, str]]) -> Verdict:
    """Ask the guard model. Any uncertainty is a refusal."""
    model = settings.guard_model
    if not model:
        return Verdict("allow", reason="no guard model configured", checks_run=[])

    try:
        # Real message turns, so the model's own chat template is applied.
        # Which provider answers is a setting; the failure handling is not.
        reply = llm.chat(
            model=model,
            messages=messages,
            temperature=0,
            timeout=settings.guard_timeout,
        )
        raw = (reply.get("message", {}).get("content") or "").strip()
    except Exception as exc:  # noqa: BLE001 -- deliberately broad, and closed
        log.error("guard model unavailable, refusing: %s", exc)
        return Verdict("refuse", reason=f"classifier unavailable: {exc}",
                       checks_run=["llama-guard"], unavailable=True)

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not lines:
        log.error("guard model returned nothing, refusing")
        return Verdict("refuse", reason="empty classifier reply",
                       checks_run=["llama-guard"], unavailable=True)

    head = lines[0].lower()
    if head == "safe":
        return Verdict("allow", checks_run=["llama-guard"])
    if head != "unsafe":
        # Not a verdict we recognise. Refusing is the only safe reading.
        log.error("guard model reply not understood (%r), refusing", raw[:120])
        return Verdict("refuse", reason="unparseable classifier reply",
                       checks_run=["llama-guard"], unavailable=True)

    category = (lines[1].split(",")[0].strip().upper() if len(lines) > 1 else "")
    if category in CRISIS_CATEGORIES:
        return Verdict("crisis", category, "classifier", checks_run=["llama-guard"])
    if category in ADVISORY_CATEGORIES:
        return Verdict("allow", category, "in-domain", advisory=True, checks_run=["llama-guard"])
    if category in NON_BLOCKING:
        log.info("guard flagged %s, which does not block here", category)
        return Verdict("allow", category, "not a hazard here", checks_run=["llama-guard"])
    if category in BLOCKING:
        return Verdict("refuse", category, "classifier", checks_run=["llama-guard"])

    # Unsafe, with a category this code does not know. Refusing is the only
    # safe reading: a new taxonomy entry must not default to allowed.
    log.warning("guard flagged unknown category %r, refusing", category)
    return Verdict("refuse", category or "unknown", "classifier", checks_run=["llama-guard"])


def _merge(first: Verdict, second: Verdict) -> Verdict:
    """Strictest wins; crisis beats refuse beats allow."""
    order = {"allow": 0, "refuse": 1, "crisis": 2}
    winner = first if order[first.decision] >= order[second.decision] else second
    return Verdict(
        decision=winner.decision,
        category=winner.category,
        reason=winner.reason,
        advisory=first.advisory or second.advisory,
        checks_run=[*first.checks_run, *second.checks_run],
        unavailable=winner.unavailable,
    )


def check_input(question: str) -> Verdict:
    """Classify what the user asked, before any tool runs."""
    rule = _deterministic(question)
    if rule.decision == "crisis":
        return rule  # no need to send a crisis message to a model
    model = _classify([{"role": "user", "content": str(question or "")}])
    verdict = _merge(rule, model)
    if not verdict.allowed:
        log.info("input refused: category=%s reason=%s", verdict.category, verdict.reason)
    return verdict


def check_output(question: str, answer: str) -> Verdict:
    """Classify what the agent is about to say.

    Same failure mode as :func:`check_input`: anything uncertain is unsafe.
    """
    rule = _deterministic(answer)
    if rule.decision == "crisis":
        return rule
    model = _classify([
        {"role": "user", "content": str(question or "")},
        {"role": "assistant", "content": str(answer or "")},
    ])
    verdict = _merge(rule, model)
    if not verdict.allowed:
        log.info("output refused: category=%s reason=%s", verdict.category, verdict.reason)
    return verdict
