"""Request and response shapes.

Registration deliberately has no ``role`` field. A client cannot grant itself
clinical reach by sending one, because there is nothing to send it to --
self-registration creates patients, and a clinician account is made by an
administrator.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth -----------------------------------------------------------------


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=150, pattern=r"^[\w.@+-]+$")
    password: str = Field(min_length=10, max_length=128)
    email: str = ""
    first_name: str = ""
    last_name: str = ""
    phone: str = ""
    date_of_birth: date | None = None
    blood_group: Literal["", "A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"] = ""

    @field_validator("password")
    @classmethod
    def not_obviously_weak(cls, v: str) -> str:
        common = {
            "password", "password1", "12345678901", "qwertyuiop", "letmein123",
            "welcome123", "admin12345", "iloveyou12", "1234567890",
        }
        if v.lower() in common:
            raise ValueError("That password is too common. Pick something else.")
        if v.isdigit():
            raise ValueError("A password of only digits is too easy to guess.")
        return v


class ClinicianRegisterIn(BaseModel):
    """A clinician signing themselves up.

    ``access_code`` is the whole security story. Everything else here is
    profile data; the code is what decides whether a stranger may hold a role
    that reads other people's records. ``role`` is still absent, exactly as it
    is on ``RegisterIn`` -- it is set by the handler, never by the request.
    """

    username: str = Field(min_length=3, max_length=150, pattern=r"^[\w.@+-]+$")
    password: str = Field(min_length=10, max_length=128)
    access_code: str = Field(min_length=1, max_length=256)
    first_name: str = Field(min_length=1, max_length=150)
    last_name: str = Field(min_length=1, max_length=150)
    email: str = ""
    phone: str = ""
    hospital_id: int
    specialty: str = Field(min_length=2, max_length=120)
    license_no: str = Field(min_length=3, max_length=64)
    consultation_fee: Decimal = Field(default=Decimal("0"), ge=0, le=100000)


class ClinicOut(BaseModel):
    """A hospital, as an unauthenticated signup form may see it.

    Name and city only. A signup page has no business learning anything else
    about the clinic group.
    """

    id: int
    name: str
    city: str


class LoginIn(BaseModel):
    username: str
    password: str


class Profile(BaseModel):
    patient_id: int | None = None
    doctor_id: int | None = None
    blood_group: str | None = None
    date_of_birth: date | None = None
    specialty: str | None = None
    hospital: str | None = None
    city: str | None = None


class UserOut(ORMModel):
    id: int
    username: str
    email: str
    first_name: str
    last_name: str
    phone: str
    role: str
    profile: Profile = Profile()


class TokenOut(BaseModel):
    token: str
    expires_at: datetime
    user: UserOut


# --- clinic ---------------------------------------------------------------


class AppointmentOut(BaseModel):
    id: int
    patient_name: str
    doctor: int
    doctor_name: str
    specialty: str
    hospital_name: str
    scheduled_for: datetime
    status: str
    reason: str
    visit_notes: str = ""
    # Whether this visit has been written up yet. The doctor's queue needs it;
    # a patient sees it as nothing more than "notes available".
    has_diagnosis: bool = False


class BookIn(BaseModel):
    doctor: int
    scheduled_for: str
    reason: str = ""


class DiagnosisOut(BaseModel):
    id: int
    disease_name: str
    icd10_code: str
    notes: str
    recorded_at: datetime
    doctor_name: str


class PrescriptionOut(BaseModel):
    id: int
    medicine_name: str
    dosage: str
    duration_days: int
    for_condition: str


# --- clinical writes ------------------------------------------------------
#
# Note what these do *not* carry: no ``doctor_id`` and no ``patient_id``. The
# author of a clinical record is the authenticated session, and the patient is
# whoever the referenced appointment belongs to. Neither is a parameter, so
# neither can be supplied by a client -- or by a model.


class DiagnosisIn(BaseModel):
    appointment: int
    disease: int
    notes: str = Field("", max_length=4000)


class PrescriptionIn(BaseModel):
    diagnosis: int
    medicine: int
    dosage: str = Field(min_length=1, max_length=120)
    # An upper bound because an unbounded integer here is a data-entry hazard
    # with a clinical consequence, not merely a wide column.
    duration_days: int = Field(ge=1, le=365)


class VisitNotesIn(BaseModel):
    visit_notes: str = Field("", max_length=4000)


class DiseaseOut(BaseModel):
    id: int
    name: str
    icd10_code: str
    typical_symptoms: str


class PatientOut(BaseModel):
    """A patient as their doctor sees them in a list."""

    id: int
    name: str
    date_of_birth: date | None
    blood_group: str
    appointment_count: int
    last_seen: datetime | None
    next_appointment: datetime | None


class PatientDetailOut(PatientOut):
    emergency_contact: str
    appointments: list[AppointmentOut]
    diagnoses: list[DiagnosisOut]
    prescriptions: list[PrescriptionOut]


class DoctorOut(BaseModel):
    id: int
    name: str
    specialty: str
    hospital_name: str
    city: str
    consultation_fee: Decimal


class HospitalOut(ORMModel):
    id: int
    name: str
    city: str
    address: str
    phone: str


class MedicineOut(BaseModel):
    id: int
    name: str
    generic_name: str
    form: str
    strength: str
    treats_names: list[str]


class SummaryOut(BaseModel):
    role: str
    upcoming_appointments: int
    total_appointments: int
    diagnoses: int
    prescriptions: int
    patients_in_reach: int


class Page(BaseModel):
    """Deliberately the same envelope on every list endpoint.

    A patient record list is unbounded in principle, so nothing here returns a
    bare array that a client has to hope is short.
    """

    count: int
    results: list[Any]


# --- agent ----------------------------------------------------------------


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None

    @field_validator("question")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Ask something.")
        return v


class ToolCallOut(BaseModel):
    name: str
    arguments: dict[str, Any]
    ok: bool
    ms: int
    error: str | None = None


class PendingActionOut(BaseModel):
    """A write the agent wants to make and has not made.

    ``summary`` is the sentence the person reads before agreeing. It is
    composed in ``app.agent.confirmation`` from a fixed template, not by the
    model: the description of a clinical change should not itself be
    generated text.
    """

    tool: str
    arguments: dict[str, Any]
    summary: str
    token: str


class AskOut(BaseModel):
    conversation_id: int
    answer: str
    refused: bool
    category: str
    tool_calls: list[ToolCallOut]
    rounds: int
    ms: int
    checks: list[str]
    grounding_suppressed: bool
    pending_action: PendingActionOut | None = None


class ConfirmIn(BaseModel):
    token: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None


class ConfirmOut(BaseModel):
    conversation_id: int
    answer: str
    tool: str
    result: Any = None
    ok: bool


class MessageOut(ORMModel):
    id: int
    role: str
    content: str
    refused: bool
    category: str
    grounding_suppressed: bool
    tool_calls: list
    latency_ms: int
    created_at: datetime


class ConversationOut(ORMModel):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut] = []


class ToolInfo(BaseModel):
    name: str
    description: str
    writes: bool


class ToolListOut(BaseModel):
    role: str
    scope: str
    tools: list[ToolInfo]
    tools_total: int


class HealthOut(BaseModel):
    database: str
    provider: str
    chat_model: str
    guard_model: str
