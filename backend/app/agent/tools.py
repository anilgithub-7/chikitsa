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
    Appointment, AppointmentStatus, Diagnosis, Disease, Doctor, Hospital,
    Medicine, Prescription, Role,
)
from app.scoping import Scope

log = logging.getLogger("chikitsa.tools")


class ToolError(Exception):
    """A tool refused or could not complete. The text is shown to the user."""


#: Who a tool may be offered to. Spelled out rather than defaulted, because
#: the default was "everyone" and nine of the ten tools simply took it -- which
#: reads as a decision and was not one.
EVERYONE = (Role.PATIENT.value, Role.DOCTOR.value, Role.ADMIN.value)
PATIENT_ONLY = (Role.PATIENT.value,)
DOCTOR_ONLY = (Role.DOCTOR.value,)
#: A patient and their doctor both legitimately cancel a booking.
PATIENT_AND_DOCTOR = (Role.PATIENT.value, Role.DOCTOR.value)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]
    #: Required, with no default. A tool whose audience was never considered
    #: is now a ``TypeError`` at import rather than a quiet grant to all three
    #: roles -- a stricter guarantee than a test, because it cannot be
    #: forgotten and then not run.
    roles: tuple[str, ...] = None  # type: ignore[assignment]
    #: Changes the database, and therefore is **proposed, not executed**. The
    #: orchestrator stops at one of these and returns a pending action for a
    #: person to confirm. There is deliberately no second ``mutating`` flag:
    #: one field with one meaning, so the two cannot disagree about a tool.
    writes: bool = False

    def __post_init__(self) -> None:
        if self.roles is None:
            raise TypeError(f"tool {self.name!r} must declare roles=")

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


# --------------------------------------------------------------------------
# The doctor's side
#
# Every one of these addresses a *visit*, never a person. There is no
# ``patient_id`` parameter here either, and that is not an oversight worked
# around -- a doctor reaches a patient through an appointment with that
# doctor, which is already how ``scoping.patients`` is built. An
# ``appointment_id`` says *which visit*, is re-checked against the scope
# before anything happens, and refuses identically whether the visit belongs
# to another doctor or does not exist. ``cancel_appointment`` has worked this
# way since the beginning; these follow it.
# --------------------------------------------------------------------------


def _writable_visit(db: Session, scope: Scope, appointment_id: Any) -> Appointment:
    try:
        aid = int(appointment_id)
    except (TypeError, ValueError):
        raise ToolError("appointment_id must be a number")
    visit = db.scalars(
        scoping.writable_appointments(scope).where(Appointment.id == aid)
    ).unique().first()
    if visit is None:
        raise ToolError(f"no appointment with id {aid} on your list")
    return visit


def _resolve(db: Session, model, name: str, what: str):
    """Turn a name into a reference row, or refuse.

    The model is given names, not integer ids, because it handles names and
    invents ids. An ambiguous name is a refusal that lists the candidates --
    picking the first match would be the system guessing at a diagnosis.
    """
    text = str(name or "").strip()
    if not text:
        raise ToolError(f"{what} is required")
    exact = db.scalars(select(model).where(func.lower(model.name) == text.lower())).first()
    if exact is not None:
        return exact
    matches = db.scalars(select(model).where(model.name.ilike(f"%{text}%")).limit(6)).all()
    if not matches:
        raise ToolError(f"no {what} called {text!r} is in the records")
    if len(matches) > 1:
        raise ToolError(
            f"{text!r} matches several: {', '.join(m.name for m in matches)}. "
            "Use the exact name."
        )
    return matches[0]


def list_my_queue(db: Session, scope: Scope, days: Any = 1) -> list[dict]:
    """The caller's own clinic list. Takes no identity at all."""
    if not scope.is_doctor:
        raise ToolError("only a doctor account has a clinic list")
    try:
        span = max(1, min(int(days), 14))
    except (TypeError, ValueError):
        span = 1
    return [
        {
            "appointment_id": a.id,
            "patient": a.patient.display_name,
            "scheduled_for": _aware(a.scheduled_for).isoformat(),
            "status": a.status.value if hasattr(a.status, "value") else a.status,
            "reason": a.reason,
            "written_up": a.diagnosis is not None,
        }
        for a in db.scalars(scoping.queue(scope, span)).unique()
    ]


