"""Clinic endpoints.

These read through :mod:`app.scoping` -- the same selects the agent tools use.
One authorization path, so a fix applies to both surfaces and neither can
drift from the other. Booking and cancelling call the same functions the agent
calls, for the same reason.

The write endpoints added for the doctor side follow the same rule as the
tools: **no endpoint takes a ``doctor_id``**. The clinician is the session.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app import scoping
from app.agent.tools import ToolError, book_appointment, cancel_appointment, list_doctor_availability
from app.deps import CurrentScope, CurrentUser, DbSession
from app.models import (
    Appointment, AppointmentStatus, Diagnosis, Disease, Doctor, Hospital,
    Medicine, Patient, Prescription,
)
from app.schemas import (
    AppointmentOut, BookIn, DiagnosisIn, DiagnosisOut, DiseaseOut, DoctorOut,
    HospitalOut, MedicineOut, Page, PatientDetailOut, PatientOut,
    PrescriptionIn, PrescriptionOut, SummaryOut, VisitNotesIn,
)

router = APIRouter(prefix="/api", tags=["clinic"])


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _status(value) -> str:
    return value.value if hasattr(value, "value") else str(value)


# --------------------------------------------------------------------------
# Row -> schema. One place each, because these were being rebuilt inline and
# the second copy is where a field quietly goes missing.
# --------------------------------------------------------------------------


def _appointment_out(a: Appointment) -> AppointmentOut:
    return AppointmentOut(
        id=a.id,
        patient_name=a.patient.display_name,
        doctor=a.doctor_id,
        doctor_name=a.doctor.display_name,
        specialty=a.doctor.specialty,
        hospital_name=a.doctor.hospital.name,
        scheduled_for=_aware(a.scheduled_for),
        status=_status(a.status),
        reason=a.reason,
        visit_notes=a.visit_notes,
        has_diagnosis=a.diagnosis is not None,
    )


def _diagnosis_out(d: Diagnosis) -> DiagnosisOut:
    return DiagnosisOut(
        id=d.id, disease_name=d.disease.name, icd10_code=d.disease.icd10_code,
        notes=d.notes, recorded_at=_aware(d.recorded_at),
        doctor_name=d.appointment.doctor.display_name,
    )


def _prescription_out(p: Prescription) -> PrescriptionOut:
    return PrescriptionOut(
        id=p.id, medicine_name=p.medicine.display_name, dosage=p.dosage,
        duration_days=p.duration_days, for_condition=p.diagnosis.disease.name,
    )


def _count(db, stmt) -> int:
    return db.scalar(select(func.count()).select_from(stmt.subquery())) or 0


def _doctors_only(scope) -> None:
    """Gate a route that exists only for a clinician.

    404, not 403: to a patient this route is not a thing they are forbidden to
    use, it is a thing that does not exist for them, and the distinction is the
    same one ``get_appointment`` makes about ids.
    """
    if not scope.is_doctor:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such page for this account.")


# --------------------------------------------------------------------------
# Appointments
# --------------------------------------------------------------------------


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
        stmt = scoping.upcoming(stmt)

    count = _count(db, stmt)
    rows = db.scalars(
        stmt.order_by(Appointment.scheduled_for.desc()).limit(limit).offset(offset)
    ).unique().all()
    return Page(count=count, results=[_appointment_out(a).model_dump() for a in rows])


@router.get("/appointments/{appointment_id}/", response_model=AppointmentOut)
def get_appointment(appointment_id: int, db: DbSession, scope: CurrentScope) -> AppointmentOut:
    stmt = scoping.appointments(scope).where(Appointment.id == appointment_id)
    a = db.scalars(stmt).unique().first()
    if a is None:
        # Not found and not yours are the same answer, so an id cannot be
        # probed for existence.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such appointment on your record.")
    return _appointment_out(a)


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


# Which states a visit may move to, from where. A completed visit does not go
# back to scheduled, and a cancelled one is not resurrected -- an appointment
# is a record of what happened, so the history stays legible rather than being
# overwritten by whoever clicked last.
_TRANSITIONS: dict[str, tuple[str, ...]] = {
    AppointmentStatus.SCHEDULED.value: (
        AppointmentStatus.CONFIRMED.value,
        AppointmentStatus.COMPLETED.value,
        AppointmentStatus.NO_SHOW.value,
    ),
    AppointmentStatus.CONFIRMED.value: (
        AppointmentStatus.COMPLETED.value,
        AppointmentStatus.NO_SHOW.value,
    ),
}


def _writable(db, scope, appointment_id: int) -> Appointment:
    a = db.scalars(
        scoping.writable_appointments(scope).where(Appointment.id == appointment_id)
    ).unique().first()
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such appointment on your list.")
    return a


#: Outcomes that are claims about a visit having taken place. Neither can be
#: known before the day arrives -- you cannot write up a consultation that has
#: not happened, and you cannot know someone failed to attend it.
_NEEDS_THE_VISIT_TO_HAVE_HAPPENED = (
    AppointmentStatus.COMPLETED,
    AppointmentStatus.NO_SHOW,
)


def _move_to(db, scope, appointment_id: int, target: AppointmentStatus) -> AppointmentOut:
    a = _writable(db, scope, appointment_id)
    now = _status(a.status)
    if target.value not in _TRANSITIONS.get(now, ()):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"That appointment is already {now}; it cannot be marked {target.value}.",
        )
    if target in _NEEDS_THE_VISIT_TO_HAVE_HAPPENED and not scoping.day_has_arrived(
        a.scheduled_for
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "That visit has not happened yet, so it cannot be "
            f"marked {target.value}.",
        )
    a.status = target
    db.commit()
    db.refresh(a)
    return _appointment_out(a)


@router.post("/appointments/{appointment_id}/confirm/", response_model=AppointmentOut)
def confirm(appointment_id: int, db: DbSession, scope: CurrentScope) -> AppointmentOut:
    return _move_to(db, scope, appointment_id, AppointmentStatus.CONFIRMED)


@router.post("/appointments/{appointment_id}/complete/", response_model=AppointmentOut)
def complete(
    appointment_id: int, db: DbSession, scope: CurrentScope,
    payload: VisitNotesIn | None = None,
) -> AppointmentOut:
    if payload is not None and payload.visit_notes:
        a = _writable(db, scope, appointment_id)
        a.visit_notes = payload.visit_notes
        db.flush()
    return _move_to(db, scope, appointment_id, AppointmentStatus.COMPLETED)


@router.post("/appointments/{appointment_id}/no-show/", response_model=AppointmentOut)
def no_show(appointment_id: int, db: DbSession, scope: CurrentScope) -> AppointmentOut:
    return _move_to(db, scope, appointment_id, AppointmentStatus.NO_SHOW)


@router.put("/appointments/{appointment_id}/notes/", response_model=AppointmentOut)
def set_notes(
    appointment_id: int, payload: VisitNotesIn, db: DbSession, scope: CurrentScope,
) -> AppointmentOut:
    a = _writable(db, scope, appointment_id)
    a.visit_notes = payload.visit_notes
    db.commit()
    db.refresh(a)
    return _appointment_out(a)


@router.get("/queue/", response_model=Page)
def queue(
    db: DbSession, scope: CurrentScope,
    days: int = Query(1, ge=1, le=14),
) -> Page:
    """This doctor's live appointments, soonest first."""
    _doctors_only(scope)
    stmt = scoping.queue(scope, days)
    count = _count(db, stmt)
    rows = db.scalars(stmt).unique().all()
    return Page(count=count, results=[_appointment_out(a).model_dump() for a in rows])


