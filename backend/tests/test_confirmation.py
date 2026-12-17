"""The confirmation gate on mutating tools.

Scoping does not help with the failure this guards against, which is what
makes it interesting. A doctor asked to prescribe *is* entitled to prescribe,
so every authorization check passes and the wrong record is created correctly.
The only defence is not doing it until a person says so.
"""

import time

import pytest

from app.agent import confirmation, tools
from app.agent.confirmation import ConfirmationError, PendingAction, issue, redeem
from app.agent.orchestrator import Orchestrator
from app.agent.tools import REGISTRY, Tool
from app.models import Diagnosis, Prescription


class FakeOllama:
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


# --------------------------------------------------------------------------
# The gate
# --------------------------------------------------------------------------


def test_a_write_is_proposed_and_not_performed(db, scopes, clinic, allow_all, fake_chat):
    before = db.query(Diagnosis).count()
    fake_chat([tool_reply("record_diagnosis", {
        "appointment_id": clinic["appt_a"].id, "condition": "Asthma", "notes": "Wheeze.",
    })])

    result = Orchestrator(db, scopes["doc_a"]).run("record asthma for this visit")

    assert result.pending_action is not None
    assert result.pending_action.tool == "record_diagnosis"
    assert "Shall I go ahead?" in result.answer
    assert db.query(Diagnosis).count() == before, "the write happened before anyone agreed"


def test_the_loop_stops_at_a_proposal(db, scopes, clinic, allow_all, fake_chat):
    """It must not narrate an action it has not taken.

    If the loop continued, the tool message would say nothing happened and the
    model's next turn would be free to claim it did.
    """
    fake = fake_chat([
        tool_reply("complete_appointment", {"appointment_id": clinic["appt_a"].id}),
        text_reply("I have marked it completed."),
    ])
    result = Orchestrator(db, scopes["doc_a"]).run("mark it done")

    assert result.pending_action is not None
    assert "I have marked it completed." not in result.answer
    assert len(fake.calls) == 1, "the model was given a turn after the proposal"


def test_a_read_still_runs_without_asking(db, scopes, clinic, allow_all, fake_chat):
    fake_chat([
        tool_reply("list_my_queue", {"days": 1}),
        text_reply("You have one patient today."),
    ])
    result = Orchestrator(db, scopes["doc_a"]).run("what's my list today")
    assert result.pending_action is None
    assert result.tool_calls[0].ok


def test_an_invented_argument_is_stripped_before_the_token_is_signed(
    db, scopes, clinic, allow_all, fake_chat,
):
    """The token must commit to exactly what will run.

    Signing first and stripping afterwards would produce a token whose
    signature covers an argument the handler never sees -- which is the same
    class of mistake as validating a payload you then mutate.
    """
    fake_chat([tool_reply("record_diagnosis", {
        "appointment_id": clinic["appt_a"].id, "condition": "Asthma",
        "patient_id": clinic["pat_b"].id, "created_by_id": 1,
    })])
    result = Orchestrator(db, scopes["doc_a"]).run("record asthma")

    args = result.pending_action.arguments
    assert "patient_id" not in args
    assert "created_by_id" not in args
    assert redeem(result.pending_action.token, scopes["doc_a"].user_id)[1] == args


# --------------------------------------------------------------------------
# The token
# --------------------------------------------------------------------------


def test_a_token_round_trips():
    token = issue(7, "complete_appointment", {"appointment_id": 3})
    assert redeem(token, 7) == ("complete_appointment", {"appointment_id": 3})


def test_a_token_belongs_to_one_account():
    token = issue(7, "complete_appointment", {"appointment_id": 3})
    with pytest.raises(ConfirmationError):
        redeem(token, 8)


def test_altering_the_dosage_invalidates_the_token():
    """The whole point of signing the arguments rather than just the tool."""
    import base64
    import json
    token = issue(7, "write_prescription", {"dosage": "Two puffs", "duration_days": 14})
    body, _sig = token.split(".", 1)
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    payload["a"]["duration_days"] = 365
    forged = base64.urlsafe_b64encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).decode().rstrip("=")

    with pytest.raises(ConfirmationError):
        redeem(f"{forged}.{_sig}", 7)


def test_an_expired_token_is_refused(monkeypatch):
    token = issue(7, "complete_appointment", {"appointment_id": 3})
    assert redeem(token, 7)[0] == "complete_appointment", "valid before the clock moves"

    # The real clock is read once, now, and the stub returns a constant. A
    # stub that calls time.time() is calling itself.
    later = time.time() + confirmation.TTL_SECONDS + 1
    monkeypatch.setattr(confirmation.time, "time", lambda: later)
    with pytest.raises(ConfirmationError):
        redeem(token, 7)


@pytest.mark.parametrize("junk", ["", "nonsense", "a.b", "....", "x" * 50])
def test_malformed_tokens_are_refused_without_raising_something_else(junk):
    with pytest.raises(ConfirmationError):
        redeem(junk, 7)


def test_every_refusal_says_the_same_thing():
    """A flow that distinguishes "expired" from "not yours" answers half a guess."""
    messages = set()
    for token, uid in [("junk", 7), (issue(7, "cancel_appointment", {}), 8)]:
        try:
            redeem(token, uid)
        except ConfirmationError as exc:
            messages.add(str(exc))
    assert len(messages) == 1, messages


