"""Clinic endpoints.

These read through :mod:`app.scoping` -- the same selects the agent tools use.
One authorization path, so a fix applies to both surfaces and neither can
drift from the other. Booking and cancelling call the same functions the agent
calls, for the same reason.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app import scoping
from app.agent.tools import ToolError, book_appointment, cancel_appointment, list_doctor_availability
from app.deps import CurrentScope, DbSession
from app.models import Appointment, Doctor, Hospital, Medicine
from app.schemas import (
    AppointmentOut, BookIn, DiagnosisOut, DoctorOut, HospitalOut, MedicineOut, Page,
    PrescriptionOut, SummaryOut,
)

router = APIRouter(prefix="/api", tags=["clinic"])


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _status(value) -> str:
    return value.value if hasattr(value, "value") else str(value)


@router.get("/appointments/", response_model=Page)
def list_appointments(
    db: DbSession, scope: CurrentScope,
    upcoming: bool = False,
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
) -> Page:
    stmt = scoping.appointments(scope)
    if status_filter:
        stmt = stmt.where(Appointment.status == status_filter)
    if upcoming:
        stmt = stmt.where(Appointment.scheduled_for >= datetime.now(timezone.utc))

    count = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(Appointment.scheduled_for.desc()).limit(limit).offset(offset)
    ).unique().all()

    return Page(count=count, results=[
        AppointmentOut(
            id=a.id,
            patient_name=a.patient.display_name,
            doctor=a.doctor_id,
            doctor_name=a.doctor.display_name,
            specialty=a.doctor.specialty,
            hospital_name=a.doctor.hospital.name,
            scheduled_for=_aware(a.scheduled_for),
            status=_status(a.status),
            reason=a.reason,
        ).model_dump() for a in rows
    ])


@router.get("/appointments/{appointment_id}/", response_model=AppointmentOut)
def get_appointment(appointment_id: int, db: DbSession, scope: CurrentScope) -> AppointmentOut:
    stmt = scoping.appointments(scope).where(Appointment.id == appointment_id)
    a = db.scalars(stmt).unique().first()
    if a is None:
        # Not found and not yours are the same answer, so an id cannot be
        # probed for existence.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such appointment on your record.")
    return AppointmentOut(
        id=a.id, patient_name=a.patient.display_name, doctor=a.doctor_id,
        doctor_name=a.doctor.display_name, specialty=a.doctor.specialty,
        hospital_name=a.doctor.hospital.name, scheduled_for=_aware(a.scheduled_for),
        status=_status(a.status), reason=a.reason,
    )


@router.post("/appointments/", status_code=status.HTTP_201_CREATED)
def book(payload: BookIn, db: DbSession, scope: CurrentScope) -> dict:
    try:
        return book_appointment(
            db, scope, doctor_id=payload.doctor,
            scheduled_for=payload.scheduled_for, reason=payload.reason,
        )
    except ToolError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))


@router.post("/appointments/{appointment_id}/cancel/")
def cancel(appointment_id: int, db: DbSession, scope: CurrentScope) -> dict:
    try:
        return cancel_appointment(db, scope, appointment_id)
    except ToolError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))


@router.get("/diagnoses/", response_model=Page)
def list_diagnoses(db: DbSession, scope: CurrentScope,
                   limit: int = Query(20, ge=1, le=100)) -> Page:
    stmt = scoping.diagnoses(scope)
    count = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.limit(limit)).unique().all()
    return Page(count=count, results=[
        DiagnosisOut(
            id=d.id, disease_name=d.disease.name, icd10_code=d.disease.icd10_code,
            notes=d.notes, recorded_at=_aware(d.recorded_at),
            doctor_name=d.appointment.doctor.display_name,
        ).model_dump() for d in rows
    ])


@router.get("/prescriptions/", response_model=Page)
def list_prescriptions(db: DbSession, scope: CurrentScope,
                       limit: int = Query(20, ge=1, le=100)) -> Page:
    stmt = scoping.prescriptions(scope)
    count = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.limit(limit)).unique().all()
    return Page(count=count, results=[
        PrescriptionOut(
            id=p.id, medicine_name=p.medicine.display_name, dosage=p.dosage,
            duration_days=p.duration_days, for_condition=p.diagnosis.disease.name,
        ).model_dump() for p in rows
    ])


@router.get("/doctors/", response_model=Page)
def list_doctors(
    db: DbSession, scope: CurrentScope,
    specialty: str | None = None, city: str | None = None,
    limit: int = Query(50, ge=1, le=100),
) -> Page:
    """Public directory data -- not patient rows, so not scoped."""
    stmt = (
        select(Doctor)
        .options(selectinload(Doctor.user), selectinload(Doctor.hospital))
        .join(Doctor.hospital)
    )
    if specialty:
        stmt = stmt.where(Doctor.specialty.ilike(f"%{specialty}%"))
    if city:
        stmt = stmt.where(Hospital.city.ilike(f"%{city}%"))
    count = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Doctor.specialty).limit(limit)).unique().all()
    return Page(count=count, results=[
        DoctorOut(
            id=d.id, name=d.display_name, specialty=d.specialty,
            hospital_name=d.hospital.name, city=d.hospital.city,
            consultation_fee=d.consultation_fee,
        ).model_dump() for d in rows
    ])


@router.get("/doctors/{doctor_id}/availability/")
def availability(doctor_id: int, db: DbSession, scope: CurrentScope) -> dict:
    try:
        return {"taken": list_doctor_availability(db, scope, doctor_id)}
    except ToolError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))


@router.get("/hospitals/", response_model=Page)
def list_hospitals(db: DbSession, scope: CurrentScope, city: str | None = None) -> Page:
    stmt = select(Hospital)
    if city:
        stmt = stmt.where(Hospital.city.ilike(f"%{city}%"))
    rows = db.scalars(stmt.order_by(Hospital.name)).all()
    return Page(count=len(rows), results=[HospitalOut.model_validate(h).model_dump() for h in rows])


@router.get("/medicines/", response_model=Page)
def list_medicines(db: DbSession, scope: CurrentScope, q: str | None = None) -> Page:
    stmt = select(Medicine).options(selectinload(Medicine.treats))
    if q:
        stmt = stmt.where(Medicine.name.ilike(f"%{q}%"))
    rows = db.scalars(stmt.order_by(Medicine.name).limit(50)).unique().all()
    return Page(count=len(rows), results=[
        MedicineOut(
            id=m.id, name=m.name, generic_name=m.generic_name, form=m.form,
            strength=m.strength, treats_names=[d.name for d in m.treats],
        ).model_dump() for m in rows
    ])


@router.get("/summary/", response_model=SummaryOut)
def summary(db: DbSession, scope: CurrentScope) -> SummaryOut:
    """Counts for the dashboard, each one already scoped."""
    appts = scoping.appointments(scope)

    def total(stmt) -> int:
        return db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    upcoming = appts.where(
        Appointment.scheduled_for >= datetime.now(timezone.utc),
        Appointment.status == "scheduled",
    )
    return SummaryOut(
        role=scope.role,
        upcoming_appointments=total(upcoming),
        total_appointments=total(appts),
        diagnoses=total(scoping.diagnoses(scope)),
        prescriptions=total(scoping.prescriptions(scope)),
        patients_in_reach=total(scoping.patients(scope)),
    )
