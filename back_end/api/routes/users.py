from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user
from app.db import get_db
from app.models.user import User

router = APIRouter(prefix="/api/users", tags=["users"])


class UserProfile(BaseModel):
    id: str
    email: str
    firstname: str
    lastname: str
    contactno: str | None = None
    dob: str | None = None
    place: str | None = None
    city: str | None = None
    state: str | None = None
    pincode: str | None = None
    gender: str | None = None

    model_config = {"from_attributes": True}


def user_to_profile(user: User) -> UserProfile:
    return UserProfile(
        id=str(user.id),
        email=user.email,
        firstname=user.firstname,
        lastname=user.lastname,
        contactno=user.contactno,
        dob=user.dob.isoformat() if user.dob else None,
        place=user.place,
        city=user.city,
        state=user.state,
        pincode=user.pincode,
        gender=user.gender,
    )


@router.get("/me", response_model=UserProfile)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    del db
    return user_to_profile(current_user)
