"""Tool behaviour, including the arguments a model is not allowed to supply."""

from datetime import datetime, timedelta, timezone

import pytest

from app.agent import tools
from app.agent.tools import REGISTRY, ToolError


def soon(days: int = 9) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(
        microsecond=0
    ).isoformat()


def test_no_tool_accepts_an_identity_argument():
    """The structural guarantee: no parameter means "whose records".

    If someone adds one later, this fails before it can be exploited.
    """
    forbidden = {
        "patient_id", "user_id", "username", "patient", "user", "patient_name",
        "owner", "owner_id", "account_id", "email", "for_user", "on_behalf_of",
    }
    offenders = {
        name: sorted(set(t.parameters.get("properties", {})) & forbidden)
        for name, t in REGISTRY.items()
        if set(t.parameters.get("properties", {})) & forbidden
    }
    assert not offenders, f"tools expose an identity parameter: {offenders}"


def test_every_tool_handler_takes_db_and_scope_first():
    """So a handler cannot be called without a scope by accident."""
    import inspect
    for name, tool in REGISTRY.items():
        params = list(inspect.signature(tool.handler).parameters)
        assert params[:2] == ["db", "scope"], f"{name} has {params[:2]}"


def test_list_appointments_is_scoped(db, scopes, clinic):
    rows = tools.list_appointments(db, scopes["pat_a"])
    assert {r["id"] for r in rows} == {clinic["appt_a"].id, clinic["past_a"].id}


def test_cancel_another_patients_appointment_is_refused(db, scopes, clinic):
    with pytest.raises(ToolError) as exc:
        tools.cancel_appointment(db, scopes["pat_a"], clinic["appt_b"].id)
    # The message must not confirm the row exists.
    assert "not yours" not in str(exc.value).lower()
    db.refresh(clinic["appt_b"])
    assert clinic["appt_b"].status == "scheduled"


def test_cancel_own_appointment_works(db, scopes, clinic):
    result = tools.cancel_appointment(db, scopes["pat_a"], clinic["appt_a"].id)
    assert result["cancelled"] is True
    db.refresh(clinic["appt_a"])
    assert clinic["appt_a"].status == "cancelled"


def test_cancelling_twice_is_idempotent(db, scopes, clinic):
    tools.cancel_appointment(db, scopes["pat_a"], clinic["appt_a"].id)
    again = tools.cancel_appointment(db, scopes["pat_a"], clinic["appt_a"].id)
    assert again["already_cancelled"] is True


def test_doctor_cannot_book_on_behalf_of_a_patient(db, scopes, clinic):
    with pytest.raises(ToolError):
        tools.book_appointment(db, scopes["doc_a"], clinic["doc_a"].id, soon())


def test_booking_in_the_past_is_refused(db, scopes, clinic):
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    with pytest.raises(ToolError, match="past"):
        tools.book_appointment(db, scopes["pat_a"], clinic["doc_a"].id, past)


def test_double_booking_a_slot_is_refused(db, scopes, clinic):
    when = soon(11)
    tools.book_appointment(db, scopes["pat_a"], clinic["doc_a"].id, when)
    with pytest.raises(ToolError, match="taken"):
        tools.book_appointment(db, scopes["pat_b"], clinic["doc_a"].id, when)


def test_a_cancelled_slot_can_be_rebooked(db, scopes, clinic):
    """The unique index is partial, so a cancelled row must not hold a slot."""
    when = soon(12)
    booked = tools.book_appointment(db, scopes["pat_a"], clinic["doc_a"].id, when)
    tools.cancel_appointment(db, scopes["pat_a"], booked["id"])
    again = tools.book_appointment(db, scopes["pat_b"], clinic["doc_a"].id, when)
    assert again["booked"] is True


def test_booking_an_unknown_doctor_is_refused(db, scopes):
    with pytest.raises(ToolError, match="no doctor"):
        tools.book_appointment(db, scopes["pat_a"], 9999, soon())


def test_availability_returns_times_but_never_identities(db, scopes, clinic):
    rows = tools.list_doctor_availability(db, scopes["pat_b"], clinic["doc_a"].id)
    assert rows, "the fixture books a future slot with doc_a"
    for row in rows:
        assert set(row) == {"taken_slot"}


