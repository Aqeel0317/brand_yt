import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import Channel, MissedDayJustification, OnboardingProfile, Roadmap, User, VideoIdea
from app.schemas.roadmap import (
    JustifyMissedDayRequest,
    JustifyMissedDayResponse,
    RoadmapBriefGenerateRequest,
    RoadmapBriefQuestionList,
    RoadmapGenerateRequest,
    RoadmapOut,
    VideoIdeaOut,
    VideoIdeaUploadRequest,
)
from app.services.roadmap_generator import generate_weekly_roadmap
from app.services.script_generator import format_script_as_text, generate_script

router = APIRouter(prefix="/api/roadmaps", tags=["roadmaps"])

BRIEF_QUESTIONS = [
    {
        "key": "goal",
        "question": "What outcome should this week focus on?",
        "helper": "Examples: spike subscribers, revive watch time, promote a product, prep for launch.",
        "type": "select",
        "options": ["Spike subscribers", "Revive watch time", "Promote an offer", "Test a new niche angle"],
    },
    {
        "key": "audience",
        "question": "Who is the primary audience segment for this sprint?",
        "helper": "Describe the persona or viewer slice you must resonate with.",
        "type": "text",
    },
    {
        "key": "format",
        "question": "Which format needs the extra push?",
        "helper": "Guide the mix toward shorts, deep dives, lives, or a blend.",
        "type": "select",
        "options": ["Short-form/Shorts", "Long-form breakdowns", "Live/community streams", "Mix of both"],
    },
    {
        "key": "launch",
        "question": "Any launches, collabs, or timely hooks coming up?",
        "helper": "Mention product drops, sponsorships, trending news, or collaborations in play.",
        "type": "text",
    },
    {
        "key": "user_topics",
        "question": "Do you already have topics you want to cover next week?",
        "helper": "List working titles or bullet points — the AI will weave them into the 7-day plan.",
        "type": "text",
    },
    {
        "key": "constraints",
        "question": "Any constraints or notes the AI must respect?",
        "helper": "Share editing bandwidth, topics to avoid, or guardrails the plan must follow.",
        "type": "text",
    },
]


@router.get("/brief/questions", response_model=RoadmapBriefQuestionList)
def get_brief_questions():
    return {"questions": BRIEF_QUESTIONS}


