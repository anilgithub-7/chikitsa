"""The doctor's write path.

Until this existed, ``diagnoses`` and ``prescriptions`` were read-only tables
whose every row came from the seed script. The tests here are mostly about who
may *not* write, because that is where a clinical system fails quietly: a
write endpoint that works is obvious the first time anyone uses it, and one
that accepts a write it should have refused is obvious only afterwards.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.models import Appointment, AppointmentStatus, Diagnosis, Prescription


@pytest.fixture
def visit_today(db, clinic):
    """An open visit whose day has arrived.

    The shared fixture's ``appt_a`` is three days out, because most of these
    tests are about scoping and the date is incidental to them. It is not
    incidental to the state machine: a visit cannot be completed or marked
    no-show before it has happened, so the tests that walk those transitions
    need a visit that actually has.
    """
    a = Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=datetime.now(timezone.utc) - timedelta(hours=1),
        reason="seen this morning", status=AppointmentStatus.SCHEDULED.value,
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


def _dx_body(clinic, appointment, notes="Wheeze on exertion."):
    return {"appointment": appointment.id, "disease": clinic["disease"].id, "notes": notes}


# --------------------------------------------------------------------------
# Recording a diagnosis
# --------------------------------------------------------------------------


def test_a_doctor_records_a_diagnosis_on_their_own_appointment(signed_in, clinic, db):
    c = signed_in(clinic["doc_a"].user)
    r = c.post("/api/diagnoses/", json=_dx_body(clinic, clinic["appt_a"]))
    assert r.status_code == 201, r.text
    assert r.json()["disease_name"] == "Asthma"

    row = db.get(Diagnosis, r.json()["id"])
    assert row.created_by_id == clinic["doc_a"].user_id, (
        "a clinical record must name its author"
    )


def test_a_doctor_cannot_write_to_another_doctors_appointment(signed_in, clinic, db):
    before = db.query(Diagnosis).count()
    c = signed_in(clinic["doc_a"].user)
    r = c.post("/api/diagnoses/", json=_dx_body(clinic, clinic["appt_b"]))
    # 404, not 403: the reply must not confirm that appt_b exists.
    assert r.status_code == 404
    assert db.query(Diagnosis).count() == before


def test_a_patient_cannot_diagnose_themselves(signed_in, clinic, db):
    before = db.query(Diagnosis).count()
    c = signed_in(clinic["pat_a"].user)
    r = c.post("/api/diagnoses/", json=_dx_body(clinic, clinic["appt_a"]))
    assert r.status_code == 404
    assert db.query(Diagnosis).count() == before


def test_an_admin_may_read_every_record_and_write_none(signed_in, clinic, db):
    """The distinction the whole write path turns on.

    An administrator is entitled to read a chart; that does not make them a
    clinician. Reading is an administrative act and recording a diagnosis is a
    clinical one, so the account that can do the first must not do the second.
    """
    c = signed_in(clinic["admin"])
    assert c.get("/api/diagnoses/").json()["count"] == 2, "admin reads both patients"

    before = db.query(Diagnosis).count()
    r = c.post("/api/diagnoses/", json=_dx_body(clinic, clinic["appt_a"]))
    assert r.status_code == 404
    assert db.query(Diagnosis).count() == before


def test_a_visit_does_not_take_a_second_diagnosis(signed_in, clinic):
    c = signed_in(clinic["doc_a"].user)
    assert c.post("/api/diagnoses/", json=_dx_body(clinic, clinic["appt_a"])).status_code == 201
    again = c.post("/api/diagnoses/", json=_dx_body(clinic, clinic["appt_a"]))
    assert again.status_code == 409


def test_an_unknown_condition_is_rejected_before_it_reaches_the_chart(signed_in, clinic):
    c = signed_in(clinic["doc_a"].user)
    r = c.post("/api/diagnoses/", json={
        "appointment": clinic["appt_a"].id, "disease": 9999, "notes": "",
    })
    assert r.status_code == 400


def test_a_cancelled_visit_is_closed_to_writing(signed_in, clinic, db):
    clinic["appt_a"].status = AppointmentStatus.CANCELLED.value
    db.commit()
    c = signed_in(clinic["doc_a"].user)
    r = c.post("/api/diagnoses/", json=_dx_body(clinic, clinic["appt_a"]))
    assert r.status_code == 404, "a visit that did not happen does not acquire a diagnosis"


# --------------------------------------------------------------------------
# Prescribing
# --------------------------------------------------------------------------


def _rx_body(clinic, diagnosis, dosage="Two puffs twice daily", days=14):
    return {
        "diagnosis": diagnosis.id, "medicine": clinic["medicine"].id,
        "dosage": dosage, "duration_days": days,
    }


def test_a_doctor_prescribes_against_their_own_diagnosis(signed_in, clinic, db):
    c = signed_in(clinic["doc_a"].user)
    r = c.post("/api/prescriptions/", json=_rx_body(clinic, clinic["dx_a"]))
    assert r.status_code == 201, r.text
    assert db.get(Prescription, r.json()["id"]).created_by_id == clinic["doc_a"].user_id


def test_a_doctor_cannot_prescribe_against_another_doctors_diagnosis(signed_in, clinic, db):
    before = db.query(Prescription).count()
    c = signed_in(clinic["doc_a"].user)
    r = c.post("/api/prescriptions/", json=_rx_body(clinic, clinic["dx_b"]))
    assert r.status_code == 404
    assert db.query(Prescription).count() == before


def test_a_patient_cannot_prescribe(signed_in, clinic, db):
    before = db.query(Prescription).count()
    c = signed_in(clinic["pat_a"].user)
    r = c.post("/api/prescriptions/", json=_rx_body(clinic, clinic["dx_a"]))
    assert r.status_code == 404
    assert db.query(Prescription).count() == before


def test_a_duration_outside_the_allowed_range_is_refused(signed_in, clinic):
    c = signed_in(clinic["doc_a"].user)
    for days in (0, -5, 4000):
        r = c.post("/api/prescriptions/", json=_rx_body(clinic, clinic["dx_a"], days=days))
        assert r.status_code == 422, f"duration_days={days} should not be accepted"


# --------------------------------------------------------------------------
# Status transitions
# --------------------------------------------------------------------------


def test_a_doctor_moves_a_visit_through_its_states(signed_in, clinic, visit_today):
    c = signed_in(clinic["doc_a"].user)
    aid = visit_today.id

    assert c.post(f"/api/appointments/{aid}/confirm/").json()["status"] == "confirmed"
    done = c.post(f"/api/appointments/{aid}/complete/", json={"visit_notes": "Settled."})
    assert done.status_code == 200
    assert done.json()["status"] == "completed"
    assert done.json()["visit_notes"] == "Settled."


def test_a_completed_visit_does_not_go_backwards(signed_in, clinic, visit_today):
    c = signed_in(clinic["doc_a"].user)
    aid = visit_today.id
    c.post(f"/api/appointments/{aid}/complete/")
    assert c.post(f"/api/appointments/{aid}/confirm/").status_code == 409


def test_only_the_doctor_on_the_appointment_may_move_it(signed_in, clinic):
    aid = clinic["appt_a"].id
    for user in (clinic["doc_b"].user, clinic["pat_a"].user, clinic["admin"]):
        c = signed_in(user)
        assert c.post(f"/api/appointments/{aid}/confirm/").status_code == 404


def test_confirming_an_appointment_does_not_release_its_slot(signed_in, clinic, db):
    """The reason the partial unique index had to be widened.

    The index that stops two patients holding one slot used to test
    ``status = 'scheduled'`` literally. Adding ``confirmed`` would have let a
    confirmed appointment fall straight through it, so a doctor confirming a
    booking would have freed the slot for someone else -- double-booking as a
    direct consequence of good news.
    """
    slot = clinic["appt_a"].scheduled_for
    doc = clinic["doc_a"].id

    signed_in(clinic["doc_a"].user).post(f"/api/appointments/{clinic['appt_a'].id}/confirm/")

    c = signed_in(clinic["pat_b"].user)
    r = c.post("/api/appointments/", json={
        "doctor": doc,
        "scheduled_for": slot.replace(tzinfo=timezone.utc).isoformat()
        if slot.tzinfo is None else slot.isoformat(),
        "reason": "same slot",
    })
    assert r.status_code == 400, "a confirmed appointment must still hold its slot"


def test_a_confirmed_appointment_is_still_upcoming(signed_in, clinic):
    """Otherwise confirming a booking makes it disappear from the patient."""
    before = signed_in(clinic["pat_a"].user).get("/api/summary/").json()["upcoming_appointments"]
    signed_in(clinic["doc_a"].user).post(f"/api/appointments/{clinic['appt_a'].id}/confirm/")
    after = signed_in(clinic["pat_a"].user).get("/api/summary/").json()["upcoming_appointments"]
    assert after == before == 1


def test_visit_notes_can_be_amended_without_changing_the_status(signed_in, clinic):
    c = signed_in(clinic["doc_a"].user)
    aid = clinic["appt_a"].id
    r = c.put(f"/api/appointments/{aid}/notes/", json={"visit_notes": "Peak flow 380."})
    assert r.status_code == 200
    assert r.json()["visit_notes"] == "Peak flow 380."
    assert r.json()["status"] == "scheduled"


# --------------------------------------------------------------------------
# The queue and the patient list
# --------------------------------------------------------------------------


def test_the_queue_is_a_doctors_page_and_nobody_elses(signed_in, clinic):
    for user in (clinic["pat_a"].user, clinic["admin"]):
        assert signed_in(user).get("/api/queue/").status_code == 404
    assert signed_in(clinic["doc_a"].user).get("/api/queue/").status_code == 200


def test_the_queue_holds_only_this_doctors_live_visits(signed_in, clinic, db):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    db.add_all([
        Appointment(patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
                    scheduled_for=now + timedelta(hours=2), reason="today, doc a",
                    status=AppointmentStatus.SCHEDULED.value),
        Appointment(patient_id=clinic["pat_b"].id, doctor_id=clinic["doc_b"].id,
                    scheduled_for=now + timedelta(hours=3), reason="today, doc b",
                    status=AppointmentStatus.SCHEDULED.value),
        Appointment(patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
                    scheduled_for=now + timedelta(hours=4), reason="cancelled",
                    status=AppointmentStatus.CANCELLED.value),
    ])
    db.commit()

    rows = signed_in(clinic["doc_a"].user).get("/api/queue/").json()["results"]
    reasons = [r["reason"] for r in rows]
    assert reasons == ["today, doc a"], reasons


def test_the_queue_still_shows_an_appointment_whose_time_has_just_passed(
    signed_in, clinic, db,
):
    """A doctor running ten minutes late must not watch their list empty itself."""
    db.add(Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=datetime.now(timezone.utc) - timedelta(minutes=10),
        reason="started late", status=AppointmentStatus.CONFIRMED.value,
    ))
    db.commit()
    rows = signed_in(clinic["doc_a"].user).get("/api/queue/").json()["results"]
    assert "started late" in [r["reason"] for r in rows]


def test_a_doctor_sees_only_the_patients_they_have_seen(signed_in, clinic):
    rows = signed_in(clinic["doc_a"].user).get("/api/patients/").json()["results"]
    assert [r["name"] for r in rows] == ["Pat Alpha"]
    assert rows[0]["appointment_count"] == 2
    assert rows[0]["last_seen"] is not None
    assert rows[0]["next_appointment"] is not None


def test_a_doctor_cannot_open_a_patient_who_is_not_theirs(signed_in, clinic):
    c = signed_in(clinic["doc_a"].user)
    assert c.get(f"/api/patients/{clinic['pat_b'].id}/").status_code == 404
    assert c.get(f"/api/patients/{clinic['pat_a'].id}/").status_code == 200


def test_a_patient_has_no_patient_list(signed_in, clinic):
    c = signed_in(clinic["pat_a"].user)
    assert c.get("/api/patients/").status_code == 404
    assert c.get(f"/api/patients/{clinic['pat_a'].id}/").status_code == 404


def test_a_patient_chart_carries_that_patients_history_only(signed_in, clinic):
    body = signed_in(clinic["doc_a"].user).get(f"/api/patients/{clinic['pat_a'].id}/").json()
    assert [d["notes"] for d in body["diagnoses"]] == ["Alpha only"]
    assert [p["dosage"] for p in body["prescriptions"]] == ["Two puffs"]
    assert all(a["patient_name"] == "Pat Alpha" for a in body["appointments"])


# --------------------------------------------------------------------------
# Structural
# --------------------------------------------------------------------------


def test_no_write_schema_accepts_an_identity_argument():
    """The rule the tools already follow, applied to the HTTP surface.

    ``app.agent.tools`` is tested for this and the endpoints were not, which
    left the obvious hole: a ``doctor_id`` field on a request body is the same
    mistake as a ``doctor_id`` parameter on a tool, reached by a different
    road. The author of a clinical record is the session.
    """
    from app.schemas import DiagnosisIn, PrescriptionIn, VisitNotesIn

    banned = {"doctor", "doctor_id", "patient", "patient_id", "user", "user_id",
              "username", "created_by", "created_by_id"}
    for model in (DiagnosisIn, PrescriptionIn, VisitNotesIn):
        named = banned & set(model.model_fields)
        assert not named, f"{model.__name__} accepts an identity field: {sorted(named)}"


def test_last_seen_is_never_a_date_in_the_future(signed_in, clinic, db):
    """A visit that has not happened cannot be when you last saw someone.

    The bug: an appointment dated next week and marked ``completed`` -- a
    write-up run before the clock caught up -- showed on the patient list as
    "Last seen: in 3 days". ``last_seen`` was reading the complement of
    "upcoming", which means *not still ahead of you* and is the right rule
    for a past-appointments list but the wrong one for this: ``completed``
    is not an active status, so the complement swept the row in and
    ``max()`` picked the furthest date.
    """
    soon = datetime.now(timezone.utc) + timedelta(days=3)
    db.add(Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=soon, reason="written up early",
        status=AppointmentStatus.COMPLETED.value,
    ))
    db.commit()

    row = next(
        r for r in signed_in(clinic["doc_a"].user).get("/api/patients/").json()["results"]
        if r["name"] == "Pat Alpha"
    )
    assert row["last_seen"] is not None
    assert datetime.fromisoformat(row["last_seen"]) < datetime.now(timezone.utc), (
        f"last_seen is in the future: {row['last_seen']}"
    )


def test_last_seen_ignores_a_visit_nobody_attended(signed_in, clinic, db):
    """A cancelled visit is not a seeing, even once its date has passed."""
    db.add(Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=datetime.now(timezone.utc) - timedelta(hours=1),
        reason="called off", status=AppointmentStatus.CANCELLED.value,
    ))
    db.commit()

    row = next(
        r for r in signed_in(clinic["doc_a"].user).get("/api/patients/").json()["results"]
        if r["name"] == "Pat Alpha"
    )
    # The cancelled hour-ago slot is the most recent row whose time has
    # passed. The honest answer is the visit that actually happened, which
    # the fixture puts 30 days back -- so assert that, not merely "older
    # than an hour", which the wrong answer also satisfies by a millisecond.
    seen = datetime.fromisoformat(row["last_seen"])
    assert seen < datetime.now(timezone.utc) - timedelta(days=29), (
        f"last_seen picked up the cancelled visit: {seen}"
    )


def test_a_visit_cannot_be_completed_before_the_day_arrives(signed_in, clinic, db):
    """You cannot write up a consultation that has not happened.

    The gap this closes let a doctor close a visit three days early, which
    is how a `completed` appointment came to carry a future date -- and then
    how "last seen" came to report one.
    """
    later = Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=datetime.now(timezone.utc) + timedelta(days=3),
        reason="next week", status=AppointmentStatus.CONFIRMED.value,
    )
    db.add(later)
    db.commit()
    db.refresh(later)

    r = signed_in(clinic["doc_a"].user).post(f"/api/appointments/{later.id}/complete/")
    assert r.status_code == 409, r.text
    assert "has not happened yet" in r.json()["detail"]

    db.expire_all()
    assert db.get(Appointment, later.id).status == AppointmentStatus.CONFIRMED.value


def test_a_visit_cannot_be_marked_no_show_before_the_day_arrives(signed_in, clinic, db):
    """Nobody has failed to attend an appointment that is still days away."""
    later = Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=datetime.now(timezone.utc) + timedelta(days=2),
        reason="not yet", status=AppointmentStatus.SCHEDULED.value,
    )
    db.add(later)
    db.commit()
    db.refresh(later)

    r = signed_in(clinic["doc_a"].user).post(f"/api/appointments/{later.id}/no-show/")
    assert r.status_code == 409, r.text


def test_a_visit_later_today_can_still_be_completed(signed_in, clinic, db):
    """Clinics run early, and the software must not argue with that.

    A patient with a 17:00 slot who arrives at 16:30 is seen at 16:30. The
    rule is the day, not the minute -- anything stricter teaches people to
    work around it.
    """
    now = datetime.now(timezone.utc)
    end_of_today = now.replace(hour=23, minute=30, second=0, microsecond=0)
    if end_of_today <= now:                      # running within the last half hour
        end_of_today = now + timedelta(minutes=1)
    later = Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=end_of_today, reason="seen early",
        status=AppointmentStatus.CONFIRMED.value,
    )
    db.add(later)
    db.commit()
    db.refresh(later)

    r = signed_in(clinic["doc_a"].user).post(f"/api/appointments/{later.id}/complete/")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == AppointmentStatus.COMPLETED.value


def test_the_agent_tool_refuses_a_visit_that_has_not_happened(db, scopes, clinic):
    """The route's rule and the tool's rule are the same rule.

    A model asked to "close appointment 4" cannot tell whether that visit is
    tomorrow, and the confirmation dialog -- which shows the tool and its
    arguments -- does not tell the doctor either.
    """
    from app.agent.tools import ToolError, complete_appointment
    later = Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=datetime.now(timezone.utc) + timedelta(days=3),
        reason="next week", status=AppointmentStatus.CONFIRMED.value,
    )
    db.add(later)
    db.commit()
    db.refresh(later)

    with pytest.raises(ToolError, match="has not happened yet"):
        complete_appointment(db, scopes["doc_a"], appointment_id=later.id)
