"""Populate a demo clinic.

Idempotent: safe to run twice. Accounts take a password from ``--password`` or
``CHIKITSA_DEMO_PASSWORD``; this script refuses to invent one, because a
default would end up committed and then deployed.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Base, SessionLocal, engine
from app.models import (
    Appointment, AppointmentStatus, Diagnosis, Disease, Doctor, Hospital, Medicine,
    Patient, Prescription, Role, User,
)
from app.security import hash_password

HOSPITALS = [
    ("Bir Hospital", "Kathmandu", "Mahaboudha, Kathmandu 44600", "+977-1-4221119"),
    ("Patan Hospital", "Lalitpur", "Lagankhel, Lalitpur 44700", "+977-1-5522295"),
    ("Manipal Teaching Hospital", "Pokhara", "Phulbari, Pokhara 33700", "+977-61-526416"),
]

DOCTORS = [
    ("sunita.rai", "Sunita", "Rai", "Cardiology", "NMC-11204", 1500, 0),
    ("prakash.thapa", "Prakash", "Thapa", "General Medicine", "NMC-10877", 800, 0),
    ("anita.gurung", "Anita", "Gurung", "Endocrinology", "NMC-12391", 1800, 1),
    ("bikash.shrestha", "Bikash", "Shrestha", "Pulmonology", "NMC-11950", 1600, 1),
    ("rajesh.adhikari", "Rajesh", "Adhikari", "Dermatology", "NMC-13002", 1200, 2),
]

DISEASES = [
    ("Type 2 diabetes mellitus", "E11",
     "A long-term condition in which the body does not use insulin well, so blood "
     "glucose runs high.", "increased thirst, frequent urination, fatigue, blurred vision"),
    ("Essential hypertension", "I10",
     "Persistently raised blood pressure with no single identifiable cause.",
     "often none, headache, shortness of breath, nosebleeds"),
    ("Asthma", "J45",
     "Inflammation and narrowing of the airways, usually reversible.",
     "wheezing, breathlessness, chest tightness, cough at night"),
    ("Iron deficiency anaemia", "D50",
     "Too few healthy red blood cells because the body lacks iron.",
     "tiredness, pale skin, shortness of breath, brittle nails"),
    ("Acute gastroenteritis", "K52.9",
     "Inflammation of the stomach and intestines, commonly from infection.",
     "diarrhoea, vomiting, abdominal cramps, low-grade fever"),
    ("Atopic dermatitis", "L20",
     "A chronic itchy inflammatory skin condition.",
     "dry skin, itching, red patches, flare-ups"),
    ("Community-acquired pneumonia", "J18.9",
     "Infection of the lung acquired outside hospital.",
     "fever, productive cough, chest pain on breathing, breathlessness"),
    ("Hypothyroidism", "E03.9",
     "An underactive thyroid gland producing too little thyroid hormone.",
     "fatigue, weight gain, cold intolerance, dry skin"),
]

MEDICINES = [
    ("Metformin", "metformin hydrochloride", "tablet", "500 mg", ["Type 2 diabetes mellitus"]),
    ("Amlodipine", "amlodipine besylate", "tablet", "5 mg", ["Essential hypertension"]),
    ("Losartan", "losartan potassium", "tablet", "50 mg", ["Essential hypertension"]),
    ("Salbutamol", "salbutamol sulfate", "inhaler", "100 mcg/dose", ["Asthma"]),
    ("Budesonide", "budesonide", "inhaler", "200 mcg/dose", ["Asthma"]),
    ("Ferrous sulfate", "ferrous sulfate", "tablet", "200 mg", ["Iron deficiency anaemia"]),
    ("Oral rehydration salts", "ORS", "sachet", "20.5 g", ["Acute gastroenteritis"]),
    ("Amoxicillin", "amoxicillin trihydrate", "capsule", "500 mg",
     ["Community-acquired pneumonia"]),
    ("Levothyroxine", "levothyroxine sodium", "tablet", "50 mcg", ["Hypothyroidism"]),
    ("Hydrocortisone", "hydrocortisone", "cream", "1%", ["Atopic dermatitis"]),
]

PATIENTS = [
    ("anil.thapa", "Anil", "Thapa", date(1998, 4, 12), "O+"),
    ("maya.karki", "Maya", "Karki", date(1985, 11, 3), "A+"),
    ("deepak.lama", "Deepak", "Lama", date(1972, 7, 21), "B+"),
    ("sarita.magar", "Sarita", "Magar", date(1990, 1, 30), "AB+"),
]

# patient, doctor, days from now, status, reason, disease, medicine, dosage, days
RECORDS = [
    (0, 2, -40, "completed", "Persistent thirst and fatigue", "Type 2 diabetes mellitus",
     "Metformin", "500 mg twice daily with food", 90),
    (0, 1, 6, "scheduled", "Three-month review", None, None, None, None),
    (1, 0, -18, "completed", "Blood pressure check", "Essential hypertension",
     "Amlodipine", "5 mg once daily in the morning", 60),
    (1, 0, 13, "scheduled", "Follow-up on blood pressure", None, None, None, None),
    (2, 3, -60, "completed", "Night-time cough and wheeze", "Asthma",
     "Salbutamol", "Two puffs as needed, up to four times daily", 30),
    (2, 3, -9, "completed", "Inhaler technique review", "Asthma",
     "Budesonide", "Two puffs twice daily", 90),
    (2, 1, 3, "scheduled", "Chest review", None, None, None, None),
    (3, 1, -27, "completed", "Tiredness and breathlessness", "Iron deficiency anaemia",
     "Ferrous sulfate", "200 mg once daily after food", 90),
    (3, 4, 20, "scheduled", "Eczema flare on both hands", None, None, None, None),
    (3, 1, -75, "cancelled", "Routine check", None, None, None, None),
]


def upsert_user(db: Session, username, first, last, role, password) -> User:
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(username=username)
        db.add(user)
    user.first_name, user.last_name = first, last
    user.role = role
    user.email = f"{username}@example.invalid"
    user.password_hash = hash_password(password)
    db.flush()
    return user


def seed(db: Session, password: str) -> dict[str, int]:
    hospitals = []
    for name, city, address, phone in HOSPITALS:
        h = db.scalar(select(Hospital).where(Hospital.name == name))
        if h is None:
            h = Hospital(name=name)
            db.add(h)
        h.city, h.address, h.phone = city, address, phone
        hospitals.append(h)
    db.flush()

    diseases = {}
    for name, icd, desc, sym in DISEASES:
        d = db.scalar(select(Disease).where(Disease.name == name))
        if d is None:
            d = Disease(name=name)
            db.add(d)
        d.icd10_code, d.description, d.typical_symptoms = icd, desc, sym
        diseases[name] = d
    db.flush()

    medicines = {}
    for name, generic, form, strength, treats in MEDICINES:
        m = db.scalar(select(Medicine).where(Medicine.name == name))
        if m is None:
            m = Medicine(name=name)
            db.add(m)
        m.generic_name, m.form, m.strength = generic, form, strength
        m.treats = [diseases[t] for t in treats if t in diseases]
        medicines[name] = m
    db.flush()

    doctors = []
    for username, first, last, specialty, licence, fee, hosp_ix in DOCTORS:
        user = upsert_user(db, username, first, last, Role.DOCTOR.value, password)
        doc = db.scalar(select(Doctor).where(Doctor.user_id == user.id))
        if doc is None:
            doc = Doctor(user_id=user.id, license_no=licence)
            db.add(doc)
        doc.hospital_id = hospitals[hosp_ix].id
        doc.specialty, doc.consultation_fee = specialty, fee
        doctors.append(doc)
    db.flush()

    patients = []
    for username, first, last, dob, blood in PATIENTS:
        user = upsert_user(db, username, first, last, Role.PATIENT.value, password)
        pat = db.scalar(select(Patient).where(Patient.user_id == user.id))
        if pat is None:
            pat = Patient(user_id=user.id)
            db.add(pat)
        pat.date_of_birth, pat.blood_group = dob, blood
        patients.append(pat)

    admin = upsert_user(db, "clinic.admin", "Clinic", "Admin", Role.ADMIN.value, password)
    db.flush()

    now = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    made = 0
    for p_ix, d_ix, days, status, reason, disease, medicine, dosage, duration in RECORDS:
        when = now + timedelta(days=days, hours=(p_ix + d_ix) % 6 + 9)
        # Match on the record's natural key, not on ``scheduled_for``. The
        # timestamp is computed from "now", so on a second run it lands at a
        # different time and an equality test on it never matches -- which is
        # how a seed documented as idempotent quietly doubled every
        # appointment each time it ran.
        existing = db.scalar(
            select(Appointment).where(
                Appointment.patient_id == patients[p_ix].id,
                Appointment.doctor_id == doctors[d_ix].id,
                Appointment.reason == (reason or ""),
            )
        )
        if existing is not None:
            continue
        appt = Appointment(
            patient_id=patients[p_ix].id, doctor_id=doctors[d_ix].id,
            scheduled_for=when, status=status, reason=reason or "",
        )
        db.add(appt)
        db.flush()
        made += 1
        if disease:
            dx = Diagnosis(
                appointment_id=appt.id, disease_id=diseases[disease].id,
                notes=f"Recorded at the visit on {when:%d %b %Y}.",
            )
            db.add(dx)
            db.flush()
            if medicine:
                db.add(Prescription(
                    diagnosis_id=dx.id, medicine_id=medicines[medicine].id,
                    dosage=dosage, duration_days=duration,
                ))

    db.commit()
    return {
        "hospitals": len(hospitals), "doctors": len(doctors), "patients": len(patients),
        "diseases": len(diseases), "medicines": len(medicines), "appointments": made,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed a demo clinic.")
    parser.add_argument("--password", help="Password for every demo account.")
    parser.add_argument("--create-tables", action="store_true",
                        help="Create tables directly instead of running migrations.")
    args = parser.parse_args()

    password = args.password or os.getenv("CHIKITSA_DEMO_PASSWORD")
    if not password:
        print(
            "Set a password: --password '...' or CHIKITSA_DEMO_PASSWORD.\n"
            "This script will not pick one, because a default would end up "
            "committed and then deployed.",
            file=sys.stderr,
        )
        return 2
    if len(password) < 10:
        print("Use at least 10 characters.", file=sys.stderr)
        return 2

    if args.create_tables:
        Base.metadata.create_all(engine)

    with SessionLocal() as db:
        counts = seed(db, password)

    print("seeded: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    print("sign in as a patient: anil.thapa | a doctor: prakash.thapa | admin: clinic.admin")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
