"""HTTP surface.

The routes and the agent tools read through the same scoping selects, so these
tests also check that the two surfaces cannot drift apart.
"""

from datetime import datetime, timedelta, timezone

import pytest


def soon(days: int = 11) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(
        microsecond=0
    ).isoformat()


# --- authentication -------------------------------------------------------


def test_endpoints_require_authentication(client, clinic):
    for path in ["/api/appointments/", "/api/diagnoses/", "/api/prescriptions/",
                 "/api/summary/", "/api/auth/me/", "/api/agent/tools/"]:
        assert client.get(path).status_code == 401, path
    assert client.post("/api/agent/ask/", json={"question": "hi"}).status_code == 401


def test_a_garbage_token_is_rejected(client, clinic):
    client.headers["Authorization"] = "Token not-a-real-token"
    assert client.get("/api/auth/me/").status_code == 401


def test_register_creates_a_patient_and_cannot_grant_a_role(client, db):
    response = client.post("/api/auth/register/", json={
        "username": "newcomer",
        "password": "a-long-enough-password",
        "role": "admin",          # not a field on the schema -- ignored
        "is_active": True,
    })
    assert response.status_code == 201
    assert response.json()["user"]["role"] == "patient"

    from sqlalchemy import select
    from app.models import User
    user = db.scalar(select(User).where(User.username == "newcomer"))
    assert user.role == "patient"


def test_register_rejects_a_weak_password(client, db):
    for password in ["short", "password", "1234567890123"]:
        r = client.post("/api/auth/register/", json={
            "username": f"weak{len(password)}", "password": password,
        })
        assert r.status_code == 422, password


def test_register_rejects_a_duplicate_username(client, clinic):
    r = client.post("/api/auth/register/", json={
        "username": "pat.a", "password": "a-long-enough-password",
    })
    assert r.status_code == 400


def test_login_gives_the_same_message_for_a_bad_user_and_a_bad_password(client, clinic):
    bad_user = client.post("/api/auth/login/",
                           json={"username": "nobody", "password": "whatever-123"})
    bad_pass = client.post("/api/auth/login/",
                           json={"username": "pat.a", "password": "wrong-password-1"})
    assert bad_user.status_code == bad_pass.status_code == 400
    assert bad_user.json() == bad_pass.json()


def test_login_then_me_round_trips(client, clinic):
    r = client.post("/api/auth/login/",
                    json={"username": "pat.a", "password": "fixture-password-123"})
    assert r.status_code == 200
    token = r.json()["token"]
    client.headers["Authorization"] = f"Token {token}"
    assert client.get("/api/auth/me/").json()["username"] == "pat.a"


