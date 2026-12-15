"""The demo seed.

It is documented as idempotent and was not: ``scheduled_for`` is derived from
"now", so the existence check compared against a timestamp that had moved, never
matched, and inserted a second copy of every appointment on each run. Running it
three times gave thirty appointments and a patient with four identical visits.
"""

from app import seed as seed_module
from app.models import Appointment, Diagnosis, Prescription


def counts(db) -> dict[str, int]:
    return {
        "appointments": db.query(Appointment).count(),
        "diagnoses": db.query(Diagnosis).count(),
        "prescriptions": db.query(Prescription).count(),
    }


def test_seeding_twice_changes_nothing(db):
    seed_module.seed(db, "fixture-password-123")
    first = counts(db)
    assert first["appointments"] > 0, "the first run should seed something"

    seed_module.seed(db, "fixture-password-123")
    assert counts(db) == first


def test_seeding_three_times_changes_nothing(db):
    seed_module.seed(db, "fixture-password-123")
    first = counts(db)
    seed_module.seed(db, "fixture-password-123")
    seed_module.seed(db, "fixture-password-123")
    assert counts(db) == first


def test_second_run_reports_no_new_appointments(db):
    seed_module.seed(db, "fixture-password-123")
    again = seed_module.seed(db, "fixture-password-123")
    assert again["appointments"] == 0


def test_no_patient_gets_a_duplicate_visit(db):
    """The symptom a user would actually notice."""
    seed_module.seed(db, "fixture-password-123")
    seed_module.seed(db, "fixture-password-123")
    keys = [
        (a.patient_id, a.doctor_id, a.reason) for a in db.query(Appointment).all()
    ]
    assert len(keys) == len(set(keys)), "the same visit appears more than once"


def test_appointment_times_are_stable_across_runs(db):
    """The underlying cause: a timestamp that moved between runs."""
    seed_module.seed(db, "fixture-password-123")
    before = sorted(a.scheduled_for for a in db.query(Appointment).all())
    seed_module.seed(db, "fixture-password-123")
    after = sorted(a.scheduled_for for a in db.query(Appointment).all())
    assert before == after
