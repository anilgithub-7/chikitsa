import hmac

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.config import get_settings
from app.deps import CurrentUser, DbSession, auth_limit
from app.models import Doctor, Hospital, Patient, Role, User
from app.schemas import (
    ClinicianRegisterIn, ClinicOut, LoginIn, Page, Profile, RegisterIn,
    TokenOut, UserOut,
)
from app.security import authenticate, hash_password, issue_token, revoke_tokens

router = APIRouter(prefix="/api/auth", tags=["auth"])

SAME_FOR_BOTH = "Incorrect username or password."


def user_out(db: DbSession | None, user: User) -> UserOut:
    profile = Profile()
    if user.doctor is not None:
        profile.doctor_id = user.doctor.id
        profile.specialty = user.doctor.specialty
        profile.hospital = user.doctor.hospital.name
        profile.city = user.doctor.hospital.city
    if user.patient is not None:
        profile.patient_id = user.patient.id
        profile.blood_group = user.patient.blood_group
        profile.date_of_birth = user.patient.date_of_birth
    role = user.role.value if hasattr(user.role, "value") else str(user.role)
    return UserOut(
        id=user.id, username=user.username, email=user.email,
        first_name=user.first_name, last_name=user.last_name, phone=user.phone,
        role=role, profile=profile,
    )


@router.post("/register/", response_model=TokenOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(auth_limit)])
def register(payload: RegisterIn, db: DbSession) -> TokenOut:
    existing = db.scalar(select(User).where(User.username == payload.username))
    if existing is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That username is taken.")

    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        first_name=payload.first_name,
        last_name=payload.last_name,
        phone=payload.phone,
        role=Role.PATIENT.value,     # never taken from the request
    )
    db.add(user)
    db.flush()
    db.add(Patient(
        user_id=user.id,
        date_of_birth=payload.date_of_birth,
        blood_group=payload.blood_group,
    ))
    db.commit()
    db.refresh(user)

    raw, expires = issue_token(db, user)
    return TokenOut(token=raw, expires_at=expires, user=user_out(db, user))


@router.get("/clinics/", response_model=Page)
def clinics(db: DbSession) -> Page:
    """Hospitals, for the clinician signup form. Unauthenticated by design.

    Name and city only -- a signup page needs enough to pick an employer and
    nothing more. This is the one clinic endpoint with no scope, which is why
    it returns a different, smaller shape than ``/api/hospitals/``.
    """
    rows = db.scalars(select(Hospital).order_by(Hospital.name)).all()
    return Page(
        count=len(rows),
        results=[ClinicOut.model_validate(h, from_attributes=True).model_dump()
                 for h in rows],
    )


@router.post("/register-clinician/", response_model=TokenOut,
             status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(auth_limit)])
def register_clinician(payload: ClinicianRegisterIn, db: DbSession) -> TokenOut:
    """Create a doctor account, if the caller holds the clinic's code.

    Why this is not simply ``register`` with a role field: the doctor role is
    read access to other people's medical records. A self-asserted role would
    make every patient's history available to anyone who can POST JSON, which
    is the same confused-deputy mistake the tool layer is built to avoid --
    only worse, because it needs no model to go wrong.

    So the role is still set here and never read from the request, and the
    gate is a shared secret the clinic hands out separately. An empty setting
    closes the route rather than opening it, because a deployment that has not
    configured a code has not decided to allow this.
    """
    code = get_settings().clinician_signup_code
    if not code:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Clinician signup is closed on this deployment. Ask the clinic to "
            "create your account.",
        )
    # compare_digest, not ==, so the comparison does not leak the prefix
    # through its timing.
    if not hmac.compare_digest(payload.access_code, code):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That access code is not valid.")

    if db.scalar(select(User).where(User.username == payload.username)) is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That username is taken.")
    if db.scalar(select(Doctor).where(Doctor.license_no == payload.license_no)) is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "That licence number is already registered.")
    hospital = db.get(Hospital, payload.hospital_id)
    if hospital is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No such clinic.")

    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        first_name=payload.first_name,
        last_name=payload.last_name,
        phone=payload.phone,
        role=Role.DOCTOR.value,    # never taken from the request
    )
    db.add(user)
    db.flush()
    db.add(Doctor(
        user_id=user.id,
        hospital_id=hospital.id,
        specialty=payload.specialty,
        license_no=payload.license_no,
        consultation_fee=payload.consultation_fee,
    ))
    db.commit()
    db.refresh(user)

    raw, expires = issue_token(db, user)
    return TokenOut(token=raw, expires_at=expires, user=user_out(db, user))


@router.post("/login/", response_model=TokenOut, dependencies=[Depends(auth_limit)])
def login(payload: LoginIn, db: DbSession) -> TokenOut:
    user = authenticate(db, payload.username, payload.password)
    if user is None:
        # One message for a missing username and a wrong password, so the
        # response does not confirm which usernames exist.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, SAME_FOR_BOTH)
    raw, expires = issue_token(db, user)
    return TokenOut(token=raw, expires_at=expires, user=user_out(db, user))


@router.post("/logout/", status_code=status.HTTP_204_NO_CONTENT)
def logout(db: DbSession, user: CurrentUser) -> None:
    revoke_tokens(db, user)


@router.get("/me/", response_model=UserOut)
def me(db: DbSession, user: CurrentUser) -> UserOut:
    return user_out(db, user)
