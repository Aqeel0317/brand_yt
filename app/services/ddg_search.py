import asyncio
import datetime as dt
import logging

from app.core.config import get_settings

logger = logging.getLogger("ddg_search")
settings = get_settings()


def _sync_search(query: str, max_results: int, timelimit: str | None = None) -> list[dict]:
    """Runs the blocking ddgs call. Isolated so it can be dispatched to a
    thread from async route handlers via asyncio.to_thread."""
    try:
        from ddgs import DDGS  # `ddgs` (formerly `duckduckgo_search`)
    except ImportError:  # pragma: no cover - fallback for older package name
        from duckduckgo_search import DDGS  # type: ignore

    results: list[dict] = []
    try:
        with DDGS() as ddgs:
            for item in ddgs.text(
                query,
                region=settings.DDG_REGION,
                safesearch="moderate",
                max_results=max_results,
                timelimit=timelimit,
            ):
                results.append(
                    {
                        "title": item.get("title", ""),
                        "snippet": item.get("body", ""),
                        "url": item.get("href", ""),
                    }
                )
    except Exception:  # noqa: BLE001
        logger.exception("DuckDuckGo search failed for query=%r", query)
    return results


async def search_trending_topics(niche: str, max_results: int | None = None) -> list[dict]:
    """Searches DuckDuckGo for what's trending in the user's niche right
    now, used to ground the weekly roadmap's video ideas in real, current
    topics instead of generic evergreen suggestions."""
    max_results = max_results or settings.DDG_MAX_RESULTS
    now = dt.datetime.utcnow()
    # Anchor query to the current month/year and limit to recent results for fresher trends.
    query = f"{niche} YouTube trends {now.strftime('%B')} {now.year}"
    return await asyncio.to_thread(_sync_search, query, max_results, "w")


async def search_video_ideas(niche: str, max_results: int | None = None) -> list[dict]:
    max_results = max_results or settings.DDG_MAX_RESULTS
    now = dt.datetime.utcnow()
    # Bias toward breakout ideas surfacing this week/day to avoid stale recommendations.
    query = f"{niche} breakout YouTube video ideas {now.strftime('%B')} {now.year}"
    return await asyncio.to_thread(_sync_search, query, max_results, "d")