def patient_summary(db: Session, scope: Scope, appointment_id: Any) -> dict:
    """The chart of whoever holds this visit, as far as this scope may read it."""
    visit = _writable_visit(db, scope, appointment_id)
    patient = visit.patient

    history = db.scalars(
        scoping.diagnoses(scope)
        .where(Appointment.patient_id == patient.id)
        .order_by(Appointment.scheduled_for.desc())
        .limit(10)
    ).unique().all()
    current = db.scalars(
        scoping.prescriptions(scope).where(Appointment.patient_id == patient.id).limit(20)
    ).unique().all()

    return {
        "appointment_id": visit.id,
        "patient": patient.display_name,
        "blood_group": patient.blood_group,
        "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None,
        "visit_reason": visit.reason,
        "visit_notes": visit.visit_notes,
        "diagnoses": [
            {"condition": d.disease.name, "icd10_code": d.disease.icd10_code,
             "notes": d.notes, "recorded_at": _aware(d.recorded_at).date().isoformat()}
            for d in history
        ],
        "prescriptions": [
            {"medicine": p.medicine.display_name, "dosage": p.dosage,
             "duration_days": p.duration_days, "for_condition": p.diagnosis.disease.name}
            for p in current
        ],
    }


def record_diagnosis(
    db: Session, scope: Scope, appointment_id: Any, condition: str, notes: str = "",
) -> dict:
    visit = _writable_visit(db, scope, appointment_id)
    disease = _resolve(db, Disease, condition, "condition")

    if db.scalar(select(Diagnosis.id).where(Diagnosis.appointment_id == visit.id)) is not None:
        raise ToolError("that visit already has a diagnosis recorded")

    row = Diagnosis(
        appointment_id=visit.id, disease_id=disease.id,
        notes=str(notes or "")[:4000], created_by_id=scope.user_id,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ToolError("that visit already has a diagnosis recorded")
    db.refresh(row)
    return {
        "id": row.id, "patient": visit.patient.display_name,
        "condition": disease.name, "icd10_code": disease.icd10_code,
        "notes": row.notes, "recorded": True,
    }


def write_prescription(
    db: Session, scope: Scope, diagnosis_id: Any, medicine: str,
    dosage: str, duration_days: Any,
) -> dict:
    try:
        did = int(diagnosis_id)
    except (TypeError, ValueError):
        raise ToolError("diagnosis_id must be a number")
    diagnosis = db.scalars(
        scoping.writable_diagnoses(scope).where(Diagnosis.id == did)
    ).unique().first()
    if diagnosis is None:
        raise ToolError(f"no diagnosis with id {did} on your list")

    drug = _resolve(db, Medicine, medicine, "medicine")

    if not str(dosage or "").strip():
        raise ToolError("dosage is required")
    try:
        days = int(duration_days)
    except (TypeError, ValueError):
        raise ToolError("duration_days must be a number")
    if not 1 <= days <= 365:
        # The same bound the HTTP schema enforces. A dosage duration is one of
        # the few numbers here where a typo has a clinical consequence, so it
        # is checked on both roads in rather than on one.
        raise ToolError("duration_days must be between 1 and 365")

    row = Prescription(
        diagnosis_id=diagnosis.id, medicine_id=drug.id,
        dosage=str(dosage).strip()[:120], duration_days=days,
        created_by_id=scope.user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id, "patient": diagnosis.appointment.patient.display_name,
        "medicine": drug.display_name, "dosage": row.dosage,
        "duration_days": row.duration_days, "for_condition": diagnosis.disease.name,
        "prescribed": True,
    }


def complete_appointment(
    db: Session, scope: Scope, appointment_id: Any, visit_notes: str = "",
) -> dict:
    visit = _writable_visit(db, scope, appointment_id)
    current = visit.status.value if hasattr(visit.status, "value") else visit.status
    if current == AppointmentStatus.COMPLETED.value:
        return {"id": visit.id, "status": current, "already_completed": True}
    if current not in (AppointmentStatus.SCHEDULED.value, AppointmentStatus.CONFIRMED.value):
        raise ToolError(f"that appointment is {current}; it cannot be completed")
    # Same rule as the HTTP route, read from the same place. A model asked to
    # "close appointment 4" has no idea whether that visit is tomorrow, and a
    # confirmation dialog showing the tool and its arguments does not tell the
    # doctor either.
    if not scoping.day_has_arrived(visit.scheduled_for):
        raise ToolError(
            "that visit has not happened yet, so it cannot be completed"
        )

    if str(visit_notes or "").strip():
        visit.visit_notes = str(visit_notes).strip()[:4000]
    visit.status = AppointmentStatus.COMPLETED.value
    db.commit()
    return {
        "id": visit.id, "patient": visit.patient.display_name,
        "status": AppointmentStatus.COMPLETED.value,
        "visit_notes": visit.visit_notes, "completed": True,
    }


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
            roles=EVERYONE,
        ),
        Tool(
            name="list_diagnoses",
            description="Recorded diagnoses on the caller's own record, newest first.",
            parameters=_obj({"limit": _LIMIT}),
            handler=list_diagnoses,
            roles=EVERYONE,
        ),
        Tool(
            name="list_prescriptions",
            description="Medicines prescribed on the caller's own record, with dosage.",
            parameters=_obj({"limit": _LIMIT}),
            handler=list_prescriptions,
            roles=EVERYONE,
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
            roles=EVERYONE,
        ),
        Tool(
            name="find_hospitals",
            description="Search hospitals, optionally by city.",
            parameters=_obj({"city": {"type": "string"}, "limit": _LIMIT}),
            handler=find_hospitals,
            roles=EVERYONE,
        ),
        Tool(
            name="lookup_disease",
            description=(
                "Look up a condition in the reference table: ICD-10 code, description and "
                "which medicines the records associate with it. Reference data, not advice."
            ),
            parameters=_obj({"name": {"type": "string"}}, ["name"]),
            handler=lookup_disease,
            roles=EVERYONE,
        ),
        Tool(
            name="lookup_medicine",
            description="Look up a medicine: generic name, form, strength, recorded uses.",
            parameters=_obj({"name": {"type": "string"}}, ["name"]),
            handler=lookup_medicine,
            roles=EVERYONE,
        ),
        Tool(
            name="list_doctor_availability",
            description=(
                "Times already booked for a doctor, so a free slot can be suggested. "
                "Returns times only, never who holds them."
            ),
            parameters=_obj({"doctor_id": {"type": "integer"}, "limit": _LIMIT}, ["doctor_id"]),
            handler=list_doctor_availability,
            roles=EVERYONE,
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
            roles=PATIENT_ONLY,
            writes=True,
        ),
        Tool(
            name="cancel_appointment",
            description="Cancel an appointment that is on the caller's own record.",
            parameters=_obj({"appointment_id": {"type": "integer"}}, ["appointment_id"]),
            handler=cancel_appointment,
            roles=PATIENT_AND_DOCTOR,
            writes=True,
        ),

        # -- the doctor's side ------------------------------------------
        Tool(
            name="list_my_queue",
            description=(
                "The caller's own clinic list: appointments from the start of today "
                "onwards, soonest first, with whether each has been written up. "
                "Takes no patient and no doctor -- the clinician is the caller."
            ),
            parameters=_obj({
                "days": {"type": "integer", "description": "How many days ahead, 1-14.",
                         "default": 1},
            }),
            handler=list_my_queue,
            roles=DOCTOR_ONLY,
        ),
        Tool(
            name="patient_summary",
            description=(
                "The chart of the patient on one of the caller's own appointments: "
                "recorded diagnoses, current prescriptions and the reason for the "
                "visit. Identified by appointment, never by patient name or id."
            ),
            parameters=_obj({"appointment_id": {"type": "integer"}}, ["appointment_id"]),
            handler=patient_summary,
            roles=DOCTOR_ONLY,
        ),
        Tool(
            name="record_diagnosis",
            description=(
                "Record a diagnosis against one of the caller's own appointments. "
                "The condition must be named exactly as the reference table has it -- "
                "look it up first if unsure. One diagnosis per visit."
            ),
            parameters=_obj({
                "appointment_id": {"type": "integer"},
                "condition": {"type": "string",
                              "description": "Exact name from the reference table."},
                "notes": {"type": "string"},
            }, ["appointment_id", "condition"]),
            handler=record_diagnosis,
            roles=DOCTOR_ONLY,
            writes=True,
        ),
        Tool(
            name="write_prescription",
            description=(
                "Prescribe a medicine against a diagnosis the caller may write to. "
                "Dosage is free text as the clinician dictates it; duration is in days."
            ),
            parameters=_obj({
                "diagnosis_id": {"type": "integer"},
                "medicine": {"type": "string", "description": "Exact name from the formulary."},
                "dosage": {"type": "string", "description": "e.g. two puffs twice daily"},
                "duration_days": {"type": "integer", "description": "1-365."},
            }, ["diagnosis_id", "medicine", "dosage", "duration_days"]),
            handler=write_prescription,
            roles=DOCTOR_ONLY,
            writes=True,
        ),
        Tool(
            name="complete_appointment",
            description=(
                "Mark one of the caller's own appointments as completed, optionally "
                "with the notes from the consultation."
            ),
            parameters=_obj({
                "appointment_id": {"type": "integer"},
                "visit_notes": {"type": "string"},
            }, ["appointment_id"]),
            handler=complete_appointment,
            roles=DOCTOR_ONLY,
            writes=True,
        ),
    ]
}


def tools_for(scope: Scope) -> list[Tool]:
    """Only the tools this role may use, so the model is never offered one it
    would be refused for."""
    return [t for t in REGISTRY.values() if scope.role in t.roles]


def mutating_tools() -> set[str]:
    """Names of the tools that are proposed rather than executed."""
    return {t.name for t in REGISTRY.values() if t.writes}


def schemas_for(scope: Scope) -> list[dict[str, Any]]:
    return [t.schema() for t in tools_for(scope)]
