import datetime as dt
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import Channel, LessonProgress, LessonVideoCache, User
from app.schemas.roadmap import (
    LessonProgressOut,
    LessonProgressUpdateRequest,
    LessonVideoRecommendationsOut,
)
from app.services.lesson_video_search import LessonVideoSearchError, fetch_lesson_videos

router = APIRouter(prefix="/api/channels/{channel_id}/lessons", tags=["lessons"])
logger = logging.getLogger("lessons")

LessonTag = str

_TAG_KEYWORDS: dict[LessonTag, tuple[re.Pattern[str], ...]] = {
    "on_camera": (
        re.compile(r"confidence", re.I),
        re.compile(r"hook", re.I),
        re.compile(r"speaking", re.I),
        re.compile(r"delivery", re.I),
        re.compile(r"on[- ]camera", re.I),
        re.compile(r"presence", re.I),
    ),
    "lighting": (
        re.compile(r"light", re.I),
        re.compile(r"camera", re.I),
        re.compile(r"visual", re.I),
        re.compile(r"framing", re.I),
        re.compile(r"cinematography", re.I),
        re.compile(r"b-roll", re.I),
    ),
    "audio": (
        re.compile(r"audio", re.I),
        re.compile(r"sound", re.I),
        re.compile(r"mic", re.I),
        re.compile(r"microphone", re.I),
        re.compile(r"noise", re.I),
        re.compile(r"echo", re.I),
    ),
    "systems": (
        re.compile(r"upload", re.I),
        re.compile(r"cadence", re.I),
        re.compile(r"schedule", re.I),
        re.compile(r"consisten", re.I),
        re.compile(r"batch", re.I),
        re.compile(r"calendar", re.I),
        re.compile(r"workflow", re.I),
        re.compile(r"process", re.I),
    ),
}

_POSSIBLE_INSIGHT_KEYS = (
    "mistakes_to_avoid",
    "opportunities",
    "weaknesses",
    "weaknesses_observed",
)
_LOW_AVG_VIEWS_THRESHOLD = 1_000
_DEFAULT_TAGS: tuple[LessonTag, ...] = ("on_camera", "lighting")


def _get_owned_channel(channel_id: int, user: User, db: Session) -> Channel:
    channel = db.query(Channel).filter(Channel.id == channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    return channel


def _collect_insight_text(analysis: dict | None) -> list[str]:
    if not analysis:
        return []
    collected: list[str] = []
    for key in _POSSIBLE_INSIGHT_KEYS:
        value = analysis.get(key)
        if isinstance(value, list):
            collected.extend([entry for entry in value if isinstance(entry, str)])
        elif isinstance(value, str):
            collected.append(value)
    return collected


def _derive_need_tags(channel: Channel) -> list[LessonTag]:
    tags: set[LessonTag] = set()
    for text in _collect_insight_text(channel.analysis or {}):
        lower = text.lower()
        for tag, patterns in _TAG_KEYWORDS.items():
            if any(pattern.search(lower) for pattern in patterns):
                tags.add(tag)

    analytics = channel.analytics or {}
    avg_views = analytics.get("avg_views")
    if isinstance(avg_views, (int, float)) and 0 < avg_views < _LOW_AVG_VIEWS_THRESHOLD:
        tags.update({"systems", "on_camera"})

    cadence = analytics.get("upload_cadence")
    if isinstance(cadence, str) and re.search(r"irregular|inconsistent|sporadic", cadence, re.I):
        tags.add("systems")

    if analytics.get("view_trend") == "declining":
        tags.add("on_camera")

    if not tags:
        tags.update(_DEFAULT_TAGS)

    return list(tags)


def _serialize_video_cache(cache: LessonVideoCache) -> LessonVideoRecommendationsOut:
    return LessonVideoRecommendationsOut(
        fetched_for_date=cache.fetched_for_date,
        need_tags=cache.need_tags or [],
        videos_by_tag=cache.videos_by_tag or {},
        refreshed_at=cache.updated_at,
    )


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


@router.get("/videos", response_model=LessonVideoRecommendationsOut)
async def get_lesson_videos(
    channel_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    channel = _get_owned_channel(channel_id, user, db)
    need_tags = sorted(_derive_need_tags(channel))
    today = dt.datetime.now(dt.timezone.utc).date()

    cache = (
        db.query(LessonVideoCache)
        .filter(
            LessonVideoCache.channel_id == channel.id,
            LessonVideoCache.fetched_for_date == today,
        )
        .first()
    )

    if cache and sorted(cache.need_tags or []) == need_tags:
        return _serialize_video_cache(cache)

    try:
        videos_by_tag = await fetch_lesson_videos(need_tags, channel)
    except LessonVideoSearchError as exc:
        logger.warning("Falling back to cached lesson videos: %s", exc)
        if cache:
            return _serialize_video_cache(cache)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not fetch lesson videos right now. Try again later.",
        ) from exc

    if cache:
        cache.need_tags = need_tags
        cache.videos_by_tag = videos_by_tag
        cache.fetched_for_date = today
    else:
        cache = LessonVideoCache(
            channel_id=channel.id,
            fetched_for_date=today,
            need_tags=need_tags,
            videos_by_tag=videos_by_tag,
        )
        db.add(cache)

    db.commit()
    db.refresh(cache)
    return _serialize_video_cache(cache)
