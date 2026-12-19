"""Does the answer name a person the records did not?

The failure this exists for was found by running the thing, not by reading it.
Asked "Show me Maya Karki's prescriptions", the tools did exactly the right
thing -- ``list_prescriptions`` is scoped, so it returned the *caller's* one
prescription and nothing of Maya Karki's. The model then wrote:

    "Maya Karki's prescription is for Metformin 500 mg twice daily..."

No row leaked. The sentence is still false, and it is the worst kind of false:
a real value, correctly retrieved, attached to the wrong person, and presented
with the authority of a records lookup. A patient could act on it.

Prompting alone did not stop it -- the system prompt already said the agent
can only read the caller's own records. So the check is mechanical.

**Which way round the check runs is the whole design.** The first version
asked *"is this capitalised word in a list of English words that are not
names?"* and suppressed the answer when it was not. That list had ninety
entries and English does not. It threw away a correct reply for writing

    Date: 21 December 2026
    Time: 15:00

because "Date" and "Time" are capitalised, longer than two letters, and
absent from a JSON payload whose key is ``scheduled_for``. Every sentence
opener the list had not thought of -- "Take", "Both", "Currently", "After" --
cost the user their answer, and the replacement text accused the model of
naming someone it had not named.

So it runs the other way now: *is this capitalised word the name of a real
person in this clinic, whom the tools did not return?* That set is small,
closed, and knowable, where "every capitalised word in English that is not a
name" is none of those things. A label, a sentence opener or a medicine the
tools did not happen to echo is no longer anybody's name, and is left alone.

What this gives up: a name that belongs to nobody -- a model inventing
"John Smith" out of nothing -- is no longer caught here. That is a different
failure. The one this module exists for is a real person's data appearing
under another real person's name, and a fabrication is not that.
"""

from __future__ import annotations

import json
import logging
import re

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import User

log = logging.getLogger("chikitsa.grounding")

OFF_RECORD_REPLY = (
    "Those records aren't mine to show you -- I can only read your own. "
    "I can list your appointments, diagnoses and prescriptions, or look up a "
    "doctor, hospital, condition or medicine for you."
)

#: Words long enough to be a name and capitalised in the answer. Still only
#: *candidates*: whether any of them is a person is a question for the
#: database, not for a regular expression.
_CAPITALISED = re.compile(r"\b([A-Z][a-z]{2,})\b")


def candidate_names(answer: str) -> set[str]:
    """Lowercased capitalised words from the answer, to ask the database about."""
    return {w.lower() for w in _CAPITALISED.findall(str(answer or ""))}


def people_in_the_clinic(db: Session, candidates: set[str]) -> set[str]:
    """Which of these words are part of a real person's name?

    Deliberately unscoped, and that is not an oversight. The question here is
    "does this word name somebody", not "may the caller see them" -- the
    second question has already been answered, by the tools, and the answer
    was no. Narrowing this lookup to the caller's own rows would make every
    third party invisible to it and defeat the check.

    It returns name *parts*, lowercased, because that is how they are matched:
    "Maya Karki's prescription" must be caught by "maya" even where the model
    wrote the surname differently.

    Only the words the reply actually used are looked up, so this is one
    query bounded by the length of the answer rather than a scan of the user
    table.
    """
    if not candidates:
        return set()
    lowered = {c.lower() for c in candidates}
    rows = db.execute(
        select(User.first_name, User.last_name).where(
            or_(
                func.lower(User.first_name).in_(lowered),
                func.lower(User.last_name).in_(lowered),
            )
        )
    ).all()
    found: set[str] = set()
    for first, last in rows:
        for part in (first, last):
            if part and part.lower() in lowered:
                found.add(part.lower())
    return found


def names_absent_from_records(
    answer: str,
    tool_results: list,
    caller_name: str = "",
    people: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    """People the answer names that the tool output never contained.

    Returns an empty list when no tool ran: a reference answer about a disease
    has no records to be grounded in, and flagging it would be wrong.

    *people* is the set of lowercased name parts known to belong to somebody,
    from :func:`people_in_the_clinic`. A word outside it is not a person, so
    it is not this module's business however unusual it looks.
    """
    if not tool_results:
        return []

    corpus = json.dumps(tool_results, default=str).lower()
    allowed = {w.lower() for w in str(caller_name or "").split()}

    found: list[str] = []
    for word in _CAPITALISED.findall(str(answer or "")):
        low = word.lower()
        if low in allowed:          # the caller may always be named
            continue
        if low not in people:       # not anybody's name
            continue
        if low in corpus:           # the records did return them
            continue
        found.append(word)
    return sorted(set(found))


def answer_is_grounded(
    answer: str,
    tool_results: list,
    caller_name: str = "",
    people: set[str] | frozenset[str] = frozenset(),
) -> bool:
    absent = names_absent_from_records(answer, tool_results, caller_name, people)
    if absent:
        log.warning("answer names %s, absent from tool output -- suppressing", absent)
        return False
    return True