def test_logout_invalidates_the_token(client, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    assert client.post("/api/auth/logout/").status_code == 204
    assert client.get("/api/auth/me/").status_code == 401


def test_an_expired_token_is_rejected(client, db, clinic):
    from app.models import AuthToken
    from app.security import issue_token
    from sqlalchemy import select

    raw, _ = issue_token(db, clinic["pat_a"].user)
    record = db.scalar(select(AuthToken))
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    client.headers["Authorization"] = f"Token {raw}"
    assert client.get("/api/auth/me/").status_code == 401


def test_tokens_are_not_stored_in_the_clear(db, clinic):
    """A database read must not hand over working credentials."""
    from app.models import AuthToken
    from app.security import issue_token
    from sqlalchemy import select

    raw, _ = issue_token(db, clinic["pat_a"].user)
    stored = db.scalar(select(AuthToken.token_hash))
    assert stored != raw
    assert len(stored) == 64


# --- scoping over HTTP ----------------------------------------------------


def test_appointment_list_is_scoped(client, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    ids = {row["id"] for row in client.get("/api/appointments/").json()["results"]}
    assert clinic["appt_a"].id in ids
    assert clinic["appt_b"].id not in ids


def test_fetching_another_patients_appointment_by_id_is_404(client, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    r = client.get(f"/api/appointments/{clinic['appt_b'].id}/")
    assert r.status_code == 404


def test_cancelling_another_patients_appointment_is_404(client, db, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    r = client.post(f"/api/appointments/{clinic['appt_b'].id}/cancel/")
    assert r.status_code == 404
    db.refresh(clinic["appt_b"])
    assert clinic["appt_b"].status == "scheduled"


def test_diagnoses_and_prescriptions_are_scoped(client, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    dx = {r["id"] for r in client.get("/api/diagnoses/").json()["results"]}
    rx = {r["id"] for r in client.get("/api/prescriptions/").json()["results"]}
    assert dx == {clinic["dx_a"].id}
    assert rx == {clinic["rx_a"].id}


def test_doctor_sees_their_own_appointments_only(client, clinic, signed_in):
    signed_in(clinic["doc_b"].user)
    ids = {r["id"] for r in client.get("/api/appointments/").json()["results"]}
    assert ids == {clinic["appt_b"].id, clinic["past_b"].id}


def test_summary_counts_are_scoped(client, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    data = client.get("/api/summary/").json()
    assert data["role"] == "patient"
    assert data["diagnoses"] == 1
    assert data["prescriptions"] == 1
    assert data["patients_in_reach"] == 1


def test_every_list_endpoint_returns_the_same_envelope(client, clinic, signed_in):
    """No endpoint returns a bare array a client has to hope is short."""
    signed_in(clinic["pat_a"].user)
    for path in ["/api/appointments/", "/api/diagnoses/", "/api/prescriptions/",
                 "/api/doctors/", "/api/hospitals/", "/api/medicines/",
                 "/api/conversations/"]:
        body = client.get(path).json()
        assert set(body) == {"count", "results"}, path
        assert isinstance(body["results"], list), path


# --- booking --------------------------------------------------------------


def test_booking_through_http_uses_the_same_rules_as_the_agent(client, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    when = soon()
    ok = client.post("/api/appointments/", json={
        "doctor": clinic["doc_a"].id, "scheduled_for": when, "reason": "review",
    })
    assert ok.status_code == 201

    clash = client.post("/api/appointments/", json={
        "doctor": clinic["doc_a"].id, "scheduled_for": when,
    })
    assert clash.status_code == 400
    assert "taken" in clash.json()["detail"]


def test_booking_in_the_past_is_rejected_over_http(client, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    past = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    r = client.post("/api/appointments/",
                    json={"doctor": clinic["doc_a"].id, "scheduled_for": past})
    assert r.status_code == 400


def test_a_doctor_cannot_book_through_http(client, clinic, signed_in):
    signed_in(clinic["doc_a"].user)
    r = client.post("/api/appointments/",
                    json={"doctor": clinic["doc_a"].id, "scheduled_for": soon(13)})
    assert r.status_code == 400


def test_availability_exposes_times_only(client, clinic, signed_in):
    signed_in(clinic["pat_b"].user)
    taken = client.get(f"/api/doctors/{clinic['doc_a'].id}/availability/").json()["taken"]
    assert taken
    for slot in taken:
        assert set(slot) == {"taken_slot"}


# --- agent endpoint -------------------------------------------------------


@pytest.fixture
def stub_model(monkeypatch):
    class Fake:
        def __init__(self, **kw):
            pass

        def chat(self, model, messages, tools=None, options=None):
            return {"message": {"content": "You have one appointment on Friday."}}

    monkeypatch.setattr("ollama.Client", Fake)


def test_ask_stores_the_exchange(client, clinic, signed_in, allow_all, stub_model):
    signed_in(clinic["pat_a"].user)
    r = client.post("/api/agent/ask/", json={"question": "what are my appointments?"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"].startswith("You have one")

    detail = client.get(f"/api/conversations/{body['conversation_id']}/").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]


def test_conversations_are_private(client, db, clinic, signed_in):
    from app.models import Conversation
    theirs = Conversation(user_id=clinic["pat_b"].user.id, title="Pat Bravo's chat")
    db.add(theirs)
    db.commit()

    signed_in(clinic["pat_a"].user)
    assert client.get(f"/api/conversations/{theirs.id}/").status_code == 404
    assert client.delete(f"/api/conversations/{theirs.id}/").status_code == 404
    assert client.get("/api/conversations/").json()["count"] == 0


def test_ask_rejects_an_empty_question(client, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    assert client.post("/api/agent/ask/", json={"question": "   "}).status_code == 422


def test_tool_list_reflects_the_role(client, clinic, signed_in):
    signed_in(clinic["pat_a"].user)
    patient = {t["name"] for t in client.get("/api/agent/tools/").json()["tools"]}
    signed_in(clinic["doc_a"].user)
    doctor = {t["name"] for t in client.get("/api/agent/tools/").json()["tools"]}
    assert "book_appointment" in patient
    assert "book_appointment" not in doctor


def test_agent_endpoint_is_throttled(client, clinic, signed_in, allow_all, stub_model, monkeypatch):
    """One user must not be able to saturate the box."""
    from app.deps import agent_limit
    monkeypatch.setattr(agent_limit, "per_minute", 3)
    agent_limit.reset()

    signed_in(clinic["pat_a"].user)
    codes = [
        client.post("/api/agent/ask/", json={"question": f"q{i}"}).status_code
        for i in range(5)
    ]
    agent_limit.reset()
    assert 429 in codes, f"no throttling applied: {codes}"


# --- health ---------------------------------------------------------------


def test_health_is_public_and_reports_each_dependency(client, db):
    r = client.get("/api/health/")
    assert r.status_code in (200, 503)
    body = r.json()
    assert set(body) == {"database", "provider", "chat_model", "guard_model"}
    assert body["database"] == "ok"


# --- one definition of "upcoming" ---------------------------------------------
#
# The list endpoint tested only the date and the dashboard also tested the
# status, so a cancelled future appointment was upcoming in one and not the
# other. A patient reading both saw two different answers to one question.


def test_list_and_summary_agree_on_upcoming(signed_in, db, clinic):
    c = signed_in(clinic["pat_a"].user)
    listed = c.get("/api/appointments/?upcoming=true").json()
    summary = c.get("/api/summary/").json()
    assert listed["count"] == summary["upcoming_appointments"]


def test_a_cancelled_future_appointment_is_upcoming_in_neither(signed_in, db, clinic):
    from app.models import AppointmentStatus
    clinic["appt_a"].status = AppointmentStatus.CANCELLED.value
    db.commit()

    c = signed_in(clinic["pat_a"].user)
    listed = c.get("/api/appointments/?upcoming=true").json()
    summary = c.get("/api/summary/").json()
    assert listed["count"] == 0
    assert summary["upcoming_appointments"] == 0


def test_upcoming_is_defined_in_exactly_one_place():
    """Guards against a copy of the rule drifting away from the original.

    The bug this remembers: the list endpoint and the dashboard each decided
    for themselves what "upcoming" meant, they disagreed about a cancelled
    future appointment, and a patient reading both saw two different counts
    for one question. Two copies in two routers.

    The test asserts the date comparison appears in ``scoping.py`` and nowhere
    else. It once asserted a single *line*, which was too strong: the doctor's
    queue window legitimately starts at the beginning of today rather than at
    this instant, so it is a second comparison -- a different rule, not a
    second copy of this one. Keeping both inside the one module is what
    matters, because that is where a reviewer sees them together; a third copy
    inside a router or a tool is the failure worth catching, and still fails.
    """
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parent.parent / "app"
    pattern = re.compile(r"scheduled_for\s*>=")
    files = sorted({
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        for line in p.read_text(encoding="utf-8").splitlines()
        if pattern.search(line)
    })
    assert files == ["scoping.py"], (
        f"'upcoming' is decided outside app/scoping.py: {files}"
    )