# --------------------------------------------------------------------------
# Over HTTP, end to end
# --------------------------------------------------------------------------


def _propose(client, token_user, tool, arguments, monkeypatch, allow_all):
    monkeypatch.setattr("ollama.Client", FakeOllama([tool_reply(tool, arguments)]))
    return client.post("/api/agent/ask/", json={"question": "please do it"}).json()


def test_confirming_performs_the_write(signed_in, clinic, db, monkeypatch, allow_all):
    c = signed_in(clinic["doc_a"].user)
    body = _propose(c, clinic["doc_a"].user, "record_diagnosis", {
        "appointment_id": clinic["appt_a"].id, "condition": "Asthma", "notes": "Wheeze.",
    }, monkeypatch, allow_all)

    assert body["pending_action"] is not None
    assert db.query(Diagnosis).count() == 2, "nothing is written by the proposal alone"

    done = c.post("/api/agent/confirm/", json={
        "token": body["pending_action"]["token"],
        "conversation_id": body["conversation_id"],
    })
    assert done.status_code == 200, done.text
    assert done.json()["ok"] is True
    assert "Asthma" in done.json()["answer"]
    assert db.query(Diagnosis).count() == 3


def test_a_patient_cannot_redeem_a_doctors_token(signed_in, clinic, db, monkeypatch,
                                                 allow_all):
    doc = signed_in(clinic["doc_a"].user)
    body = _propose(doc, clinic["doc_a"].user, "record_diagnosis", {
        "appointment_id": clinic["appt_a"].id, "condition": "Asthma",
    }, monkeypatch, allow_all)
    token = body["pending_action"]["token"]

    pat = signed_in(clinic["pat_a"].user)
    r = pat.post("/api/agent/confirm/", json={"token": token})
    assert r.status_code == 400
    assert db.query(Diagnosis).count() == 2


def test_a_handler_refusal_is_reported_not_crashed(signed_in, clinic, db, monkeypatch,
                                                   allow_all):
    """dx_a already exists on past_a, so a second one must be refused politely."""
    c = signed_in(clinic["doc_a"].user)
    body = _propose(c, clinic["doc_a"].user, "record_diagnosis", {
        "appointment_id": clinic["past_a"].id, "condition": "Asthma",
    }, monkeypatch, allow_all)

    done = c.post("/api/agent/confirm/", json={"token": body["pending_action"]["token"]})
    assert done.status_code == 200
    assert done.json()["ok"] is False
    assert "already has a diagnosis" in done.json()["answer"]


def test_a_confirmation_cannot_be_invented(signed_in, clinic, db):
    c = signed_in(clinic["doc_a"].user)
    r = c.post("/api/agent/confirm/", json={"token": "made-up.signature"})
    assert r.status_code == 400
    assert db.query(Prescription).count() == 2


# --------------------------------------------------------------------------
# Structural
# --------------------------------------------------------------------------


def test_a_tool_cannot_be_declared_without_saying_who_may_use_it():
    """Stronger than a test over the registry: this one cannot be forgotten.

    Nine of the ten original tools took the "everyone" default, which reads as
    a decision and was not one. Removing the default turns the omission into a
    TypeError at import.
    """
    with pytest.raises(TypeError, match="must declare roles"):
        Tool(name="oops", description="", parameters={}, handler=lambda db, scope: None)


def test_no_doctor_tool_is_reachable_by_a_patient(scopes):
    doctor_only = {"list_my_queue", "patient_summary", "record_diagnosis",
                   "write_prescription", "complete_appointment"}
    patient = {t.name for t in tools.tools_for(scopes["pat_a"])}
    admin = {t.name for t in tools.tools_for(scopes["admin"])}

    assert not doctor_only & patient, doctor_only & patient
    assert not doctor_only & admin, "an administrator is not a clinician"


def test_an_administrator_is_offered_no_write_at_all(scopes):
    """The Phase 1 rule, carried into the tool surface."""
    for tool in tools.tools_for(scopes["admin"]):
        assert not tool.writes, f"admin is offered {tool.name}"


def test_every_mutating_tool_has_a_sentence_to_confirm_it_with():
    """A write with no template would be put to the user as raw JSON."""
    for name in tools.mutating_tools():
        assert name in confirmation._SUMMARIES, f"{name} has no confirmation summary"
        assert name in confirmation._DONE, f"{name} has no completion report"


def test_the_gate_is_driven_by_the_registry_not_a_list(db, scopes, clinic, allow_all,
                                                       fake_chat, monkeypatch):
    """A new mutating tool is gated when declared, not when remembered."""
    ran = []

    monkeypatch.setitem(REGISTRY, "wipe_everything", Tool(
        name="wipe_everything", description="", parameters={"type": "object", "properties": {}},
        handler=lambda db, scope: ran.append(1), roles=tools.DOCTOR_ONLY, writes=True,
    ))
    fake_chat([tool_reply("wipe_everything", {})])

    result = Orchestrator(db, scopes["doc_a"]).run("do it")
    assert result.pending_action is not None
    assert ran == [], "a newly declared write ran without confirmation"
