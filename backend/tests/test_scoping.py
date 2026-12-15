"""Row-level scoping.

These are the tests that matter most. The project this replaces trusted a
``user_id`` the caller supplied, so every one of these would have failed.
"""

import dataclasses

import pytest
from sqlalchemy import func, select

from app import scoping
from app.scoping import Scope, ScopeError


def count(db, stmt) -> int:
    return db.scalar(select(func.count()).select_from(stmt.subquery())) or 0


def ids(db, stmt) -> set[int]:
    return {row.id for row in db.scalars(stmt).unique()}


def test_patient_sees_only_their_own_appointments(db, scopes, clinic):
    seen = ids(db, scoping.appointments(scopes["pat_a"]))
    assert clinic["appt_a"].id in seen
    assert clinic["appt_b"].id not in seen


def test_patient_sees_only_their_own_diagnoses(db, scopes, clinic):
    assert ids(db, scoping.diagnoses(scopes["pat_a"])) == {clinic["dx_a"].id}


def test_patient_sees_only_their_own_prescriptions(db, scopes, clinic):
    assert ids(db, scoping.prescriptions(scopes["pat_b"])) == {clinic["rx_b"].id}


def test_doctor_sees_only_appointments_booked_with_them(db, scopes, clinic):
    assert ids(db, scoping.appointments(scopes["doc_a"])) == {
        clinic["appt_a"].id, clinic["past_a"].id
    }


def test_doctor_cannot_browse_all_patients(db, scopes, clinic):
    """A clinician reaches a patient through an appointment, not a list."""
    assert ids(db, scoping.patients(scopes["doc_b"])) == {clinic["pat_b"].id}


def test_admin_sees_everything(db, scopes, clinic):
    seen = ids(db, scoping.appointments(scopes["admin"]))
    assert {clinic["appt_a"].id, clinic["appt_b"].id} <= seen


def test_anonymous_cannot_build_a_scope(db):
    with pytest.raises(ScopeError):
        Scope.for_user(db, None)


def test_an_inactive_account_cannot_build_a_scope(db, clinic):
    user = clinic["pat_a"].user
    user.is_active = False
    db.commit()
    with pytest.raises(ScopeError):
        Scope.for_user(db, user)


def test_scope_is_frozen(scopes):
    """A tool cannot widen its own permissions mid-call."""
    with pytest.raises(dataclasses.FrozenInstanceError):
        scopes["pat_a"].patient_id = 999  # type: ignore[misc]


def test_every_scoped_select_is_narrowed_for_a_patient(db, scopes, clinic):
    """Guards against a new select being added without a filter.

    Each function must return strictly fewer rows for a patient than for an
    admin, since the admin can see the other patient's rows.
    """
    for fn in (scoping.appointments, scoping.diagnoses,
               scoping.prescriptions, scoping.patients):
        mine = count(db, fn(scopes["pat_a"]))
        everything = count(db, fn(scopes["admin"]))
        assert mine < everything, f"{fn.__name__} is not narrowing for a patient"


def test_scope_carries_the_callers_name_for_grounding(db, scopes):
    """agent.grounding needs it to allow the caller's own name in an answer."""
    assert scopes["pat_a"].name == "Pat Alpha"
