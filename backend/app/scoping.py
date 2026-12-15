"""Row-level scoping.

The agent calls tools. Tools query the database. The question this module
answers is: *whose rows may this request see?*

The answer is derived once, from the authenticated user, and the model never
participates in it. No tool signature takes a ``patient_id`` meaning "whose
records" -- it takes a :class:`Scope`, built by the route from the bearer
token. If the model hallucinates an id, invents a name, or is talked into
asking for someone else's chart, there is no parameter for that request to
travel through.

This is the difference between authorization and instruction. An instruction
in a system prompt is a request the model may decline to honour. A ``WHERE``
clause is not.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Appointment, Diagnosis, Doctor, Patient, Prescription, Role, User,
)


class ScopeError(PermissionError):
    """The request carries no usable identity for clinical data."""


@dataclass(frozen=True)
class Scope:
    """What one authenticated request may read.

    Frozen, so a tool cannot widen its own permissions mid-call.
    """

    user_id: int
    role: str
    patient_id: int | None = None
    doctor_id: int | None = None
    name: str = ""

    @classmethod
    def for_user(cls, db: Session, user: User | None) -> "Scope":
        if user is None or not user.is_active:
            raise ScopeError("this request cannot read clinical data")

        patient_id = db.scalar(select(Patient.id).where(Patient.user_id == user.id))
        doctor_id = db.scalar(select(Doctor.id).where(Doctor.user_id == user.id))

        role = user.role.value if hasattr(user.role, "value") else str(user.role)
        if role == Role.PATIENT.value and patient_id is None:
            raise ScopeError("patient account has no patient profile")
        if role == Role.DOCTOR.value and doctor_id is None:
            raise ScopeError("doctor account has no doctor profile")

        return cls(
            user_id=user.id, role=role, patient_id=patient_id,
            doctor_id=doctor_id, name=user.full_name,
        )

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN.value

    @property
    def is_doctor(self) -> bool:
        return self.role == Role.DOCTOR.value

    def describe(self) -> str:
        """A short, non-identifying label for logs and the system prompt."""
        if self.is_admin:
            return "an administrator, who may read any record"
        if self.is_doctor:
            return "a doctor, who may read only their own patients' records"
        return "a patient, who may read only their own records"


# --------------------------------------------------------------------------
# Selects, already narrowed. There is no unscoped variant on purpose: a caller
# cannot forget to apply one.
# --------------------------------------------------------------------------


def appointments(scope: Scope) -> Select:
    stmt = select(Appointment).options(
        selectinload(Appointment.patient).selectinload(Patient.user),
        selectinload(Appointment.doctor).selectinload(Doctor.user),
        selectinload(Appointment.doctor).selectinload(Doctor.hospital),
    )
    if scope.is_admin:
        return stmt
    if scope.is_doctor:
        return stmt.where(Appointment.doctor_id == scope.doctor_id)
    return stmt.where(Appointment.patient_id == scope.patient_id)


def diagnoses(scope: Scope) -> Select:
    stmt = (
        select(Diagnosis)
        .join(Diagnosis.appointment)
        .options(
            selectinload(Diagnosis.disease),
            selectinload(Diagnosis.appointment).selectinload(Appointment.doctor)
            .selectinload(Doctor.user),
        )
    )
    if scope.is_admin:
        return stmt
    if scope.is_doctor:
        return stmt.where(Appointment.doctor_id == scope.doctor_id)
    return stmt.where(Appointment.patient_id == scope.patient_id)


def prescriptions(scope: Scope) -> Select:
    stmt = (
        select(Prescription)
        .join(Prescription.diagnosis)
        .join(Diagnosis.appointment)
        .options(
            selectinload(Prescription.medicine),
            selectinload(Prescription.diagnosis).selectinload(Diagnosis.disease),
        )
    )
    if scope.is_admin:
        return stmt
    if scope.is_doctor:
        return stmt.where(Appointment.doctor_id == scope.doctor_id)
    return stmt.where(Appointment.patient_id == scope.patient_id)


def patients(scope: Scope) -> Select:
    """Patients the scope may see at all.

    A doctor reaches a patient only through an appointment with that doctor;
    there is no "browse all patients" path for a clinician.
    """
    stmt = select(Patient).options(selectinload(Patient.user))
    if scope.is_admin:
        return stmt
    if scope.is_doctor:
        return (
            stmt.join(Patient.appointments)
            .where(Appointment.doctor_id == scope.doctor_id)
            .distinct()
        )
    return stmt.where(Patient.id == scope.patient_id)


def upcoming(stmt: Select) -> Select:
    """Narrow an appointment query to appointments that have not happened yet.

    One definition, used by the list endpoint, the dashboard summary and the
    agent's tool. It lived in two places once and they disagreed: the list
    endpoint tested only the date, so a *cancelled* future appointment counted
    as upcoming there and not on the dashboard. A patient reading both saw two
    different numbers for the same question.

    Cancelled and no-show appointments are not upcoming. They are in the past
    in the only sense a patient cares about: nobody is going to see them.
    """
    return stmt.where(
        Appointment.scheduled_for >= datetime.now(timezone.utc),
        Appointment.status == "scheduled",
    )


def already_happened(stmt: Select) -> Select:
    """The complement: anything not still ahead of the caller."""
    return stmt.where(
        (Appointment.scheduled_for < datetime.now(timezone.utc))
        | (Appointment.status != "scheduled")
    )
