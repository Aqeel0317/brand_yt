from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import Channel, Competitor, User
from app.schemas.competitor import CompetitorCreateRequest, CompetitorOut
from app.services.competitor_benchmark import benchmark_against_competitor, compute_competitor_analytics
from app.services.youtube_analyzer import ChannelFetchError, fetch_channel_metadata

router = APIRouter(prefix="/api/competitors", tags=["competitors"])

_MAX_COMPETITORS_PER_CHANNEL = 3  # keep it premium-tier friendly / cost-bounded


def _get_owned_channel(db: Session, channel_url: str, user: User) -> Channel:
    channel = (
        db.query(Channel)
        .filter(Channel.channel_url == channel_url, Channel.user_id == user.id)
        .first()
    )
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found for this user")
    return channel


async def _build_competitor(db: Session, channel: Channel, competitor_url: str) -> Competitor:
    try:
        meta = await fetch_channel_metadata(competitor_url)
    except ChannelFetchError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    recent_videos = meta.get("recent_videos", [])
    analytics = compute_competitor_analytics(recent_videos)

    benchmark = await benchmark_against_competitor(
        user_channel_name=channel.channel_name,
        user_analytics=channel.analytics,
        user_recent_titles=channel.recent_video_titles,
        competitor_name=meta.get("channel_name"),
        competitor_analytics=analytics,
        competitor_recent_titles=meta.get("recent_video_titles", []),
    )

    return Competitor(
        channel_id=channel.id,
        competitor_channel_url=competitor_url,
        competitor_channel_id=meta.get("channel_id"),
        competitor_name=meta.get("channel_name"),
        subscriber_count=meta.get("subscriber_count"),
        recent_videos=recent_videos,
        analytics=analytics,
        benchmark=benchmark,
    )


@router.post("", response_model=CompetitorOut, status_code=status.HTTP_201_CREATED)
async def add_competitor(
    body: CompetitorCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    channel = _get_owned_channel(db, body.channel_url, user)

    existing_count = db.query(Competitor).filter(Competitor.channel_id == channel.id).count()
    if existing_count >= _MAX_COMPETITORS_PER_CHANNEL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Max {_MAX_COMPETITORS_PER_CHANNEL} tracked competitors per channel.",
        )

    competitor = await _build_competitor(db, channel, body.competitor_channel_url)
    db.add(competitor)
    try:
        db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This competitor is already tracked.") from e
    db.refresh(competitor)
    return competitor


@router.get("", response_model=list[CompetitorOut])
def list_competitors(
    channel_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    channel = db.query(Channel).filter(Channel.id == channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    return (
        db.query(Competitor)
        .filter(Competitor.channel_id == channel.id)
        .order_by(Competitor.created_at.desc())
        .all()
    )


@router.post("/{competitor_id}/refresh", response_model=CompetitorOut)
async def refresh_competitor(
    competitor_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    competitor = (
        db.query(Competitor)
        .join(Channel, Competitor.channel_id == Channel.id)
        .filter(Competitor.id == competitor_id, Channel.user_id == user.id)
        .first()
    )
    if not competitor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Competitor not found")

    channel = db.query(Channel).filter(Channel.id == competitor.channel_id).first()
    rebuilt = await _build_competitor(db, channel, competitor.competitor_channel_url)

    competitor.competitor_channel_id = rebuilt.competitor_channel_id
    competitor.competitor_name = rebuilt.competitor_name
    competitor.subscriber_count = rebuilt.subscriber_count
    competitor.recent_videos = rebuilt.recent_videos
    competitor.analytics = rebuilt.analytics
    competitor.benchmark = rebuilt.benchmark

    db.commit()
    db.refresh(competitor)
    return competitor


@router.delete("/{competitor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_competitor(
    competitor_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    competitor = (
        db.query(Competitor)
        .join(Channel, Competitor.channel_id == Channel.id)
        .filter(Competitor.id == competitor_id, Channel.user_id == user.id)
        .first()
    )
    if not competitor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Competitor not found")
    db.delete(competitor)
    db.commit()
