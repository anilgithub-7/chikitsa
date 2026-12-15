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