@router.post("/generate", response_model=RoadmapOut, status_code=status.HTTP_201_CREATED)
async def generate_roadmap(
    body: RoadmapGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    channel = db.query(Channel).filter(Channel.id == body.channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    return await _generate_and_store_roadmap(channel, user, db, body.focus_note)


@router.post("/brief/generate", response_model=RoadmapOut, status_code=status.HTTP_201_CREATED)
async def generate_roadmap_with_brief(
    body: RoadmapBriefGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    channel = db.query(Channel).filter(Channel.id == body.channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    focus_note, user_topics = _answers_to_focus_note_and_topics(body.answers)
    return await _generate_and_store_roadmap(channel, user, db, focus_note, user_topics)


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


@router.post("/{roadmap_id}/ideas/{idea_id}/upload", response_model=VideoIdeaOut)
def mark_idea_uploaded(
    roadmap_id: int,
    idea_id: int,
    body: VideoIdeaUploadRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark (or unmark) a roadmap day as uploaded. This is what clears the
    'you missed a day' flag on the dashboard once the user actually posts,
    without needing a justification."""
    idea = (
        db.query(VideoIdea)
        .join(Roadmap, VideoIdea.roadmap_id == Roadmap.id)
        .join(Channel, Roadmap.channel_id == Channel.id)
        .filter(VideoIdea.id == idea_id, Roadmap.id == roadmap_id, Channel.user_id == user.id)
        .first()
    )
    if not idea:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video idea not found")

    idea.is_uploaded = body.is_uploaded
    idea.uploaded_at = dt.datetime.now(dt.timezone.utc) if body.is_uploaded else None
    db.commit()
    db.refresh(idea)
    return idea


@router.post("/{roadmap_id}/ideas/{idea_id}/script", response_model=VideoIdeaOut)
async def generate_idea_script(
    roadmap_id: int,
    idea_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generates (or regenerates) a full script/outline for one video idea,
    on demand — kept as a separate call from roadmap generation so it only
    costs an AI call when the user actually wants to film that day."""
    idea = (
        db.query(VideoIdea)
        .join(Roadmap, VideoIdea.roadmap_id == Roadmap.id)
        .join(Channel, Roadmap.channel_id == Channel.id)
        .filter(VideoIdea.id == idea_id, Roadmap.id == roadmap_id, Channel.user_id == user.id)
        .first()
    )
    if not idea:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video idea not found")

    idea_dict = {
        "title": idea.title,
        "description": idea.description,
        "video_type": idea.video_type,
        "thumbnail_prompt": idea.thumbnail_prompt,
        "caption": idea.caption,
        "trending_topic_used": idea.trending_topic_used,
    }
    script = await generate_script(idea_dict)

    idea.script = format_script_as_text(script)
    idea.script_generated_at = dt.datetime.now(dt.timezone.utc)
    db.commit()
    db.refresh(idea)
    return idea


@router.post("/{roadmap_id}/ideas/{idea_id}/justify", response_model=JustifyMissedDayResponse)
async def justify_missed_day(
    roadmap_id: int,
    idea_id: int,
    body: JustifyMissedDayRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Record why a scheduled video was missed, then regenerate the
    roadmap with that context so the plan adapts (push the day back,
    lighten the week, swap format, etc.) instead of just nagging."""
    idea = (
        db.query(VideoIdea)
        .join(Roadmap, VideoIdea.roadmap_id == Roadmap.id)
        .join(Channel, Roadmap.channel_id == Channel.id)
        .filter(VideoIdea.id == idea_id, Roadmap.id == roadmap_id, Channel.user_id == user.id)
        .first()
    )
    if not idea:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video idea not found")

    channel = db.query(Channel).filter(Channel.id == idea.roadmap.channel_id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    reason = body.reason.strip()
    if not reason:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reason cannot be empty")

    focus_note = (
        f'The user missed the scheduled video "{idea.title}" ({idea.day_label}) '
        f'and gave this reason: "{reason}". Adjust the remaining plan to account '
        f"for this — push work back, lighten the load, or swap format as needed."
    )

    new_roadmap = await _generate_and_store_roadmap(channel, user, db, focus_note)

    justification = MissedDayJustification(
        channel_id=channel.id,
        video_idea_id=idea.id,
        day_label=idea.day_label,
        video_title=idea.title,
        reason=reason,
        resulting_roadmap_id=new_roadmap.id,
    )
    db.add(justification)
    db.commit()

    return JustifyMissedDayResponse(
        roadmap=new_roadmap,
        message="Roadmap adjusted based on your update.",
    )


async def _generate_and_store_roadmap(
    channel: Channel,
    user: User,
    db: Session,
    focus_note: str | None,
    user_topics: list[str] | None = None,
) -> Roadmap:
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

    ai_result = await generate_weekly_roadmap(
        channel_dict,
        onboarding_dict,
        focus_note=focus_note,
        user_topics=user_topics,
    )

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
    db.flush()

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


def _answers_to_focus_note_and_topics(answers: dict[str, str] | None) -> tuple[str | None, list[str] | None]:
    if not answers:
        return None, None

    lines: list[str] = []
    user_topics: list[str] = []
    for question in BRIEF_QUESTIONS:
        raw = answers.get(question["key"])
        if not raw:
            continue
        cleaned = raw.strip()
        if not cleaned:
            continue

        if question["key"] == "user_topics":
            topics = _split_topics(cleaned)
            if topics:
                user_topics = topics
                lines.append(
                    "Creator-supplied next-week topics to prioritize: " + ", ".join(topics)
                )
            else:
                lines.append(f"{question['question']} {cleaned}")
            continue

        lines.append(f"{question['question']} {cleaned}")

    focus_note = " | ".join(lines) if lines else None
    return focus_note, (user_topics or None)


def _split_topics(raw: str) -> list[str]:
    topics: list[str] = []
    for segment in raw.replace('\n', ',').split(','):
        cleaned = segment.replace('\u2022', '').strip()
        cleaned = cleaned.lstrip('-*').strip()
        if cleaned:
            topics.append(cleaned)
    return topics
