from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from core.auth import get_current_user
from services.weakness_service import get_user_weak_areas, get_weak_topics_list
from services.roadmap_service import generate_roadmap
from services.report_service import generate_user_report
from db.models import User
from db.database import SessionLocal

router = APIRouter()


# 🔥 DB dependency
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# 👤 Profile Route
@router.get("/profile")
def profile(
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):
    user = db.query(User).filter(User.email == current_user).first()

    return {
        "message": "Welcome to your profile",
        "email": current_user,
        "name": user.name if user else None
    }


# 🧠 Roadmap Route
@router.get("/roadmap")
def get_user_roadmap(
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):

    user = db.query(User).filter(User.email == current_user).first()

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    weak_areas = get_user_weak_areas(db, user.id)

    if not weak_areas:
        return {
            "message": "No weak areas found. You're doing great!"
        }

    topics = get_weak_topics_list(weak_areas)

    roadmap = generate_roadmap(topics)

    return {
        "weak_topics": topics,
        "roadmap": roadmap
    }

@router.get("/report")
def get_user_report(
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)
):

    user = db.query(User).filter(User.email == current_user).first()

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    report = generate_user_report(db, user.id)

    if not report:
        return {
            "message": "No interview data found"
        }

    return report