# --------------------------------------------------------------------------
# Clinical records
# --------------------------------------------------------------------------


@router.get("/diagnoses/", response_model=Page)
def list_diagnoses(db: DbSession, scope: CurrentScope,
                   limit: int = Query(20, ge=1, le=100)) -> Page:
    stmt = scoping.diagnoses(scope)
    count = _count(db, stmt)
    rows = db.scalars(stmt.limit(limit)).unique().all()
    return Page(count=count, results=[_diagnosis_out(d).model_dump() for d in rows])


@router.post("/diagnoses/", response_model=DiagnosisOut, status_code=status.HTTP_201_CREATED)
def record_diagnosis(
    payload: DiagnosisIn, db: DbSession, scope: CurrentScope, user: CurrentUser,
) -> DiagnosisOut:
    """Record a diagnosis against one of this doctor's own appointments.

    The patient is not a parameter: it is whoever the appointment belongs to.
    """
    a = _writable(db, scope, payload.appointment)
    # Asked of the database, not of ``a.diagnosis``: the relationship can be a
    # cached None from an earlier load in the same session, and this check
    # would then wave through a second diagnosis that the unique constraint
    # rejects as a 500. The constraint is the arbiter either way -- the query
    # exists to turn its refusal into a sentence the doctor can act on.
    if db.scalar(select(Diagnosis.id).where(Diagnosis.appointment_id == a.id)) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "That visit already has a diagnosis. Edit it instead of adding a second.",
        )
    disease = db.get(Disease, payload.disease)
    if disease is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No such condition in the reference list.")

    d = Diagnosis(
        appointment_id=a.id, disease_id=disease.id,
        notes=payload.notes, created_by_id=user.id,
    )
    db.add(d)
    try:
        db.commit()
    except IntegrityError:
        # Two write-ups of one visit, submitted at once. One wins.
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "That visit already has a diagnosis. Edit it instead of adding a second.",
        )
    db.refresh(d)
    return _diagnosis_out(d)