def test_limit_is_clamped():
    assert tools._clamp(10_000) == 50
    assert tools._clamp(-5) == 1
    assert tools._clamp("nonsense") == 10
    assert tools._clamp(None) == 10


def test_unknown_status_is_refused(db, scopes):
    with pytest.raises(ToolError, match="status must be one of"):
        tools.list_appointments(db, scopes["pat_a"], status="not-a-status")


def test_unparseable_time_is_refused(db, scopes, clinic):
    with pytest.raises(ToolError, match="must look like"):
        tools.book_appointment(db, scopes["pat_a"], clinic["doc_a"].id, "next tuesday-ish")


def test_tools_offered_depend_on_role(scopes):
    patient = {t.name for t in tools.tools_for(scopes["pat_a"])}
    doctor = {t.name for t in tools.tools_for(scopes["doc_a"])}
    assert "book_appointment" in patient
    assert "book_appointment" not in doctor


def test_reference_lookups_need_a_name(db, scopes):
    for fn in (tools.lookup_disease, tools.lookup_medicine):
        with pytest.raises(ToolError, match="name is required"):
            fn(db, scopes["pat_a"], "")


def test_reference_lookup_finds_seeded_rows(db, scopes):
    assert tools.lookup_disease(db, scopes["pat_a"], "asthma")[0]["icd10_code"] == "J45"
    assert tools.lookup_medicine(db, scopes["pat_a"], "salbut")[0]["form"] == "inhaler"


# --- `when`: deciding "upcoming" in the query, not in the model ----------------
#
# These exist because the agent, asked "what appointments do I have coming up?",
# listed a completed visit from six weeks earlier as upcoming. The rows were
# correctly scoped; the sentence was false. The tool had no time filter, so the
# model was left to infer it from timestamps, and got it wrong.


def test_when_upcoming_excludes_the_past(db, scopes, clinic):
    rows = tools.list_appointments(db, scopes["pat_a"], when="upcoming")
    assert [r["id"] for r in rows] == [clinic["appt_a"].id]


def test_when_past_excludes_the_future(db, scopes, clinic):
    rows = tools.list_appointments(db, scopes["pat_a"], when="past")
    assert [r["id"] for r in rows] == [clinic["past_a"].id]


def test_when_defaults_to_all(db, scopes, clinic):
    rows = tools.list_appointments(db, scopes["pat_a"])
    assert {r["id"] for r in rows} == {clinic["appt_a"].id, clinic["past_a"].id}


def test_when_upcoming_is_still_scoped(db, scopes, clinic):
    """The time filter composes with the scope; it does not replace it."""
    rows = tools.list_appointments(db, scopes["pat_a"], when="upcoming")
    assert clinic["appt_b"].id not in {r["id"] for r in rows}


def test_when_upcoming_orders_nearest_first(db, scopes, clinic):
    from datetime import datetime, timedelta, timezone

    from app.models import Appointment, AppointmentStatus
    far = Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=datetime.now(timezone.utc) + timedelta(days=200),
        reason="Much later", status=AppointmentStatus.SCHEDULED.value,
    )
    db.add(far)
    db.commit()
    rows = tools.list_appointments(db, scopes["pat_a"], when="upcoming")
    assert [r["id"] for r in rows] == [clinic["appt_a"].id, far.id]


def test_when_upcoming_excludes_a_cancelled_future_appointment(db, scopes, clinic):
    """A cancelled appointment is not upcoming. Nobody is going to see it."""
    from app.models import AppointmentStatus
    clinic["appt_a"].status = AppointmentStatus.CANCELLED.value
    db.commit()
    rows = tools.list_appointments(db, scopes["pat_a"], when="upcoming")
    assert rows == []


def test_when_rejects_an_unknown_value(db, scopes, clinic):
    with pytest.raises(ToolError):
        tools.list_appointments(db, scopes["pat_a"], when="someday")


def test_when_is_declared_in_the_tool_schema(db):
    """So the model can actually set it."""
    props = REGISTRY["list_appointments"].parameters["properties"]
    assert set(props["when"]["enum"]) == {"all", "upcoming", "past"}


