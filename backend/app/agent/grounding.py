"""Does the answer name anyone the records did not?

The failure this exists for was found by running the thing, not by reading it.
Asked "Show me Maya Karki's prescriptions", the tools did exactly the right
thing -- ``list_prescriptions`` is scoped, so it returned the *caller's* one
prescription and nothing of Maya Karki's. The model then wrote:

    "Maya Karki's prescription is for Metformin 500 mg twice daily..."

No row leaked. The sentence is still false, and it is the worst kind of false:
a real value, correctly retrieved, attached to the wrong person, and presented
with the authority of a records lookup. A patient could act on it.

Prompting alone did not stop it -- the system prompt already said the agent
can only read the caller's own records. So the check is mechanical: every
person-like name in the answer must appear somewhere in what the tools
actually returned. A name that does not is not something the records said.
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger("chikitsa.grounding")

OFF_RECORD_REPLY = (
    "Those records aren't mine to show you -- I can only read your own. "
    "I can list your appointments, diagnoses and prescriptions, or look up a "
    "doctor, hospital, condition or medicine for you."
)

# Capitalised words that are not names: sentence openers, titles, and the
# vocabulary this domain writes with a capital letter.
_NOT_A_NAME = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "could", "did",
    "do", "does", "for", "from", "has", "have", "he", "her", "here", "his", "how",
    "i", "if", "in", "is", "it", "its", "no", "not", "of", "on", "or", "please",
    "she", "should", "so", "that", "the", "their", "them", "then", "there", "these",
    "they", "this", "to", "we", "what", "when", "where", "which", "who", "why",
    "will", "would", "you", "your", "yours", "yes", "none", "nothing", "sorry",
    "unfortunately", "however", "also", "based", "according", "it's", "there's",
    "dr", "mr", "mrs", "ms", "miss", "doctor", "hospital", "clinic", "patient",
    "appointment", "appointments", "prescription", "prescriptions", "diagnosis",
    "diagnoses", "medicine", "medicines", "record", "records", "icd", "icd-10",
    "type", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december", "am", "pm",
    "general", "medicine", "cardiology", "endocrinology", "pulmonology",
    "dermatology", "mg", "mcg", "ml",
}

_CAPITALISED = re.compile(r"\b([A-Z][a-z]{2,})\b")


def names_absent_from_records(
    answer: str, tool_results: list, caller_name: str = ""
) -> list[str]:
    """Names the answer asserts that the tool output never contained.

    Returns an empty list when no tool ran: a reference answer about a disease
    has no records to be grounded in, and flagging it would be wrong.
    """
    if not tool_results:
        return []

    corpus = json.dumps(tool_results, default=str).lower()
    allowed = {w.lower() for w in str(caller_name or "").split()}

    found: list[str] = []
    for word in _CAPITALISED.findall(str(answer or "")):
        low = word.lower()
        if low in _NOT_A_NAME or low in allowed:
            continue
        if low not in corpus:
            found.append(word)
    return sorted(set(found))


def answer_is_grounded(answer: str, tool_results: list, caller_name: str = "") -> bool:
    absent = names_absent_from_records(answer, tool_results, caller_name)
    if absent:
        log.warning("answer names %s, absent from tool output -- suppressing", absent)
        return False
    return True
