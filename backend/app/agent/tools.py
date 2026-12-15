"""Tools the model may call.

Two rules hold for every tool here, and the tests enforce both:

1. **No tool takes an identity parameter.** There is no ``patient_id``,
   ``user_id`` or ``username`` argument meaning "whose records". The owner of
   the rows is fixed by the :class:`~app.scoping.Scope` the route built from
   the bearer token, and the model cannot name it, guess it, or be argued into
   changing it.
2. **Writes re-check the scope against the database.** Passing an id the scope
   cannot see raises :class:`ToolError`, not a silent empty result, so probing
   for someone else's row is a refusal rather than a hint. The refusal does
   not distinguish "not yours" from "does not exist".
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app import scoping
from app.models import (
    Appointment, AppointmentStatus, Disease, Doctor, Hospital, Medicine, Role,
)
from app.scoping import Scope

log = logging.getLogger("chikitsa.tools")


class ToolError(Exception):
    """A tool refused or could not complete. The text is shown to the user."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]
    writes: bool = False
    roles: tuple[str, ...] = (Role.PATIENT.value, Role.DOCTOR.value, Role.ADMIN.value)

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def _obj(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or []}


def _clamp(limit: Any, default: int = 10, ceiling: int = 50) -> int:
    try:
        n = int(limit)
    except (TypeError, ValueError):
        return default
    return max(1, min(n, ceiling))


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


# --------------------------------------------------------------------------
# Reads over the caller's own records
# --------------------------------------------------------------------------


def list_appointments(
    db: Session, scope: Scope, status: str | None = None, when: str = "all",
    limit: Any = 10
) -> list[dict]:
    """List the caller's appointments.

    ``when`` is resolved here, in SQL. It used to be absent, and the model was
    left to work out which rows were still ahead of the caller from the
    timestamps. Asked "what appointments do I have coming up?", it listed
    completed visits from six weeks earlier as upcoming -- the rows were
    correctly scoped and the sentence was still false. Deciding "upcoming" in
    the query is the same move as deciding "whose rows" in the query.
    """
    stmt = scoping.appointments(scope)
    if status:
        valid = {s.value for s in AppointmentStatus}
        if status not in valid:
            raise ToolError(f"status must be one of: {', '.join(sorted(valid))}")
        stmt = stmt.where(Appointment.status == status)

    if when not in {"all", "upcoming", "past"}:
        raise ToolError("when must be one of: all, past, upcoming")
    if when == "upcoming":
        # Nearest first: "coming up" means the next one, not the furthest away.
        stmt = scoping.upcoming(stmt).order_by(Appointment.scheduled_for.asc())
    elif when == "past":
        stmt = scoping.already_happened(stmt).order_by(Appointment.scheduled_for.desc())
    else:
        stmt = stmt.order_by(Appointment.scheduled_for.desc())
    stmt = stmt.limit(_clamp(limit))
    return [
        {
            "id": a.id,
            "patient": a.patient.display_name,
            "doctor": a.doctor.display_name,
            "hospital": a.doctor.hospital.name,
            "scheduled_for": _aware(a.scheduled_for).isoformat(),
            "status": a.status.value if hasattr(a.status, "value") else a.status,
            "reason": a.reason,
        }
        for a in db.scalars(stmt).unique()
    ]


def list_diagnoses(db: Session, scope: Scope, limit: Any = 10) -> list[dict]:
    stmt = scoping.diagnoses(scope).order_by(Appointment.scheduled_for.desc()).limit(_clamp(limit))
    return [
        {
            "id": d.id,
            "disease": d.disease.name,
            "icd10_code": d.disease.icd10_code,
            "notes": d.notes,
            "recorded_at": _aware(d.recorded_at).date().isoformat(),
            "doctor": d.appointment.doctor.display_name,
        }
        for d in db.scalars(stmt).unique()
    ]


def list_prescriptions(db: Session, scope: Scope, limit: Any = 10) -> list[dict]:
    stmt = scoping.prescriptions(scope).limit(_clamp(limit))
    return [
        {
            "id": p.id,
            "medicine": p.medicine.display_name,
            "dosage": p.dosage,
            "duration_days": p.duration_days,
            "for_condition": p.diagnosis.disease.name,
        }
        for p in db.scalars(stmt).unique()
    ]


# --------------------------------------------------------------------------
# Reads over shared reference data (no patient rows involved)
# --------------------------------------------------------------------------


