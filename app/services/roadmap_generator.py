from datetime import datetime, timezone
import json
import logging
import re
from textwrap import dedent

from app.services.azure_openai_client import AzureOpenAIError, azure_chat_json
from app.services.ddg_search import search_trending_topics, search_video_ideas

logger = logging.getLogger("roadmap_generator")

_DAY_LABELS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_CURRENT_TS = datetime.now(timezone.utc)
_CURRENT_DATE_HUMAN = _CURRENT_TS.strftime("%B %d, %Y")
_MIN_PRESENT_YEAR = 2026
_CURRENT_YEAR = max(_CURRENT_TS.year, _MIN_PRESENT_YEAR)
_YEAR_PATTERN = re.compile(r"\b20\d{2}\b")

_SYSTEM_PROMPT = dedent(
        f"""
        You are an expert YouTube content strategist and growth consultant. You create weekly content
        roadmaps that are specific, actionable, and grounded in what is ACTUALLY trending right now (you
        will be given real, current search results — use them; don't invent your own generic trends).
        Today's date is {_CURRENT_DATE_HUMAN}; every recommendation must feel current. If you mention a
        year, default to {_CURRENT_YEAR} or later unless the user explicitly supplied an older reference
        for historical context, and never recycle stale pre-{_CURRENT_YEAR} phrasing.

        Given a channel's profile — including, when available, its real analytics (view trend, upload
        cadence, best-performing video) and a prior analysis of mistakes to avoid and what's working — plus
        a list of current trending-topic search results in its niche, produce a 7-day content roadmap.
        Actively steer the plan AWAY from any listed "mistakes_to_avoid" (e.g. if upload cadence was
        flagged inconsistent, make the posting_time recommendations reinforce a steady schedule; if a topic
        area was flagged as underperforming, don't lean on it) and toward doubling down on what the
        analysis says is working. For each of the 7 days, produce ONE video idea. Mix short-form (under 60s,
        vertical, YouTube Shorts) and long-form (8-15 min) videos across the week — roughly 60% shorts / 40%
        long-form unless the channel's history suggests otherwise. Each day's idea must include:
        - video_type: "short" or "long"
        - title: a punchy, clickable YouTube title (avoid clickbait that overpromises)
        - description: 2-3 sentences on what the video covers and why it will resonate now
        - thumbnail_prompt: a detailed prompt an AI image generator could use to create the thumbnail
            (describe subject, expression/pose, text overlay to include, colors, composition)
        - caption: a ready-to-post video caption/description for YouTube (2-4 sentences, include a call to
            action)
        - hashtags: 5-8 relevant hashtags (no # symbol needed in the JSON, just the words)
        - posting_time: a specific recommended day+time in the user's likely audience timezone context
            (e.g. "Tuesday 6:00 PM"), based on typical engagement patterns for the niche
        - trending_topic_used: the specific trending topic/search result this idea is based on (or null if
            it's an evergreen idea not tied to a specific trend)

        Also return a 2-3 sentence "summary" of the week's overall strategy and a "trending_topics" array
        of the 5-8 most relevant current trending topics you identified from the search results (short
        phrases). When referencing launches, regulations, or seasonal hooks, align timing and language to
        {_CURRENT_YEAR} so the plan never reads like an outdated guide.

        If the payload includes "creator_requested_topics", make sure those user-supplied topics are
        deliberately incorporated and clearly referenced in the roadmap (pair them with live trends or give
        them their own day) unless they conflict with constraints.

        Respond ONLY with a JSON object of this exact shape:
        {{
            "summary": "string",
            "trending_topics": ["string", ...],
            "days": [
                {{
                    "day_label": "Monday",
                    "video_type": "short|long",
                    "title": "string",
                    "description": "string",
                    "thumbnail_prompt": "string",
                    "caption": "string",
                    "hashtags": ["string", ...],
                    "posting_time": "string",
                    "trending_topic_used": "string or null"
                }}
            ]
        }}

        The "days" array must have exactly 7 items, one per day of the week starting Monday.
        """
)


def _freshen_years(text: str) -> str:
    """Ensure copy never references years earlier than the enforced current year."""
    if not isinstance(text, str):
        return text

    def _swap(match: re.Match) -> str:
        year = int(match.group(0))
        if year < _CURRENT_YEAR:
            return str(_CURRENT_YEAR)
        return match.group(0)

    return _YEAR_PATTERN.sub(_swap, text)