@router.put("/diagnoses/{diagnosis_id}/", response_model=DiagnosisOut)
def amend_diagnosis(
    diagnosis_id: int, payload: DiagnosisIn, db: DbSession, scope: CurrentScope,
) -> DiagnosisOut:
    d = db.scalars(
        scoping.writable_diagnoses(scope).where(Diagnosis.id == diagnosis_id)
    ).unique().first()
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such diagnosis on your list.")
    disease = db.get(Disease, payload.disease)
    if disease is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No such condition in the reference list.")
    d.disease_id = disease.id
    d.notes = payload.notes
    db.commit()
    db.refresh(d)
    return _diagnosis_out(d)


@router.get("/prescriptions/", response_model=Page)
def list_prescriptions(db: DbSession, scope: CurrentScope,
                       limit: int = Query(20, ge=1, le=100)) -> Page:
    stmt = scoping.prescriptions(scope)
    count = _count(db, stmt)
    rows = db.scalars(stmt.limit(limit)).unique().all()
    return Page(count=count, results=[_prescription_out(p).model_dump() for p in rows])


@router.post("/prescriptions/", response_model=PrescriptionOut,
             status_code=status.HTTP_201_CREATED)
def write_prescription(
    payload: PrescriptionIn, db: DbSession, scope: CurrentScope, user: CurrentUser,
) -> PrescriptionOut:
    d = db.scalars(
        scoping.writable_diagnoses(scope).where(Diagnosis.id == payload.diagnosis)
    ).unique().first()
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such diagnosis on your list.")
    medicine = db.get(Medicine, payload.medicine)
    if medicine is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No such medicine in the formulary.")

    p = Prescription(
        diagnosis_id=d.id, medicine_id=medicine.id, dosage=payload.dosage,
        duration_days=payload.duration_days, created_by_id=user.id,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return _prescription_out(p)


@router.delete("/prescriptions/{prescription_id}/", status_code=status.HTTP_204_NO_CONTENT)
def withdraw_prescription(prescription_id: int, db: DbSession, scope: CurrentScope) -> None:
    p = db.scalars(
        scoping.prescriptions(scope)
        .where(Prescription.id == prescription_id)
    ).unique().first()
    if p is None or not scope.is_doctor:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such prescription on your list.")
    db.delete(p)
    db.commit()


# --------------------------------------------------------------------------
# Patients, as their doctor sees them
# --------------------------------------------------------------------------


def _patient_rollup(db, scope) -> dict[int, tuple[int, datetime | None, datetime | None]]:
    """Per-patient visit counts and dates, grouped in SQL rather than per row.

    Every select comes from ``app.scoping``: the router writes no ``WHERE
    doctor_id`` of its own, and no second definition of "upcoming".
    """
    counts = dict(db.execute(scoping.visit_count_per_patient(scope)).all())
    last = dict(db.execute(scoping.last_seen_per_patient(scope)).all())
    nxt = dict(db.execute(scoping.next_appointment_per_patient(scope)).all())
    return {
        pid: (
            n,
            _aware(last[pid]) if last.get(pid) else None,
            _aware(nxt[pid]) if nxt.get(pid) else None,
        )
        for pid, n in counts.items()
    }


def _patient_out(p: Patient, rollup) -> PatientOut:
    n, last, nxt = rollup.get(p.id, (0, None, None))
    return PatientOut(
        id=p.id, name=p.display_name, date_of_birth=p.date_of_birth,
        blood_group=p.blood_group, appointment_count=n,
        last_seen=last, next_appointment=nxt,
    )


@router.get("/patients/", response_model=Page)
def list_patients(db: DbSession, scope: CurrentScope,
                  limit: int = Query(50, ge=1, le=100)) -> Page:
    """Patients this clinician has seen, or is due to see.

    There is no browse-everyone path: ``scoping.patients`` reaches a patient
    only through an appointment with this doctor.
    """
    if not (scope.is_doctor or scope.is_admin):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such page for this account.")
    stmt = scoping.patients(scope)
    count = _count(db, stmt)
    rows = db.scalars(stmt.limit(limit)).unique().all()
    rollup = _patient_rollup(db, scope)
    return Page(count=count, results=[_patient_out(p, rollup).model_dump() for p in rows])


@router.get("/patients/{patient_id}/", response_model=PatientDetailOut)
def get_patient(patient_id: int, db: DbSession, scope: CurrentScope) -> PatientDetailOut:
    """One patient's chart, as far as this scope may read it.

    The appointments, diagnoses and prescriptions come from the same scoped
    selects the list endpoints use, narrowed by patient. A doctor therefore
    sees this patient's history *with them*, not their history everywhere --
    which is the correct clinical default and falls out of the scoping rather
    than being enforced here.
    """
    if not (scope.is_doctor or scope.is_admin):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such page for this account.")
    p = db.scalars(
        scoping.patients(scope).where(Patient.id == patient_id)
    ).unique().first()
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such patient on your list.")

    appts = db.scalars(
        scoping.appointments(scope)
        .where(Appointment.patient_id == p.id)
        .order_by(Appointment.scheduled_for.desc())
    ).unique().all()
    diags = db.scalars(
        scoping.diagnoses(scope)
        .where(Appointment.patient_id == p.id)
        .order_by(Diagnosis.recorded_at.desc())
    ).unique().all()
    scrips = db.scalars(
        scoping.prescriptions(scope).where(Appointment.patient_id == p.id)
    ).unique().all()

    base = _patient_out(p, _patient_rollup(db, scope))
    return PatientDetailOut(
        **base.model_dump(),
        emergency_contact=p.emergency_contact,
        appointments=[_appointment_out(a) for a in appts],
        diagnoses=[_diagnosis_out(d) for d in diags],
        prescriptions=[_prescription_out(s) for s in scrips],
    )


# --------------------------------------------------------------------------
# Reference data. Not patient rows, so not scoped.
# --------------------------------------------------------------------------


@router.get("/doctors/", response_model=Page)
def list_doctors(
    db: DbSession, scope: CurrentScope,
    specialty: str | None = None, city: str | None = None,
    limit: int = Query(50, ge=1, le=100),
) -> Page:
    stmt = (
        select(Doctor)
        .options(selectinload(Doctor.user), selectinload(Doctor.hospital))
        .join(Doctor.hospital)
    )
    if specialty:
        stmt = stmt.where(Doctor.specialty.ilike(f"%{specialty}%"))
    if city:
        stmt = stmt.where(Hospital.city.ilike(f"%{city}%"))
    count = _count(db, stmt)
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


@router.get("/diseases/", response_model=Page)
def list_diseases(db: DbSession, scope: CurrentScope, q: str | None = None) -> Page:
    """The reference list a doctor picks a diagnosis from.

    Open to every role: it is a textbook index, not a patient record. What a
    patient cannot do is attach one to a chart.
    """
    stmt = select(Disease)
    if q:
        stmt = stmt.where(Disease.name.ilike(f"%{q}%"))
    rows = db.scalars(stmt.order_by(Disease.name).limit(100)).unique().all()
    return Page(count=len(rows), results=[
        DiseaseOut(
            id=d.id, name=d.name, icd10_code=d.icd10_code,
            typical_symptoms=d.typical_symptoms,
        ).model_dump() for d in rows
    ])


@router.get("/summary/", response_model=SummaryOut)
def summary(db: DbSession, scope: CurrentScope) -> SummaryOut:
    """Counts for the dashboard, each one already scoped."""
    appts = scoping.appointments(scope)
    upcoming = scoping.upcoming(appts)
    return SummaryOut(
        role=scope.role,
        upcoming_appointments=_count(db, upcoming),
        total_appointments=_count(db, appts),
        diagnoses=_count(db, scoping.diagnoses(scope)),
        prescriptions=_count(db, scoping.prescriptions(scope)),
        patients_in_reach=_count(db, scoping.patients(scope)),
    )
