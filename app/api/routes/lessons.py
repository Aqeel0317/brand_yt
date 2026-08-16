import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import Channel, LessonProgress, User
from app.schemas.roadmap import LessonProgressOut, LessonProgressUpdateRequest

router = APIRouter(prefix="/api/channels/{channel_id}/lessons", tags=["lessons"])


def _get_owned_channel(channel_id: int, user: User, db: Session) -> Channel:
    channel = db.query(Channel).filter(Channel.id == channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    return channel


@router.get("", response_model=list[LessonProgressOut])
def list_progress(channel_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _get_owned_channel(channel_id, user, db)
    return db.query(LessonProgress).filter(LessonProgress.channel_id == channel_id).all()


@router.post("", response_model=LessonProgressOut)
def upsert_progress(
    channel_id: int,
    body: LessonProgressUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _get_owned_channel(channel_id, user, db)
    row = (
        db.query(LessonProgress)
        .filter(LessonProgress.channel_id == channel_id, LessonProgress.lesson_id == body.lesson_id)
        .first()
    )
    if not row:
        row = LessonProgress(channel_id=channel_id, lesson_id=body.lesson_id)
        db.add(row)

    row.completed = body.completed
    row.completed_at = dt.datetime.now(dt.timezone.utc) if body.completed else None
    db.commit()
    db.refresh(row)
    return row