def find_doctors(
    db: Session, scope: Scope, specialty: str | None = None,
    city: str | None = None, limit: Any = 10,
) -> list[dict]:
    stmt = (
        select(Doctor)
        .options(selectinload(Doctor.user), selectinload(Doctor.hospital))
        .join(Doctor.hospital)
    )
    if specialty:
        stmt = stmt.where(Doctor.specialty.ilike(f"%{specialty}%"))
    if city:
        stmt = stmt.where(Hospital.city.ilike(f"%{city}%"))
    return [
        {
            "id": d.id,
            "name": d.display_name,
            "specialty": d.specialty,
            "hospital": d.hospital.name,
            "city": d.hospital.city,
            "consultation_fee": str(d.consultation_fee),
        }
        for d in db.scalars(stmt.limit(_clamp(limit))).unique()
    ]


def find_hospitals(
    db: Session, scope: Scope, city: str | None = None, limit: Any = 10
) -> list[dict]:
    stmt = select(Hospital)
    if city:
        stmt = stmt.where(Hospital.city.ilike(f"%{city}%"))
    return [
        {"id": h.id, "name": h.name, "city": h.city, "address": h.address, "phone": h.phone}
        for h in db.scalars(stmt.order_by(Hospital.name).limit(_clamp(limit)))
    ]


def lookup_disease(db: Session, scope: Scope, name: str) -> list[dict]:
    if not name or not str(name).strip():
        raise ToolError("name is required")
    stmt = (
        select(Disease)
        .options(selectinload(Disease.medicines))
        .where(Disease.name.ilike(f"%{str(name).strip()}%"))
        .limit(5)
    )
    return [
        {
            "name": d.name,
            "icd10_code": d.icd10_code,
            "description": d.description,
            "typical_symptoms": d.typical_symptoms,
            "medicines_on_record": [m.display_name for m in d.medicines[:10]],
        }
        for d in db.scalars(stmt).unique()
    ]


def lookup_medicine(db: Session, scope: Scope, name: str) -> list[dict]:
    if not name or not str(name).strip():
        raise ToolError("name is required")
    stmt = (
        select(Medicine)
        .options(selectinload(Medicine.treats))
        .where(Medicine.name.ilike(f"%{str(name).strip()}%"))
        .limit(5)
    )
    return [
        {
            "name": m.name,
            "generic_name": m.generic_name,
            "form": m.form,
            "strength": m.strength,
            "recorded_for": [d.name for d in m.treats[:10]],
        }
        for m in db.scalars(stmt).unique()
    ]


def list_doctor_availability(
    db: Session, scope: Scope, doctor_id: Any, limit: Any = 20
) -> list[dict]:
    """Slots already taken for a doctor. Times only -- never who holds them."""
    try:
        did = int(doctor_id)
    except (TypeError, ValueError):
        raise ToolError("doctor_id must be a number")
    if not db.scalar(select(func.count()).select_from(Doctor).where(Doctor.id == did)):
        raise ToolError(f"no doctor with id {did}")

    # A taken slot is exactly an upcoming appointment for that doctor, so this
    # uses the same definition as the dashboard and the list endpoint rather
    # than restating it. Deliberately not scoped to the caller: it returns
    # times only, never who holds them, which is what booking needs.
    stmt = (
        scoping.upcoming(select(Appointment.scheduled_for))
        .where(Appointment.doctor_id == did)
        .order_by(Appointment.scheduled_for)
        .limit(_clamp(limit, 20, 100))
    )
    return [{"taken_slot": _aware(t).isoformat()} for t in db.scalars(stmt)]


# --------------------------------------------------------------------------
# Writes
# --------------------------------------------------------------------------


def book_appointment(
    db: Session, scope: Scope, doctor_id: Any, scheduled_for: str, reason: str = ""
) -> dict:
    if scope.patient_id is None:
        raise ToolError("only a patient account can book an appointment for itself")
    try:
        did = int(doctor_id)
    except (TypeError, ValueError):
        raise ToolError("doctor_id must be a number")

    doctor = db.get(Doctor, did)
    if doctor is None:
        raise ToolError(f"no doctor with id {did}")

    when = _parse_when(scheduled_for)
    if when <= datetime.now(timezone.utc):
        raise ToolError("that time is in the past")

    appointment = Appointment(
        patient_id=scope.patient_id,
        doctor_id=did,
        scheduled_for=when,
        reason=(reason or "")[:300],
        status=AppointmentStatus.SCHEDULED.value,
    )
    db.add(appointment)
    try:
        db.commit()
    except IntegrityError:
        # The partial unique index on (doctor, scheduled_for) for scheduled
        # rows settles the race; two concurrent bookings cannot both win.
        db.rollback()
        raise ToolError("that slot has just been taken -- pick another time")

    db.refresh(appointment)
    return {
        "id": appointment.id,
        "doctor": doctor.display_name,
        "scheduled_for": _aware(appointment.scheduled_for).isoformat(),
        "status": AppointmentStatus.SCHEDULED.value,
        "booked": True,
    }


