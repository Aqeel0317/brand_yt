import json
import logging

from app.services.azure_openai_client import AzureOpenAIError, azure_chat_json
from app.services.channel_analytics import compute_channel_analytics

logger = logging.getLogger("competitor_benchmark")

_SYSTEM_PROMPT = """You are a YouTube growth strategist comparing one creator's channel against a \
named competitor in the same niche. You will be given both channels' computed analytics (avg/median \
views, view trend, upload cadence, days since last upload, best-performing video) and recent video \
titles. Identify the SPECIFIC, evidence-based gaps that explain why the competitor is outperforming \
(or underperforming) — never generic advice like "post more" without tying it to the actual numbers.

Respond ONLY with a JSON object of this exact shape:
{
  "headline": "1 sentence, the single biggest gap or advantage, phrased plainly (e.g. 'They upload 3x more often and it shows in view trend')",
  "gaps": [
    {"area": "upload_cadence|avg_views|topic_focus|format|consistency", "finding": "specific evidence-based finding comparing the two", "recommendation": "one specific, actionable fix"}
  ],
  "where_you_win": ["1-3 specific things the user's channel is doing better or has an edge on, if any — be honest, say [] if none stand out"],
  "topics_they_cover_you_dont": ["short topic/format phrases from the competitor's recent titles that don't appear in the user's own recent titles"]
}
Give 2-5 items in "gaps", ordered by impact (biggest gap first)."""


def _fallback_benchmark(user_analytics: dict, competitor_analytics: dict, competitor_name: str | None) -> dict:
    """Rule-based comparison used only if Azure OpenAI is unavailable."""
    gaps = []

    ua, ca = user_analytics.get("avg_views"), competitor_analytics.get("avg_views")
    if ua is not None and ca is not None and ca > 0:
        diff_pct = round(((ca - ua) / ca) * 100, 1) if ca else None
        if diff_pct and diff_pct > 15:
            gaps.append({
                "area": "avg_views",
                "finding": f"{competitor_name or 'The competitor'} averages {ca} views/video vs your {ua} — a {diff_pct}% gap.",
                "recommendation": "Study their best-performing video's title/thumbnail pattern and adapt it to your niche.",
            })

    u_cad, c_cad = user_analytics.get("upload_cadence"), competitor_analytics.get("upload_cadence")
    if c_cad == "consistent" and u_cad == "inconsistent":
        gaps.append({
            "area": "upload_cadence",
            "finding": f"{competitor_name or 'They'} post on a consistent schedule; your uploads are irregular.",
            "recommendation": "Lock in a fixed weekly posting day/time to build audience habit and algorithmic trust.",
        })

    u_days = user_analytics.get("days_since_last_upload") or 0
    c_days = competitor_analytics.get("days_since_last_upload") or 0
    if u_days - c_days > 10:
        gaps.append({
            "area": "consistency",
            "finding": f"It's been {u_days} days since your last upload vs {c_days} for the competitor.",
            "recommendation": "Publish something this week, even a short-form video, to close the gap.",
        })

    if not gaps:
        gaps = [{
            "area": "avg_views",
            "finding": "Not enough data to compute a confident gap right now.",
            "recommendation": "Connect Azure OpenAI and ensure both channels have public view-count data for deeper analysis.",
        }]

    return {
        "headline": gaps[0]["finding"],
        "gaps": gaps,
        "where_you_win": [],
        "topics_they_cover_you_dont": [],
    }


async def benchmark_against_competitor(
    user_channel_name: str | None,
    user_analytics: dict,
    user_recent_titles: list[str],
    competitor_name: str | None,
    competitor_analytics: dict,
    competitor_recent_titles: list[str],
) -> dict:
    payload = {
        "your_channel": {
            "name": user_channel_name,
            "analytics": user_analytics,
            "recent_titles": user_recent_titles,
        },
        "competitor_channel": {
            "name": competitor_name,
            "analytics": competitor_analytics,
            "recent_titles": competitor_recent_titles,
        },
    }
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    try:
        content, _, _ = await azure_chat_json(messages, max_completion_tokens=900)
        data = json.loads(content)
        assert "gaps" in data
        return data
    except (AzureOpenAIError, json.JSONDecodeError, AssertionError, KeyError) as exc:
        logger.warning("Falling back to rule-based competitor benchmark: %s", exc)
        return _fallback_benchmark(user_analytics, competitor_analytics, competitor_name)


def compute_competitor_analytics(recent_videos: list[dict]) -> dict:
    """Thin wrapper so routes don't need to import channel_analytics directly."""
    return compute_channel_analytics(recent_videos)
