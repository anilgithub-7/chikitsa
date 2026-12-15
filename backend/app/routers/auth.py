from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.deps import CurrentUser, DbSession, auth_limit
from app.models import Patient, Role, User
from app.schemas import LoginIn, Profile, RegisterIn, TokenOut, UserOut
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