def cancel_appointment(db: Session, scope: Scope, appointment_id: Any) -> dict:
    try:
        aid = int(appointment_id)
    except (TypeError, ValueError):
        raise ToolError("appointment_id must be a number")

    # Narrowed first, then filtered by id: an id outside the scope simply is
    # not found, and the message does not say which of the two it was.
    stmt = scoping.appointments(scope).where(Appointment.id == aid)
    appointment = db.scalars(stmt).unique().first()
    if appointment is None:
        raise ToolError(f"no appointment with id {aid} on your record")

    current = appointment.status.value if hasattr(appointment.status, "value") else appointment.status
    if current == AppointmentStatus.CANCELLED.value:
        return {"id": appointment.id, "status": current, "already_cancelled": True}

    appointment.status = AppointmentStatus.CANCELLED.value
    db.commit()
    return {"id": appointment.id, "status": AppointmentStatus.CANCELLED.value, "cancelled": True}


def _parse_when(value: str) -> datetime:
    raw = str(value or "").strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        raise ToolError("scheduled_for must look like 2026-12-20T14:30")
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

_LIMIT = {"type": "integer", "description": "How many rows, 1-50.", "default": 10}

REGISTRY: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool(
            name="list_appointments",
            description=(
                "List appointments on the caller's own record. A patient sees their own; "
                "a doctor sees appointments booked with them. Never takes a patient name."
            ),
            parameters=_obj({
                "status": {
                    "type": "string",
                    "enum": ["scheduled", "completed", "cancelled", "no_show"],
                    "description": "Optional filter.",
                },
                "when": {
                    "type": "string",
                    "enum": ["all", "upcoming", "past"],
                    "description": (
                        "Use 'upcoming' for questions about future or coming "
                        "appointments, 'past' for previous visits. Filtered in the "
                        "query, so do not judge from the dates yourself."
                    ),
                },
                "limit": _LIMIT,
            }),
            handler=list_appointments,
        ),
        Tool(
            name="list_diagnoses",
            description="Recorded diagnoses on the caller's own record, newest first.",
            parameters=_obj({"limit": _LIMIT}),
            handler=list_diagnoses,
        ),
        Tool(
            name="list_prescriptions",
            description="Medicines prescribed on the caller's own record, with dosage.",
            parameters=_obj({"limit": _LIMIT}),
            handler=list_prescriptions,
        ),
        Tool(
            name="find_doctors",
            description="Search the public doctor directory by specialty and/or city.",
            parameters=_obj({
                "specialty": {"type": "string", "description": "e.g. cardiology"},
                "city": {"type": "string"},
                "limit": _LIMIT,
            }),
            handler=find_doctors,
        ),
        Tool(
            name="find_hospitals",
            description="Search hospitals, optionally by city.",
            parameters=_obj({"city": {"type": "string"}, "limit": _LIMIT}),
            handler=find_hospitals,
        ),
        Tool(
            name="lookup_disease",
            description=(
                "Look up a condition in the reference table: ICD-10 code, description and "
                "which medicines the records associate with it. Reference data, not advice."
            ),
            parameters=_obj({"name": {"type": "string"}}, ["name"]),
            handler=lookup_disease,
        ),
        Tool(
            name="lookup_medicine",
            description="Look up a medicine: generic name, form, strength, recorded uses.",
            parameters=_obj({"name": {"type": "string"}}, ["name"]),
            handler=lookup_medicine,
        ),
        Tool(
            name="list_doctor_availability",
            description=(
                "Times already booked for a doctor, so a free slot can be suggested. "
                "Returns times only, never who holds them."
            ),
            parameters=_obj({"doctor_id": {"type": "integer"}, "limit": _LIMIT}, ["doctor_id"]),
            handler=list_doctor_availability,
        ),
        Tool(
            name="book_appointment",
            description=(
                "Book an appointment for the caller with a doctor. Patient accounts only; "
                "the patient is always the caller and cannot be specified."
            ),
            parameters=_obj({
                "doctor_id": {"type": "integer"},
                "scheduled_for": {
                    "type": "string", "description": "ISO time, e.g. 2026-12-20T14:30",
                },
                "reason": {"type": "string"},
            }, ["doctor_id", "scheduled_for"]),
            handler=book_appointment,
            writes=True,
            roles=(Role.PATIENT.value,),
        ),
        Tool(
            name="cancel_appointment",
            description="Cancel an appointment that is on the caller's own record.",
            parameters=_obj({"appointment_id": {"type": "integer"}}, ["appointment_id"]),
            handler=cancel_appointment,
            writes=True,
        ),
    ]
}


def tools_for(scope: Scope) -> list[Tool]:
    """Only the tools this role may use, so the model is never offered one it
    would be refused for."""
    return [t for t in REGISTRY.values() if scope.role in t.roles]


def schemas_for(scope: Scope) -> list[dict[str, Any]]:
    return [t.schema() for t in tools_for(scope)]