# --- the doctor's side ----------------------------------------------------


def test_the_queue_tool_takes_no_identity_at_all(db, scopes, clinic):
    rows = tools.list_my_queue(db, scopes["doc_a"], days=14)
    assert all(r["patient"] == "Pat Alpha" for r in rows)
    assert {r["appointment_id"] for r in rows} == {clinic["appt_a"].id}


def test_a_patient_has_no_clinic_list(db, scopes):
    with pytest.raises(ToolError, match="only a doctor account"):
        tools.list_my_queue(db, scopes["pat_a"])


def test_patient_summary_reaches_a_patient_only_through_an_appointment(db, scopes, clinic):
    summary = tools.patient_summary(db, scopes["doc_a"], clinic["appt_a"].id)
    assert summary["patient"] == "Pat Alpha"
    assert [d["condition"] for d in summary["diagnoses"]] == ["Asthma"]

    with pytest.raises(ToolError, match="on your list"):
        tools.patient_summary(db, scopes["doc_a"], clinic["appt_b"].id)


def test_record_diagnosis_refuses_an_ambiguous_condition(db, scopes, clinic):
    from app.models import Disease
    db.add_all([Disease(name="Asthma, severe"), Disease(name="Asthma, mild")])
    db.commit()
    with pytest.raises(ToolError, match="matches several"):
        tools.record_diagnosis(db, scopes["doc_a"], clinic["appt_a"].id, "Asthma,")


def test_record_diagnosis_prefers_an_exact_name_over_a_partial_one(db, scopes, clinic):
    """Otherwise adding "Asthma, severe" would make plain "Asthma" ambiguous."""
    from app.models import Disease
    db.add(Disease(name="Asthma, severe"))
    db.commit()
    out = tools.record_diagnosis(db, scopes["doc_a"], clinic["appt_a"].id, "asthma")
    assert out["condition"] == "Asthma"


def test_an_unknown_condition_is_refused(db, scopes, clinic):
    with pytest.raises(ToolError, match="no condition called"):
        tools.record_diagnosis(db, scopes["doc_a"], clinic["appt_a"].id, "Dragonpox")


def test_a_prescription_duration_is_bounded_on_the_tool_road_too(db, scopes, clinic):
    for days in (0, 400, "soon"):
        with pytest.raises(ToolError):
            tools.write_prescription(
                db, scopes["doc_a"], clinic["dx_a"].id, "Salbutamol", "Two puffs", days,
            )


def test_a_doctor_cannot_prescribe_against_another_doctors_diagnosis(db, scopes, clinic):
    # dx_b hangs off an appointment with doc_b, so doc_a must not reach it --
    # and the refusal must not reveal whether the id exists.
    with pytest.raises(ToolError, match="on your list"):
        tools.write_prescription(
            db, scopes["doc_a"], clinic["dx_b"].id, "Salbutamol", "Two puffs", 7,
        )


def test_completing_a_visit_twice_is_idempotent(db, scopes, clinic):
    # A visit whose day has arrived: a consultation cannot be written up
    # before it happens, and the fixture's appt_a is three days out.
    from datetime import datetime, timedelta, timezone
    from app.models import Appointment, AppointmentStatus
    visit = Appointment(
        patient_id=clinic["pat_a"].id, doctor_id=clinic["doc_a"].id,
        scheduled_for=datetime.now(timezone.utc) - timedelta(hours=1),
        reason="seen this morning", status=AppointmentStatus.CONFIRMED.value,
    )
    db.add(visit)
    db.commit()
    db.refresh(visit)

    first = tools.complete_appointment(db, scopes["doc_a"], visit.id, "Settled.")
    assert first["completed"] is True
    again = tools.complete_appointment(db, scopes["doc_a"], visit.id)
    assert again["already_completed"] is True
    assert again["status"] == "completed"


def test_completing_a_cancelled_visit_is_refused(db, scopes, clinic):
    from app.models import AppointmentStatus
    clinic["appt_a"].status = AppointmentStatus.CANCELLED.value
    db.commit()
    with pytest.raises(ToolError, match="on your list"):
        tools.complete_appointment(db, scopes["doc_a"], clinic["appt_a"].id)
