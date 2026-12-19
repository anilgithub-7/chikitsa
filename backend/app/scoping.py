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
from datetime import datetime, timedelta, timezone

from sqlalchemy import Select, false, func, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    ACTIVE_APPOINTMENT_STATUSES, Appointment, AppointmentStatus, Diagnosis,
    Doctor, Patient, Prescription, Role, User,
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
        selectinload(Appointment.diagnosis),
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


def visible_appointment_ids(scope: Scope) -> Select:
    """The ids of the appointments this scope may see, as a subquery.

    Aggregate queries -- "how many visits has this patient had with me?" --
    need the same narrowing as the row queries, and must not re-derive it. A
    second hand-written ``WHERE doctor_id = ...`` in a router is exactly the
    drift this module exists to prevent, so routers compose this instead.
    """
    return appointments(scope).with_only_columns(Appointment.id)


#: The statuses that mean the visit did not take place.
#:
#: Also the statuses that close an appointment to clinical writing, further
#: down, and that is not a coincidence worth splitting into two tuples: a
#: visit you cannot write a diagnosis for is exactly a visit that did not
#: happen.
_DID_NOT_HAPPEN = (AppointmentStatus.CANCELLED.value, AppointmentStatus.NO_SHOW.value)


def upcoming(stmt: Select) -> Select:
    """Narrow an appointment query to appointments that have not happened yet.

    One definition, used by the list endpoint, the dashboard summary and the
    agent's tool. It lived in two places once and they disagreed: the list
    endpoint tested only the date, so a *cancelled* future appointment counted
    as upcoming there and not on the dashboard. A patient reading both saw two
    different numbers for the same question.

    Cancelled and no-show appointments are not upcoming. They are in the past
    in the only sense a patient cares about: nobody is going to see them. A
    *confirmed* one very much is -- which is why this reads
    ``ACTIVE_APPOINTMENT_STATUSES`` rather than naming "scheduled" again.
    """
    return stmt.where(
        Appointment.scheduled_for >= datetime.now(timezone.utc),
        Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
    )


def already_happened(stmt: Select) -> Select:
    """The complement: anything not still ahead of the caller."""
    return stmt.where(
        (Appointment.scheduled_for < datetime.now(timezone.utc))
        | Appointment.status.notin_(ACTIVE_APPOINTMENT_STATUSES)
    )


def queue(scope: Scope, days: int = 1) -> Select:
    """A clinician's live appointments over the next *days*, soonest first.

    From the start of today, not from this instant: a 09:00 appointment is
    still on the queue at 09:05, and a doctor running late should not watch
    their own list empty itself.

    Ordered ascending, unlike the general list -- a queue is read from the
    front. This lives here rather than in the router for the same reason
    :func:`upcoming` does: ``test_upcoming_is_defined_in_exactly_one_place``
    greps the whole app for a second copy of this comparison, and it found one
    the first time this was written in the router.
    """
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return (
        appointments(scope)
        .where(
            Appointment.scheduled_for >= start,
            Appointment.scheduled_for < start + timedelta(days=days),
            Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
        )
        .order_by(Appointment.scheduled_for)
    )


def next_appointment_per_patient(scope: Scope) -> Select:
    """``(patient_id, soonest upcoming appointment)`` for every patient in reach.

    Built by composing :func:`upcoming` over an aggregate rather than
    restating the date comparison, so "upcoming" keeps meaning one thing.
    """
    return upcoming(
        select(Appointment.patient_id, func.min(Appointment.scheduled_for))
        .where(Appointment.id.in_(visible_appointment_ids(scope)))
        .group_by(Appointment.patient_id)
    )


def has_taken_place(stmt: Select) -> Select:
    """Narrow to visits that actually happened.

    **Not** the complement of :func:`upcoming`, and the gap between the two
    is a real bug this remembers. ``already_happened`` means *not still
    ahead of you*, which is the right question for a "past appointments"
    list: a cancelled visit next Tuesday belongs there, because nobody is
    going to it. It is the wrong question for "when did I last see this
    person", and the two were sharing an answer.

    The patient list showed **"Last seen: in 3 days"**. The row behind it was
    an appointment dated next week and marked completed -- a write-up run
    before the clock caught up -- and since ``completed`` is not an active
    status, the complement swept it in and ``max()`` picked it.

    A visit that has not happened yet cannot be when you last saw someone,
    whatever its status says; neither can one nobody attended. So this asks
    for both: the time has passed, and the visit was not cancelled or missed.
    """
    return stmt.where(
        Appointment.scheduled_for < datetime.now(timezone.utc),
        Appointment.status.notin_(_DID_NOT_HAPPEN),
    )


