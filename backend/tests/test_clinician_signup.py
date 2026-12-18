"""Clinician self-signup, and the reason it is gated.

The doctor role is read access to other people's medical records. Every test
here exists to pin down one claim: that holding the clinic's code is the only
way to obtain it through this route, and that failing to hold it leaves you
with nothing -- not a patient account, not a half-created user.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import Doctor, Role, User


@pytest.fixture
def code(monkeypatch):
    """Open clinician signup with a known code, for this test only."""
    settings = get_settings()
    monkeypatch.setattr(settings, "clinician_signup_code", "clinic-code-abc123")
    return "clinic-code-abc123"


def payload(**over):
    body = {
        "username": "new.doctor",
        "password": "a-long-enough-password",
        "access_code": "clinic-code-abc123",
        "first_name": "New",
        "last_name": "Doctor",
        "hospital_id": 1,
        "specialty": "Dermatology",
        "license_no": "NMC-99999",
    }
    body.update(over)
    return body


# --- the happy path -------------------------------------------------------

def test_a_clinician_with_the_code_is_created_as_a_doctor(client, db, clinic, code):
    r = client.post("/api/auth/register-clinician/",
                    json=payload(hospital_id=clinic["hospital"].id))
    assert r.status_code == 201
    body = r.json()
    assert body["user"]["role"] == "doctor"
    assert body["user"]["profile"]["specialty"] == "Dermatology"
    assert body["token"]

    user = db.scalar(select(User).where(User.username == "new.doctor"))
    assert user.role == Role.DOCTOR.value


def test_the_new_account_can_immediately_reach_the_queue(client, db, clinic, code):
    r = client.post("/api/auth/register-clinician/",
                    json=payload(hospital_id=clinic["hospital"].id))
    client.headers["Authorization"] = f"Token {r.json()['token']}"
    assert client.get("/api/queue/").status_code == 200
    assert client.get("/api/patients/").status_code == 200


def test_a_doctor_row_is_created_alongside_the_user(client, db, clinic, code):
    client.post("/api/auth/register-clinician/",
                json=payload(hospital_id=clinic["hospital"].id))
    doctor = db.scalar(select(Doctor).where(Doctor.license_no == "NMC-99999"))
    assert doctor is not None
    assert doctor.hospital_id == clinic["hospital"].id


# --- the gate -------------------------------------------------------------

def test_signup_is_closed_when_no_code_is_configured(client, clinic, monkeypatch):
    """The default is closed, not open.

    A deployment that has not configured a code has not decided to allow
    clinician self-signup, and guessing that it meant to is the wrong default
    for a route that hands out access to medical records.
    """
    monkeypatch.setattr(get_settings(), "clinician_signup_code", "")
    r = client.post("/api/auth/register-clinician/",
                    json=payload(hospital_id=clinic["hospital"].id))
    assert r.status_code == 403


def test_a_wrong_code_is_refused(client, clinic, code):
    r = client.post("/api/auth/register-clinician/",
                    json=payload(hospital_id=clinic["hospital"].id,
                                 access_code="not-the-code"))
    assert r.status_code == 403


def test_a_refused_signup_creates_nothing(client, db, clinic, code):
    before = db.scalar(select(func.count()).select_from(User))
    client.post("/api/auth/register-clinician/",
                json=payload(hospital_id=clinic["hospital"].id, access_code="wrong"))
    assert db.scalar(select(func.count()).select_from(User)) == before
    assert db.scalar(select(User).where(User.username == "new.doctor")) is None


def test_the_code_is_not_echoed_back(client, clinic, code):
    """A refusal must not confirm any part of the real code."""
    r = client.post("/api/auth/register-clinician/",
                    json=payload(hospital_id=clinic["hospital"].id,
                                 access_code="clinic-code-abc124"))
    assert code not in r.text
    assert "abc12" not in r.text


# --- role cannot be asserted ----------------------------------------------

def test_the_patient_route_still_cannot_make_a_doctor(client, db, clinic):
    """The original hole, pinned shut.

    `role` is absent from `RegisterIn`, so sending one is ignored by pydantic
    rather than honoured. This asserts the outcome rather than the mechanism,
    because the mechanism could change.
    """
    r = client.post("/api/auth/register/", json={
        "username": "sneaky",
        "password": "a-long-enough-password",
        "role": "doctor",
        "first_name": "Sneaky",
    })
    assert r.status_code == 201
    assert r.json()["user"]["role"] == "patient"
    assert db.scalar(select(User).where(User.username == "sneaky")).role == Role.PATIENT.value


def test_the_clinician_route_ignores_a_role_field_too(client, db, clinic, code):
    r = client.post("/api/auth/register-clinician/",
                    json=payload(hospital_id=clinic["hospital"].id, role="admin"))
    assert r.status_code == 201
    assert r.json()["user"]["role"] == "doctor"


# --- ordinary validation --------------------------------------------------

def test_a_duplicate_username_is_refused(client, clinic, code):
    r = client.post("/api/auth/register-clinician/",
                    json=payload(username="doc.a", hospital_id=clinic["hospital"].id))
    assert r.status_code == 400
    assert "taken" in r.json()["detail"].lower()


def test_a_duplicate_licence_is_refused(client, clinic, code):
    """Two doctors cannot share a licence number.

    The column is unique, so without this check the request would surface as a
    500 from an IntegrityError rather than a 400 the form can show.
    """
    r = client.post("/api/auth/register-clinician/",
                    json=payload(license_no="L-A", hospital_id=clinic["hospital"].id))
    assert r.status_code == 400
    assert "licence" in r.json()["detail"].lower()


def test_an_unknown_clinic_is_refused(client, clinic, code):
    r = client.post("/api/auth/register-clinician/",
                    json=payload(hospital_id=9999))
    assert r.status_code == 400


def test_a_short_password_is_refused(client, clinic, code):
    r = client.post("/api/auth/register-clinician/",
                    json=payload(password="short", hospital_id=clinic["hospital"].id))
    assert r.status_code == 422


def test_a_negative_fee_is_refused(client, clinic, code):
    r = client.post("/api/auth/register-clinician/",
                    json=payload(consultation_fee=-1, hospital_id=clinic["hospital"].id))
    assert r.status_code == 422


def test_names_are_required_for_a_clinician(client, clinic, code):
    """A patient may stay anonymous; a clinician may not.

    Their name appears on every diagnosis they record, so an empty one would
    produce a clinical record authored by nobody.
    """
    r = client.post("/api/auth/register-clinician/",
                    json=payload(first_name="", hospital_id=clinic["hospital"].id))
    assert r.status_code == 422


# --- the clinic list ------------------------------------------------------

def test_the_clinic_list_is_public(client, clinic):
    """The signup form needs it before anyone has a token."""
    r = client.get("/api/auth/clinics/")
    assert r.status_code == 200
    assert r.json()["count"] >= 1


def test_the_clinic_list_exposes_only_name_and_city(client, clinic):
    r = client.get("/api/auth/clinics/")
    assert set(r.json()["results"][0]) == {"id", "name", "city"}


def test_the_scoped_hospital_endpoint_still_needs_a_token(client, clinic):
    """`/api/auth/clinics/` is the only unscoped clinic read."""
    assert client.get("/api/hospitals/").status_code == 401
