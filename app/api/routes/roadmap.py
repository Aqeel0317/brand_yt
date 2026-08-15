import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import Channel, OnboardingProfile, Roadmap, User, VideoIdea
from app.schemas.roadmap import RoadmapGenerateRequest, RoadmapOut
from app.services.roadmap_generator import generate_weekly_roadmap

router = APIRouter(prefix="/api/roadmaps", tags=["roadmaps"])


@router.post("/generate", response_model=RoadmapOut, status_code=status.HTTP_201_CREATED)
async def generate_roadmap(
    body: RoadmapGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    channel = db.query(Channel).filter(Channel.id == body.channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    onboarding: OnboardingProfile | None = user.onboarding
    onboarding_dict = (
        {
            "strengths": onboarding.strengths,
            "weaknesses": onboarding.weaknesses,
            "interests": onboarding.interests,
        }
        if onboarding
        else None
    )

    channel_dict = {
        "channel_name": channel.channel_name,
        "niche": channel.niche,
        "description": channel.description,
        "recent_video_titles": channel.recent_video_titles,
        "analytics": channel.analytics,
        "analysis": channel.analysis,
    }

    ai_result = await generate_weekly_roadmap(channel_dict, onboarding_dict, focus_note=body.focus_note)

    week_start = dt.datetime.now(dt.timezone.utc)
    week_end = week_start + dt.timedelta(days=6)

    roadmap = Roadmap(
        channel_id=channel.id,
        week_start=week_start,
        week_end=week_end,
        trending_topics=ai_result.get("trending_topics", []),
        summary=ai_result.get("summary"),
    )
    db.add(roadmap)
    db.flush()  # get roadmap.id before creating child rows

    for i, day in enumerate(ai_result.get("days", [])):
        db.add(
            VideoIdea(
                roadmap_id=roadmap.id,
                day_index=i,
                day_label=day.get("day_label", f"Day {i + 1}"),
                video_type=day.get("video_type", "short"),
                title=day.get("title", ""),
                description=day.get("description", ""),
                thumbnail_prompt=day.get("thumbnail_prompt", ""),
                caption=day.get("caption", ""),
                hashtags=day.get("hashtags", []),
                posting_time=day.get("posting_time", ""),
                trending_topic_used=day.get("trending_topic_used"),
            )
        )

    db.commit()
    db.refresh(roadmap)
    return roadmap


@router.get("/channel/{channel_id}", response_model=list[RoadmapOut])
def list_roadmaps(channel_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    channel = db.query(Channel).filter(Channel.id == channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    return (
        db.query(Roadmap)
        .filter(Roadmap.channel_id == channel_id)
        .order_by(Roadmap.created_at.desc())
        .all()
    )


@router.get("/{roadmap_id}", response_model=RoadmapOut)
def get_roadmap(roadmap_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    roadmap = (
        db.query(Roadmap)
        .join(Channel, Roadmap.channel_id == Channel.id)
        .filter(Roadmap.id == roadmap_id, Channel.user_id == user.id)
        .first()
    )
    if not roadmap:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Roadmap not found")
    return roadmap
