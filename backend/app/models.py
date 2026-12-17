"""Clinical domain.

Every table holding patient data carries an explicit owner column, so a query
can be narrowed by the database rather than by trusting a caller to pass the
right id. ``app.scoping`` is the only place that narrowing happens.
"""

from __future__ import annotations

import enum
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric,
    String, Table, Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role(str, enum.Enum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    ADMIN = "admin"


class AppointmentStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    CONFIRMED = "confirmed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


#: The statuses that still hold the slot.
#:
#: A doctor confirming an appointment must not release it for someone else to
#: book, and must not make it vanish from the patient's "upcoming" list. Both
#: the partial unique index below and ``scoping.upcoming`` read this, so the
#: two cannot disagree -- they did once, over cancelled appointments, and a
#: patient saw two different counts for the same question.
ACTIVE_APPOINTMENT_STATUSES = (
    AppointmentStatus.SCHEDULED.value,
    AppointmentStatus.CONFIRMED.value,
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(150), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(254), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    first_name: Mapped[str] = mapped_column(String(150), default="")
    last_name: Mapped[str] = mapped_column(String(150), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    role: Mapped[Role] = mapped_column(String(16), default=Role.PATIENT, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    patient: Mapped[Patient | None] = relationship(back_populates="user", uselist=False)
    doctor: Mapped[Doctor | None] = relationship(back_populates="user", uselist=False)
    conversations: Mapped[list[Conversation]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def full_name(self) -> str:
        return " ".join(p for p in (self.first_name, self.last_name) if p) or self.username

    def __repr__(self) -> str:
        return f"<User {self.username} ({self.role})>"


class Hospital(Base):
    __tablename__ = "hospitals"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    city: Mapped[str] = mapped_column(String(100), index=True)
    address: Mapped[str] = mapped_column(String(300), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")

    doctors: Mapped[list[Doctor]] = relationship(back_populates="hospital")


class Doctor(Base):
    __tablename__ = "doctors"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    specialty: Mapped[str] = mapped_column(String(120), index=True)
    license_no: Mapped[str] = mapped_column(String(64), unique=True)
    consultation_fee: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))

    user: Mapped[User] = relationship(back_populates="doctor")
    hospital: Mapped[Hospital] = relationship(back_populates="doctors")
    appointments: Mapped[list[Appointment]] = relationship(back_populates="doctor")

    @property
    def display_name(self) -> str:
        return f"Dr. {self.user.full_name}"


class Patient(Base):
    __tablename__ = "patients"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    blood_group: Mapped[str] = mapped_column(String(3), default="")
    emergency_contact: Mapped[str] = mapped_column(String(32), default="")

    user: Mapped[User] = relationship(back_populates="patient")
    appointments: Mapped[list[Appointment]] = relationship(back_populates="patient")

    @property
    def display_name(self) -> str:
        return self.user.full_name


medicine_disease = Table(
    "medicine_disease",
    Base.metadata,
    Column("medicine_id", ForeignKey("medicines.id", ondelete="CASCADE"), primary_key=True),
    Column("disease_id", ForeignKey("diseases.id", ondelete="CASCADE"), primary_key=True),
)


class Disease(Base):
    __tablename__ = "diseases"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    icd10_code: Mapped[str] = mapped_column(String(16), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    typical_symptoms: Mapped[str] = mapped_column(Text, default="")

    medicines: Mapped[list[Medicine]] = relationship(
        secondary=medicine_disease, back_populates="treats"
    )


class Medicine(Base):
    __tablename__ = "medicines"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    generic_name: Mapped[str] = mapped_column(String(200), default="")
    form: Mapped[str] = mapped_column(String(60), default="")
    strength: Mapped[str] = mapped_column(String(60), default="")

    treats: Mapped[list[Disease]] = relationship(
        secondary=medicine_disease, back_populates="medicines"
    )

    @property
    def display_name(self) -> str:
        return f"{self.name} {self.strength}".strip()


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (
        # Two people cannot hold the same live slot with the same doctor.
        # A partial index is what settles the race: a cancelled appointment
        # must not block the slot being rebooked, while a confirmed one must.
        Index(
            "one_scheduled_appointment_per_doctor_slot",
            "doctor_id", "scheduled_for",
            unique=True,
            sqlite_where=Column("status").in_(ACTIVE_APPOINTMENT_STATUSES),
            postgresql_where=Column("status").in_(ACTIVE_APPOINTMENT_STATUSES),
        ),
        Index("ix_appointments_patient_when", "patient_id", "scheduled_for"),
        Index("ix_appointments_doctor_when", "doctor_id", "scheduled_for"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"))
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"))
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[AppointmentStatus] = mapped_column(
        String(16), default=AppointmentStatus.SCHEDULED, index=True
    )
    reason: Mapped[str] = mapped_column(String(300), default="")
    # What the doctor wrote during the consultation. Free text, deliberately:
    # a note is not a diagnosis, and forcing it into coded fields is how
    # clinical software ends up with everything typed into "other".
    visit_notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    patient: Mapped[Patient] = relationship(back_populates="appointments")
    doctor: Mapped[Doctor] = relationship(back_populates="appointments")
    diagnosis: Mapped[Diagnosis | None] = relationship(
        back_populates="appointment", uselist=False, cascade="all, delete-orphan"
    )


class Diagnosis(Base):
    __tablename__ = "diagnoses"

    id: Mapped[int] = mapped_column(primary_key=True)
    appointment_id: Mapped[int] = mapped_column(
        ForeignKey("appointments.id", ondelete="CASCADE"), unique=True
    )
    disease_id: Mapped[int] = mapped_column(ForeignKey("diseases.id"))
    notes: Mapped[str] = mapped_column(Text, default="")
    # Who recorded it. Nullable because the seeded history predates any
    # session: a row with no author is historical, not anonymous.
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    appointment: Mapped[Appointment] = relationship(back_populates="diagnosis")
    disease: Mapped[Disease] = relationship()
    created_by: Mapped[User | None] = relationship()
    prescriptions: Mapped[list[Prescription]] = relationship(
        back_populates="diagnosis", cascade="all, delete-orphan"
    )


class Prescription(Base):
    __tablename__ = "prescriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    diagnosis_id: Mapped[int] = mapped_column(ForeignKey("diagnoses.id", ondelete="CASCADE"))
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    dosage: Mapped[str] = mapped_column(String(120))
    duration_days: Mapped[int] = mapped_column(Integer)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    diagnosis: Mapped[Diagnosis] = relationship(back_populates="prescriptions")
    medicine: Mapped[Medicine] = relationship()
    created_by: Mapped[User | None] = relationship()


class AuthToken(Base):
    """Opaque bearer token.

    Stored as a hash, so a database read does not hand over working
    credentials -- the same reason a password is not stored in the clear.
    """

    __tablename__ = "auth_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship()


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    user: Mapped[User] = relationship(back_populates="conversations")
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan",
        order_by="Message.created_at",
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    refused: Mapped[bool] = mapped_column(Boolean, default=False)
    category: Mapped[str] = mapped_column(String(16), default="")
    grounding_suppressed: Mapped[bool] = mapped_column(Boolean, default=False)
    tool_calls: Mapped[list] = mapped_column(JSON, default=list)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
