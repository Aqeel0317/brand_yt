import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import Channel, User
from app.schemas.channel import ChannelCreateRequest, ChannelOut
from app.services.azure_openai_client import AzureOpenAIError, azure_chat_json
from app.services.channel_analytics import compute_channel_analytics
from app.services.youtube_analyzer import ChannelFetchError, fetch_channel_metadata

router = APIRouter(prefix="/api/channels", tags=["channels"])


_ANALYSIS_SYSTEM_PROMPT = """You are a senior YouTube growth strategist who reads channel \
analytics for a living. You will be given a channel's name, description, recent video titles \
WITH their real view counts and publish dates, and a pre-computed analytics summary (view \
trend, upload cadence, best/worst performing video, engagement signal). Use these REAL numbers \
— don't just react to the titles in isolation.

Respond ONLY with a JSON object of this exact shape:
{
  "niche": "short niche label, e.g. 'personal finance' or 'gaming - Minecraft'",
  "content_style": "1 sentence describing their current style/format",
  "strengths_observed": ["2-4 things genuinely working, grounded in the data — e.g. reference the best-performing video or a positive trend"],
  "mistakes_to_avoid": ["2-5 specific, evidence-based mistakes or risks — grounded in the analytics (e.g. inconsistent upload cadence, a declining view trend, topics that underperform vs the best video, too long a gap since last upload). Do NOT give generic advice like 'post more' without tying it to the actual numbers given."],
  "best_content_ideas": ["3-5 specific next-video ideas that double down on what's demonstrably working (reference the best-performing video's topic/format/title pattern) while still feeling fresh"],
  "opportunities": ["1-3 short, specific suggestions for underused formats or angles"]
}
If has_view_data is false in the analytics summary, fall back to giving best-effort strengths/ \
opportunities from the titles alone, and make mistakes_to_avoid general best-practice advice \
instead of data-driven — but say so isn't possible to verify with real numbers where relevant."""


async def _analyze_channel(
    channel_name: str | None,
    description: str | None,
    recent_videos: list[dict],
    analytics: dict,
) -> dict:
    payload = {
        "channel_name": channel_name,
        "description": description,
        "recent_videos_with_stats": recent_videos,
        "computed_analytics": analytics,
    }
    messages = [
        {"role": "system", "content": _ANALYSIS_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    try:
        content, _, _ = await azure_chat_json(messages, max_completion_tokens=1200)
        data = json.loads(content)
        assert "niche" in data
        return data
    except (AzureOpenAIError, json.JSONDecodeError, AssertionError, KeyError):
        # Fallback: best-effort niche guess + analytics-only mistakes, no AI needed.
        titles = [v.get("title", "") for v in recent_videos]
        text = " ".join(filter(None, [description] + titles)).lower()
        guess = "general content"
        for kw, label in [
            ("game", "gaming"), ("cook", "cooking"), ("recipe", "cooking"),
            ("workout", "fitness"), ("fitness", "fitness"), ("money", "finance"),
            ("invest", "finance"), ("code", "tech/programming"), ("tech", "tech"),
            ("makeup", "beauty"), ("travel", "travel"), ("business", "business"),
        ]:
            if kw in text:
                guess = label
                break

        mistakes = []
        if analytics.get("view_trend") == "declining":
            mistakes.append(
                f"Views are trending down (~{analytics.get('view_trend_pct_change')}% vs earlier "
                "uploads) — recent topics/formats may not be resonating as well as before."
            )
        if analytics.get("upload_cadence") == "inconsistent":
            mistakes.append(
                "Upload schedule is inconsistent — irregular gaps between videos can hurt "
                "how often the algorithm surfaces new uploads to subscribers."
            )
        if (analytics.get("days_since_last_upload") or 0) > 21:
            mistakes.append(
                f"It's been {analytics.get('days_since_last_upload')} days since the last upload "
                "— extended gaps typically cost channels momentum and reach."
            )
        if not mistakes:
            mistakes = ["Unable to fully analyze with AI right now — connect Azure OpenAI for deeper, data-driven insights."]

        best_ideas = []
        best = analytics.get("best_performing_video")
        if best:
            best_ideas.append(f"Make a follow-up or part 2 to '{best['title']}' — your best performer so far.")

        return {
            "niche": guess,
            "content_style": "Unable to fully analyze with AI right now — best-effort keyword match used.",
            "strengths_observed": [],
            "mistakes_to_avoid": mistakes,
            "best_content_ideas": best_ideas,
            "opportunities": [],
        }


@router.post("", response_model=ChannelOut, status_code=status.HTTP_201_CREATED)
async def add_channel(
    body: ChannelCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        meta = await fetch_channel_metadata(body.channel_url)
    except ChannelFetchError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    recent_videos = meta.get("recent_videos", [])
    analytics = compute_channel_analytics(recent_videos)

    analysis = await _analyze_channel(
        meta.get("channel_name"), meta.get("description"), recent_videos, analytics
    )

    channel = Channel(
        user_id=user.id,
        channel_url=body.channel_url,
        channel_id=meta.get("channel_id"),
        channel_name=meta.get("channel_name"),
        description=meta.get("description"),
        niche=analysis.get("niche"),
        subscriber_count=meta.get("subscriber_count"),
        recent_video_titles=meta.get("recent_video_titles", []),
        recent_videos=recent_videos,
        analytics=analytics,
        analysis=analysis,
    )
    db.add(channel)
    db.commit()
    db.refresh(channel)
    return channel


@router.post("/{channel_id}/refresh", response_model=ChannelOut)
async def refresh_channel(
    channel_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Re-fetches the channel's latest videos/stats and re-runs analytics +
    AI analysis — call this periodically to keep mistakes/ideas current."""
    channel = db.query(Channel).filter(Channel.id == channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    try:
        meta = await fetch_channel_metadata(channel.channel_url)
    except ChannelFetchError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    recent_videos = meta.get("recent_videos", [])
    analytics = compute_channel_analytics(recent_videos)
    analysis = await _analyze_channel(
        meta.get("channel_name"), meta.get("description"), recent_videos, analytics
    )

    channel.channel_name = meta.get("channel_name")
    channel.description = meta.get("description")
    channel.subscriber_count = meta.get("subscriber_count")
    channel.recent_video_titles = meta.get("recent_video_titles", [])
    channel.recent_videos = recent_videos
    channel.analytics = analytics
    channel.analysis = analysis
    channel.niche = analysis.get("niche") or channel.niche

    db.commit()
    db.refresh(channel)
    return channel


@router.get("", response_model=list[ChannelOut])
def list_channels(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(Channel).filter(Channel.user_id == user.id).order_by(Channel.created_at.desc()).all()


@router.get("/{channel_id}", response_model=ChannelOut)
def get_channel(channel_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    channel = db.query(Channel).filter(Channel.id == channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    return channel


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_channel(channel_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    channel = db.query(Channel).filter(Channel.id == channel_id, Channel.user_id == user.id).first()
    if not channel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    db.delete(channel)
    db.commit()
