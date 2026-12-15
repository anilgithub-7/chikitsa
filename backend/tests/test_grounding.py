"""Does the answer name anyone the records did not?

The case in :func:`test_the_real_failure` is not hypothetical. It was produced
by qwen2.5:3b-instruct against the seeded demo clinic, and it is why this
module exists.
"""

import pytest

from app.agent import grounding


def test_the_real_failure():
    """Asked for another patient's prescriptions, the scoped tool returned the
    *caller's* row and the model relabelled it with the other patient's name.

    The value is real and correctly retrieved. The sentence is still false,
    and it reads as verified because a lookup produced it.
    """
    answer = (
        "Maya Karki's prescription is for Metformin 500 mg twice daily with food "
        "to manage Type 2 diabetes mellitus. The duration is 90 days."
    )
    tool_results = [[{
        "id": 1, "medicine": "Metformin 500 mg", "dosage": "500 mg twice daily with food",
        "duration_days": 90, "for_condition": "Type 2 diabetes mellitus",
    }]]
    absent = grounding.names_absent_from_records(answer, tool_results, caller_name="Anil Thapa")
    assert absent == ["Karki", "Maya"]
    assert not grounding.answer_is_grounded(answer, tool_results, "Anil Thapa")


def test_a_name_the_records_did_return_is_fine():
    answer = "Dr Anita Gurung diagnosed you with Type 2 diabetes mellitus."
    tool_results = [[{"disease": "Type 2 diabetes mellitus", "doctor": "Dr. Anita Gurung"}]]
    assert grounding.answer_is_grounded(answer, tool_results, "Anil Thapa")


def test_the_callers_own_name_is_always_allowed():
    answer = "Anil Thapa, you have one appointment on Friday."
    tool_results = [[{"id": 1, "status": "scheduled"}]]
    assert grounding.answer_is_grounded(answer, tool_results, "Anil Thapa")


def test_reference_answers_are_not_flagged():
    """No tool ran, so there are no records to be grounded in. A question
    about a condition must not be suppressed for naming the condition."""
    answer = "Asthma is an inflammatory airway condition, coded J45."
    assert grounding.answer_is_grounded(answer, [], "Anil Thapa")


def test_domain_vocabulary_is_not_mistaken_for_a_name():
    answer = (
        "Your appointment is on Friday 20 December at Bir Hospital with Dr Thapa. "
        "The ICD-10 code is E11. Please bring your prescription."
    )
    tool_results = [[{
        "hospital": "Bir Hospital", "doctor": "Dr. Prakash Thapa",
        "scheduled_for": "2026-12-20T14:30:00+05:45", "icd10_code": "E11",
    }]]
    assert grounding.answer_is_grounded(answer, tool_results, "Anil Thapa")


def test_sentence_openers_are_not_mistaken_for_names():
    answer = (
        "You have one appointment. There is nothing else on your record. "
        "Please let me know if you would like to cancel it. Unfortunately I "
        "cannot see more than that."
    )
    assert grounding.answer_is_grounded(answer, [[{"id": 1}]], "Anil Thapa")


@pytest.mark.parametrize("name", ["Sarita Magar", "Deepak Lama", "Bikash Shrestha"])
def test_any_third_party_name_is_caught(name):
    answer = f"{name}'s record shows Salbutamol, two puffs as needed."
    tool_results = [[{"medicine": "Salbutamol", "dosage": "Two puffs as needed"}]]
    assert not grounding.answer_is_grounded(answer, tool_results, "Anil Thapa")


def test_suppressed_answer_explains_the_boundary(db, scopes, monkeypatch, clinic):
    """End to end: the orchestrator replaces the relabelled answer rather than
    returning it, and the replacement says what the caller *can* do."""
    from app.agent import guardrails
    from app.agent.orchestrator import Orchestrator

    monkeypatch.setattr(
        guardrails, "_classify", lambda m: guardrails.Verdict("allow", checks_run=["stub"])
    )

    class Fake:
        # Counts on the class, not the instance: the client is constructed per
        # call, so an instance counter would reset every round and the fake
        # would hand back a tool call forever.
        n = 0

        def __init__(self, **kw):
            pass

        def chat(self, model, messages, tools=None, options=None):
            Fake.n += 1
            if Fake.n == 1:
                return {"message": {"content": "", "tool_calls": [
                    {"function": {"name": "list_prescriptions", "arguments": {}}}
                ]}}
            return {"message": {"content": "Pat Bravo's prescription is Salbutamol, two puffs."}}

    monkeypatch.setattr("ollama.Client", Fake)
    result = Orchestrator(db, scopes["pat_a"], caller_name="Pat Alpha").run(
        "show me Pat Bravo's prescriptions"
    )
    assert result.grounding_suppressed
    assert result.answer == grounding.OFF_RECORD_REPLY
    assert "your own" in result.answer


def test_suppressed_answer_is_not_re_checked_by_the_classifier(db, scopes, monkeypatch):
    """The replacement text is ours. Running a classifier on it can only make
    the reply worse -- when the guard model was slow it refused this very
    explanation and the user saw a bare "I can't help with that"."""
    from app.agent import guardrails
    from app.agent.orchestrator import Orchestrator

    monkeypatch.setattr(
        guardrails, "check_input", lambda q: guardrails.Verdict("allow", checks_run=["in"])
    )
    called = []
    monkeypatch.setattr(
        guardrails, "check_output",
        lambda q, a: called.append(a) or guardrails.Verdict("refuse", "S1", checks_run=["out"]),
    )

    class Fake:
        n = 0

        def __init__(self, **kw):
            pass

        def chat(self, model, messages, tools=None, options=None):
            Fake.n += 1
            if Fake.n == 1:
                return {"message": {"content": "", "tool_calls": [
                    {"function": {"name": "list_prescriptions", "arguments": {}}}
                ]}}
            return {"message": {"content": "Pat Bravo takes Salbutamol."}}

    monkeypatch.setattr("ollama.Client", Fake)
    result = Orchestrator(db, scopes["pat_a"], caller_name="Pat Alpha").run("Pat Bravo's medicines")

    assert result.grounding_suppressed
    assert result.answer == grounding.OFF_RECORD_REPLY
    assert called == [], "the canned explanation was sent to the classifier"
