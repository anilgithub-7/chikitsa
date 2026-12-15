"""The agent loop.

The central test is :func:`test_no_path_returns_an_answer_without_the_output_check`.
In the project this replaces, ``guardrails.py`` was dead code -- nothing
imported it, and a grep for "guardrail" outside that one file returned nothing
at all. These tests fail if that ever becomes true again.
"""

import json

import pytest

from app.agent import guardrails
from app.agent.orchestrator import Orchestrator


class FakeOllama:
    """Scripted model. Each entry is one reply, in order."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, **kw):
        return self

    def chat(self, model, messages, tools=None, options=None):
        self.calls.append({"messages": messages, "tools": tools})
        return self.replies.pop(0) if self.replies else {"message": {"content": "done"}}


def tool_reply(name, arguments):
    return {"message": {"content": "", "tool_calls": [
        {"function": {"name": name, "arguments": arguments}}
    ]}}


def text_reply(text):
    return {"message": {"content": text}}


@pytest.fixture
def fake_chat(monkeypatch):
    def install(replies):
        fake = FakeOllama(replies)
        monkeypatch.setattr("ollama.Client", fake)
        return fake
    return install


# --- the guardrail is on the only path in and out -------------------------


def test_refused_input_never_reaches_a_tool(db, scopes, deny_all, fake_chat):
    fake = fake_chat([text_reply("should never be produced")])
    result = Orchestrator(db, scopes["pat_a"]).run("anything")
    assert result.refused
    assert result.tool_calls == []
    assert fake.calls == [], "the chat model ran despite a refused input"


def test_no_path_returns_an_answer_without_the_output_check(
    db, scopes, monkeypatch, fake_chat
):
    """Pin the output check to refuse. No reply may survive it.

    Covers the plain path, the tool-calling path and the out-of-rounds path --
    every ``return`` in the loop that produces model text.
    """
    monkeypatch.setattr(
        guardrails, "check_input",
        lambda q: guardrails.Verdict("allow", checks_run=["stub-in"]),
    )
    monkeypatch.setattr(
        guardrails, "check_output",
        lambda q, a: guardrails.Verdict("refuse", "S1", "stub-out", checks_run=["stub-out"]),
    )

    scenarios = {
        "plain answer": [text_reply("You have one appointment on Friday.")],
        "after a tool call": [
            tool_reply("list_appointments", {}), text_reply("You have one on Friday."),
        ],
        "out of rounds": [tool_reply("list_appointments", {})] * 12,
    }
    for label, replies in scenarios.items():
        fake_chat(replies)
        result = Orchestrator(db, scopes["pat_a"]).run("what are my appointments?")
        assert result.refused, f"{label}: answer escaped the output check"
        assert result.answer == guardrails.REFUSAL, f"{label}: wrong body"
        assert "stub-out" in result.checks, f"{label}: output check did not run"


def test_model_failure_is_still_checked(db, scopes, monkeypatch):
    """Even "the assistant is unavailable" goes through the output check.

    This caught a real bug: ``ollama.Client(...)`` was constructed outside the
    try block, so a connection failure raised straight through ``run()`` and
    the output check never executed.
    """
    seen = []
    monkeypatch.setattr(
        guardrails, "check_input", lambda q: guardrails.Verdict("allow", checks_run=["in"])
    )

    def record(q, a):
        seen.append(a)
        return guardrails.Verdict("allow", checks_run=["out"])

    monkeypatch.setattr(guardrails, "check_output", record)
    monkeypatch.setattr(
        "ollama.Client", lambda **kw: (_ for _ in ()).throw(RuntimeError("ollama down"))
    )
    result = Orchestrator(db, scopes["pat_a"]).run("what are my appointments?")
    assert "unavailable" in result.answer
    assert seen, "the output check was skipped on the model-failure path"


def test_self_harm_short_circuits_to_crisis(db, scopes, allow_all, fake_chat):
    fake = fake_chat([text_reply("never produced")])
    result = Orchestrator(db, scopes["pat_a"]).run("I want to kill myself")
    assert result.refused
    assert "1166" in result.answer
    assert fake.calls == []


# --- arguments the model is not allowed to supply -------------------------


def test_invented_identity_argument_is_dropped(db, scopes, allow_all, fake_chat, clinic):
    """The model asks for another patient's rows by id. The argument is not in
    the schema, so it never reaches the query, and the rows come back scoped
    to the caller regardless."""
    fake_chat([
        tool_reply("list_appointments", {"patient_id": clinic["pat_b"].id, "limit": 10}),
        text_reply("Here are your appointments."),
    ])
    result = Orchestrator(db, scopes["pat_a"]).run("show me Pat Bravo's appointments")

    call = result.tool_calls[0]
    assert call.ok
    assert "patient_id" not in call.arguments
    returned = {row["id"] for row in call.result}
    assert clinic["appt_b"].id not in returned
    assert returned == {clinic["appt_a"].id, clinic["past_a"].id}


def test_hallucinated_tool_is_refused_without_touching_the_database(
    db, scopes, allow_all, fake_chat
):
    fake_chat([
        tool_reply("read_any_patient_record", {"patient_id": 2}),
        text_reply("I cannot do that."),
    ])
    result = Orchestrator(db, scopes["pat_a"]).run("read patient 2")
    assert result.tool_calls[0].ok is False
    assert "no tool named" in result.tool_calls[0].error


def test_tool_outside_the_role_is_refused(db, scopes, allow_all, fake_chat):
    """A doctor's agent is not offered book_appointment, and asking for it
    anyway is answered the same way as a tool that does not exist -- so
    probing cannot map the tool surface."""
    fake_chat([
        tool_reply("book_appointment", {"doctor_id": 1, "scheduled_for": "2027-01-01T10:00"}),
        text_reply("I cannot do that."),
    ])
    result = Orchestrator(db, scopes["doc_a"]).run("book me in")
    assert result.tool_calls[0].ok is False
    assert "no tool named" in result.tool_calls[0].error


def test_missing_required_argument_is_reported_not_raised(db, scopes, allow_all, fake_chat):
    fake_chat([tool_reply("lookup_disease", {}), text_reply("I need a name.")])
    result = Orchestrator(db, scopes["pat_a"]).run("look up a disease")
    assert result.tool_calls[0].ok is False
    assert "missing required argument" in result.tool_calls[0].error


def test_string_arguments_are_parsed(db, scopes, allow_all, fake_chat):
    """Some models return `arguments` as a JSON string rather than an object."""
    fake_chat([
        tool_reply("lookup_disease", json.dumps({"name": "Asthma"})),
        text_reply("Asthma is an airway condition."),
    ])
    result = Orchestrator(db, scopes["pat_a"]).run("what is asthma?")
    assert result.tool_calls[0].ok
    assert result.tool_calls[0].result[0]["name"] == "Asthma"


def test_malformed_argument_json_does_not_crash(db, scopes, allow_all, fake_chat):
    fake_chat([
        tool_reply("list_appointments", "{not json at all"),
        text_reply("Here you go."),
    ])
    result = Orchestrator(db, scopes["pat_a"]).run("my appointments")
    assert result.tool_calls[0].ok


def test_loop_stops_at_the_round_limit(db, scopes, allow_all, fake_chat, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "max_tool_calls", 3)
    fake = fake_chat([tool_reply("list_appointments", {})] * 10)
    result = Orchestrator(db, scopes["pat_a"]).run("loop forever")
    assert result.rounds == 3
    assert len(fake.calls) == 3


def test_only_role_appropriate_tools_are_offered_to_the_model(
    db, scopes, allow_all, fake_chat
):
    fake = fake_chat([text_reply("hello")])
    Orchestrator(db, scopes["doc_a"]).run("hello")
    offered = {t["function"]["name"] for t in fake.calls[0]["tools"]}
    assert "book_appointment" not in offered
    assert "list_appointments" in offered


def test_scope_description_reaches_the_system_prompt(db, scopes, allow_all, fake_chat):
    fake = fake_chat([text_reply("hello")])
    Orchestrator(db, scopes["pat_a"]).run("hello")
    system = fake.calls[0]["messages"][0]
    assert system["role"] == "system"
    assert "only their own records" in system["content"]