def _sanitize_roadmap_years(data: dict) -> dict:
    data["summary"] = _freshen_years(data.get("summary", ""))
    trending_topics = data.get("trending_topics")
    if isinstance(trending_topics, list):
        data["trending_topics"] = [_freshen_years(topic) for topic in trending_topics]
    else:
        data["trending_topics"] = []

    days = data.get("days")
    if not isinstance(days, list):
        data["days"] = []
        return data

    for day in days:
        for key in [
            "day_label",
            "video_type",
            "title",
            "description",
            "thumbnail_prompt",
            "caption",
            "posting_time",
            "trending_topic_used",
        ]:
            if key in day and isinstance(day[key], str):
                day[key] = _freshen_years(day[key])

        if isinstance(day.get("hashtags"), list):
            day["hashtags"] = [_freshen_years(tag) for tag in day["hashtags"]]

    return data


def _fallback_roadmap(niche: str, trending: list[dict]) -> dict:
    """Used only if Azure OpenAI is unavailable/misconfigured, so a
    roadmap request never hard-fails the user."""
    topics = [t["title"] for t in trending[:7]] or [f"{niche} basics"] * 7
    days = []
    for i, label in enumerate(_DAY_LABELS):
        topic = topics[i % len(topics)]
        is_short = i % 5 != 0
        days.append(
            {
                "day_label": label,
                "video_type": "short" if is_short else "long",
                "title": f"{niche.title()}: {topic}"[:100],
                "description": f"A video covering {topic} for the {niche} audience.",
                "thumbnail_prompt": f"Bold thumbnail about '{topic}' in the {niche} niche, bright colors, large readable text overlay, excited expression.",
                "caption": f"Today we're diving into {topic}. Like and subscribe for more {niche} content! What do you think — let me know below.",
                "hashtags": [niche.replace(" ", ""), "youtube", "shorts" if is_short else "youtubevideo"],
                "posting_time": ["Monday", "Wednesday", "Friday"][i % 3] + " 6:00 PM",
                "trending_topic_used": topic,
            }
        )
    return _sanitize_roadmap_years({
        "summary": f"A balanced week of short and long-form {niche} content built around current trends. AI-generated fallback plan — connect Azure OpenAI for a fully tailored strategy.",
        "trending_topics": topics,
        "days": days,
    })


async def generate_weekly_roadmap(
    channel: dict,
    onboarding: dict | None,
    focus_note: str | None = None,
    user_topics: list[str] | None = None,
) -> dict:
    """channel: dict with channel_name/niche/description/recent_video_titles.
    onboarding: dict with strengths/weaknesses/interests (may be None).
    Returns the AI's structured roadmap dict (summary/trending_topics/days)."""
    niche = channel.get("niche") or "general content"

    trending, ideas = [], []
    try:
        trending = await search_trending_topics(niche)
        ideas = await search_video_ideas(niche)
    except Exception:  # noqa: BLE001
        logger.exception("DuckDuckGo trend search failed; continuing without live trends")

    search_context = {
        "trending_topic_results": trending,
        "video_idea_search_results": ideas,
    }

    channel_analysis = channel.get("analysis") or {}
    user_payload = {
        "channel_name": channel.get("channel_name"),
        "niche": niche,
        "channel_description": channel.get("description"),
        "recent_video_titles": channel.get("recent_video_titles", []),
        "channel_analytics": channel.get("analytics") or {},
        "prior_mistakes_to_avoid": channel_analysis.get("mistakes_to_avoid", []),
        "prior_strengths_observed": channel_analysis.get("strengths_observed", []),
        "prior_best_content_ideas": channel_analysis.get("best_content_ideas", []),
        "creator_strengths": (onboarding or {}).get("strengths", []),
        "creator_weaknesses": (onboarding or {}).get("weaknesses", []),
        "creator_interests": (onboarding or {}).get("interests", []),
        "focus_note": focus_note,
        "creator_requested_topics": user_topics or [],
        "live_search_results": search_context,
        "current_date": _CURRENT_DATE_HUMAN,
        "current_year": _CURRENT_YEAR,
    }

    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]

    try:
        content, _, _ = await azure_chat_json(messages, max_completion_tokens=4000)
        data = json.loads(content)
        assert len(data.get("days", [])) == 7
        return _sanitize_roadmap_years(data)
    except AzureOpenAIError as e:
        logger.warning("Falling back to rule-based roadmap: %s", e)
        return _fallback_roadmap(niche, trending)
    except (json.JSONDecodeError, AssertionError, KeyError) as e:
        logger.warning("AI returned unexpected roadmap shape, falling back: %s", e)
        return _fallback_roadmap(niche, trending)
    except Exception:
        logger.exception("Unexpected roadmap generation failure; using fallback plan")
        return _fallback_roadmap(niche, trending)