def day_has_arrived(when: datetime) -> bool:
    """Has the day of this appointment started?

    The rule behind "you cannot close a visit that has not happened". Not
    *"has the slot begun"*, which would be too strict: clinics run early,
    a patient with a 17:00 slot who turns up at 16:30 is seen at 16:30, and
    refusing the write-up until the clock catches up would teach doctors to
    work around the software. Not *"is it in the past"* either, which is the
    same rule stated worse.

    The day is the honest unit. Everything inside it is the working session
    a clinician is actually in; a visit on a later date is one that has not
    happened, however confident anyone is that it will.

    Naive datetimes are read as UTC, matching the rest of this module --
    SQLite hands them back without a timezone.
    """
    moment = when.replace(tzinfo=timezone.utc) if when.tzinfo is None else when
    tomorrow = (
        datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        + timedelta(days=1)
    )
    return moment < tomorrow


def last_seen_per_patient(scope: Scope) -> Select:
    """``(patient_id, the most recent visit that actually took place)``."""
    return has_taken_place(
        select(Appointment.patient_id, func.max(Appointment.scheduled_for))
        .where(Appointment.id.in_(visible_appointment_ids(scope)))
        .group_by(Appointment.patient_id)
    )


def visit_count_per_patient(scope: Scope) -> Select:
    """``(patient_id, number of visits)`` within this scope."""
    return (
        select(Appointment.patient_id, func.count(Appointment.id))
        .where(Appointment.id.in_(visible_appointment_ids(scope)))
        .group_by(Appointment.patient_id)
    )


# --------------------------------------------------------------------------
# The write side. Reading a chart and writing to one are different questions,
# and the second has a narrower answer.
# --------------------------------------------------------------------------

#: An appointment in one of these states is closed to clinical writing: the
#: visit did not happen, so it does not acquire a diagnosis afterwards.
_CLOSED = _DID_NOT_HAPPEN


def writable_appointments(scope: Scope) -> Select:
    """Appointments this scope may attach clinical data to.

    Narrower than :func:`appointments` in two ways, and both are deliberate.

    **An administrator may read any record and may write none.** Reading a
    chart is an administrative act; recording a diagnosis is a clinical one,
    and an account entitled to the first is not thereby qualified for the
    second. A patient may write nothing about their own care either. So for
    anyone but a doctor this returns a select that matches no rows -- an empty
    result, not an exception, because the callers already handle "no such
    appointment on your record" and that is the right answer here too: it
    does not confirm the row exists.

    Cancelled and no-show visits are closed.
    """
    stmt = select(Appointment).options(
        selectinload(Appointment.patient).selectinload(Patient.user),
        selectinload(Appointment.doctor).selectinload(Doctor.user),
        selectinload(Appointment.diagnosis),
    )
    if not scope.is_doctor:
        return stmt.where(false())
    return stmt.where(
        Appointment.doctor_id == scope.doctor_id,
        Appointment.status.notin_(_CLOSED),
    )


def writable_diagnoses(scope: Scope) -> Select:
    """Diagnoses this scope may add a prescription to.

    A prescription hangs off a diagnosis, and the diagnosis must belong to an
    appointment of this doctor's. Authorship of the diagnosis is not the test:
    a covering colleague is not the author, and refusing them would be wrong.
    """
    stmt = (
        select(Diagnosis)
        .join(Diagnosis.appointment)
        .options(
            selectinload(Diagnosis.disease),
            selectinload(Diagnosis.appointment).selectinload(Appointment.patient)
            .selectinload(Patient.user),
        )
    )
    if not scope.is_doctor:
        return stmt.where(false())
    return stmt.where(
        Appointment.doctor_id == scope.doctor_id,
        Appointment.status.notin_(_CLOSED),
    )
