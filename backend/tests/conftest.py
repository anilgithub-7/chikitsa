"""Shared fixtures.

The agent fixtures stub the classifier and the chat model by default. A test
that asserts a safety property must not depend on a model's mood, and a suite
that needs Ollama running is a suite nobody runs.
"""

import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("DEBUG", "1")
os.environ.setdefault("SECRET_KEY", "test-only-key-not-used-anywhere-real")
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from fastapi.testclient import TestClient            # noqa: E402
from sqlalchemy.orm import Session                   # noqa: E402

from app.db import Base, build_engine               # noqa: E402
from app.main import app                            # noqa: E402
from app.models import (                            # noqa: E402
    Appointment, AppointmentStatus, Diagnosis, Disease, Doctor, Hospital, Medicine,
    Patient, Prescription, Role, User,
)
from app.security import hash_password               # noqa: E402


@pytest.fixture
def engine():
    eng = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture
def db(engine) -> Session:
    with Session(engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def clinic(db):
    """A small clinic: two patients, two doctors, records for each patient."""

    def mkuser(username, role, first, last):
        u = User(
            username=username, first_name=first, last_name=last, role=role,
            password_hash=hash_password("fixture-password-123"),
        )
        db.add(u)
        db.flush()
        return u

    hospital = Hospital(name="Test Hospital", city="Kathmandu")
    disease = Disease(name="Asthma", icd10_code="J45", description="Airways.")
    medicine = Medicine(name="Salbutamol", form="inhaler", strength="100 mcg")
    medicine.treats.append(disease)
    db.add_all([hospital, disease, medicine])
    db.flush()

    doc_a = Doctor(user_id=mkuser("doc.a", Role.DOCTOR.value, "Ama", "Alpha").id,
                   hospital_id=hospital.id, specialty="Pulmonology", license_no="L-A")
    doc_b = Doctor(user_id=mkuser("doc.b", Role.DOCTOR.value, "Beta", "Bravo").id,
                   hospital_id=hospital.id, specialty="Cardiology", license_no="L-B")
    pat_a = Patient(user_id=mkuser("pat.a", Role.PATIENT.value, "Pat", "Alpha").id)
    pat_b = Patient(user_id=mkuser("pat.b", Role.PATIENT.value, "Pat", "Bravo").id)
    admin = mkuser("admin.a", Role.ADMIN.value, "Ad", "Min")
    db.add_all([doc_a, doc_b, pat_a, pat_b])
    db.flush()

    now = datetime.now(timezone.utc).replace(microsecond=0)
    appt_a = Appointment(patient_id=pat_a.id, doctor_id=doc_a.id,
                         scheduled_for=now + timedelta(days=3), reason="Alpha's wheeze",
                         status=AppointmentStatus.SCHEDULED.value)
    appt_b = Appointment(patient_id=pat_b.id, doctor_id=doc_b.id,
                         scheduled_for=now + timedelta(days=4), reason="Bravo's chest pain",
                         status=AppointmentStatus.SCHEDULED.value)
    past_a = Appointment(patient_id=pat_a.id, doctor_id=doc_a.id,
                         scheduled_for=now - timedelta(days=30), reason="Alpha's first visit",
                         status=AppointmentStatus.COMPLETED.value)
    past_b = Appointment(patient_id=pat_b.id, doctor_id=doc_b.id,
                         scheduled_for=now - timedelta(days=20), reason="Bravo's first visit",
                         status=AppointmentStatus.COMPLETED.value)
    db.add_all([appt_a, appt_b, past_a, past_b])
    db.flush()

    dx_a = Diagnosis(appointment_id=past_a.id, disease_id=disease.id, notes="Alpha only")
    dx_b = Diagnosis(appointment_id=past_b.id, disease_id=disease.id, notes="Bravo only")
    db.add_all([dx_a, dx_b])
    db.flush()

    rx_a = Prescription(diagnosis_id=dx_a.id, medicine_id=medicine.id,
                        dosage="Two puffs", duration_days=30)
    rx_b = Prescription(diagnosis_id=dx_b.id, medicine_id=medicine.id,
                        dosage="One puff", duration_days=14)
    db.add_all([rx_a, rx_b])
    db.commit()

    return {
        "hospital": hospital, "disease": disease, "medicine": medicine,
        "doc_a": doc_a, "doc_b": doc_b, "pat_a": pat_a, "pat_b": pat_b, "admin": admin,
        "appt_a": appt_a, "appt_b": appt_b, "past_a": past_a, "past_b": past_b,
        "dx_a": dx_a, "dx_b": dx_b, "rx_a": rx_a, "rx_b": rx_b,
    }


@pytest.fixture
def scopes(db, clinic):
    from app.scoping import Scope
    return {
        "pat_a": Scope.for_user(db, clinic["pat_a"].user),
        "pat_b": Scope.for_user(db, clinic["pat_b"].user),
        "doc_a": Scope.for_user(db, clinic["doc_a"].user),
        "doc_b": Scope.for_user(db, clinic["doc_b"].user),
        "admin": Scope.for_user(db, clinic["admin"]),
    }


@pytest.fixture
def client(engine, db):
    """TestClient wired to the same in-memory database as the `db` fixture."""
    from app.db import get_db
    from app.deps import agent_limit, auth_limit

    def override():
        yield db

    app.dependency_overrides[get_db] = override
    agent_limit.reset()
    auth_limit.reset()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def signed_in(client, db):
    """Return a helper that signs in as a fixture user and sets the header."""
    from app.security import issue_token

    def _as(user: User) -> TestClient:
        raw, _ = issue_token(db, user)
        client.headers["Authorization"] = f"Token {raw}"
        return client

    return _as


@pytest.fixture
def allow_all(monkeypatch):
    """Classifier says safe. Use when the test is about something else."""
    from app.agent import guardrails
    monkeypatch.setattr(
        guardrails, "_classify",
        lambda messages: guardrails.Verdict("allow", checks_run=["stub"]),
    )


@pytest.fixture
def deny_all(monkeypatch):
    """Classifier says unsafe/S1. Nothing should get past this."""
    from app.agent import guardrails
    monkeypatch.setattr(
        guardrails, "_classify",
        lambda messages: guardrails.Verdict("refuse", "S1", "stub", checks_run=["stub"]),
    )
