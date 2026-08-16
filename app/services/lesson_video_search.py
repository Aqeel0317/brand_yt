import asyncio
import datetime as dt
import logging
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from app.core.config import get_settings
from app.db.models import Channel

logger = logging.getLogger("lesson_video_search")
settings = get_settings()

_YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
_MAX_RESULTS_PER_TAG = 4
_TAG_QUERY_SNIPPETS: dict[str, str] = {
    "on_camera": "how to be confident on camera for YouTube",
    "lighting": "lighting setup for YouTube videos",
    "audio": "improve YouTube audio setup",
    "systems": "YouTube production workflow batching tips",
}
_DURATION_RE = re.compile(
    r"P(?:"  # duration designator
    r"(?:(?P<days>\d+)D))?"  # days
    r"(?:T"  # time part
    r"(?:(?P<hours>\d+)H)?"
    r"(?:(?P<minutes>\d+)M)?"
    r"(?:(?P<seconds>\d+)S)?"  # seconds
    r")?"
)


class LessonVideoSearchError(Exception):
    """Raised when neither YouTube nor DuckDuckGo search succeeds."""


async def fetch_lesson_videos(need_tags: list[str], channel: Channel) -> dict[str, list[dict[str, Any]]]:
    """Return a dict[tag] -> [video metadata] for the requested skill tags."""

    deduped_tags = []
    for tag in need_tags:
        if tag not in deduped_tags:
            deduped_tags.append(tag)

    videos_by_tag: dict[str, list[dict[str, Any]]] = {}
    for tag in deduped_tags:
        query = _build_query_for_tag(tag, channel)
        if not query:
            continue
        try:
            videos = await _search_youtube(query, _MAX_RESULTS_PER_TAG)
        except LessonVideoSearchError as exc:
            logger.warning("Lesson video search failed for tag=%s query=%s: %s", tag, query, exc)
            videos = []
        if videos:
            videos_by_tag[tag] = videos

    if not videos_by_tag:
        raise LessonVideoSearchError("No lesson videos available for the requested tags.")

    return videos_by_tag


def _build_query_for_tag(tag: str, channel: Channel) -> str:
    niche = (channel.niche or "YouTube creator").strip()
    suffix = _TAG_QUERY_SNIPPETS.get(tag)
    if suffix:
        return f"{niche} {suffix}".strip()
    return niche


async def _search_youtube(query: str, max_results: int) -> list[dict[str, Any]]:
    if settings.YOUTUBE_API_KEY:
        try:
            return await _search_via_data_api(query, max_results)
        except LessonVideoSearchError:
            logger.exception("YouTube Data API search failed; falling back to DuckDuckGo", extra={"query": query})
    return await asyncio.to_thread(_search_via_ddg, query, max_results)


async def _search_via_data_api(query: str, max_results: int) -> list[dict[str, Any]]:
    api_key = settings.YOUTUBE_API_KEY
    if not api_key:
        raise LessonVideoSearchError("Missing YOUTUBE_API_KEY")

    params = {
        "part": "snippet",
        "q": query,
        "type": "video",
        "maxResults": max_results,
        "order": "relevance",
        "videoEmbeddable": "true",
        "safeSearch": "moderate",
        "key": api_key,
    }

    async with httpx.AsyncClient(timeout=10) as client:
        try:
            resp = await client.get(f"{_YOUTUBE_API_BASE}/search", params=params)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise LessonVideoSearchError("YouTube Data API search request failed") from exc

        payload = resp.json()
        items = payload.get("items", [])
        video_ids = [item.get("id", {}).get("videoId") for item in items]
        video_ids = [vid for vid in video_ids if vid]
        if not video_ids:
            raise LessonVideoSearchError("No videos returned for query")

        details = await _fetch_video_details(client, video_ids)

    videos: list[dict[str, Any]] = []
    for vid in video_ids:
        snippet = details.get(vid, {}).get("snippet", {})
        content = details.get(vid, {}).get("contentDetails", {})
        videos.append(
            {
                "title": snippet.get("title", "Untitled video"),
                "watch_url": f"https://www.youtube.com/watch?v={vid}",
                "video_id": vid,
                "channel_title": snippet.get("channelTitle"),
                "description": snippet.get("description"),
                "thumbnail_url": (snippet.get("thumbnails", {}).get("high") or snippet.get("thumbnails", {}).get("default") or {}).get("url"),
                "published_at": snippet.get("publishedAt"),
                "duration": _format_duration(_parse_iso8601_duration(content.get("duration"))),
            }
        )

    return videos


async def _fetch_video_details(client: httpx.AsyncClient, video_ids: list[str]) -> dict[str, dict[str, Any]]:
    params = {
        "part": "snippet,contentDetails",
        "id": ",".join(video_ids),
        "key": settings.YOUTUBE_API_KEY,
    }
    try:
        resp = await client.get(f"{_YOUTUBE_API_BASE}/videos", params=params)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise LessonVideoSearchError("YouTube Data API video details failed") from exc

    details: dict[str, dict[str, Any]] = {}
    for item in resp.json().get("items", []):
        vid = item.get("id")
        if vid:
            details[vid] = item
    return details


def _search_via_ddg(query: str, max_results: int) -> list[dict[str, Any]]:
    try:
        from ddgs import DDGS
    except ImportError:  # pragma: no cover
        from duckduckgo_search import DDGS  # type: ignore

    videos: list[dict[str, Any]] = []
    with DDGS() as ddgs:
        for item in ddgs.videos(query, safesearch="moderate", max_results=max_results * 2):
            url = item.get("content") or item.get("url") or ""
            video_id = _extract_video_id(url)
            if not video_id:
                continue
            videos.append(
                {
                    "title": item.get("title", "Untitled video"),
                    "watch_url": url,
                    "video_id": video_id,
                    "channel_title": item.get("channel"),
                    "description": item.get("description"),
                    "thumbnail_url": item.get("image"),
                    "published_at": item.get("published"),
                    "duration": item.get("duration"),
                }
            )
            if len(videos) >= max_results:
                break
    if not videos:
        raise LessonVideoSearchError("DuckDuckGo video search returned no results")
    return videos


def _parse_iso8601_duration(value: str | None) -> int:
    if not value:
        return 0
    match = _DURATION_RE.fullmatch(value)
    if not match:
        return 0
    parts = {k: int(v) if v else 0 for k, v in match.groupdict().items()}
    total_seconds = (
        parts.get("days", 0) * 86400
        + parts.get("hours", 0) * 3600
        + parts.get("minutes", 0) * 60
        + parts.get("seconds", 0)
    )
    return total_seconds


def _format_duration(seconds: int) -> str | None:
    if seconds <= 0:
        return None
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs and not hours:
        parts.append(f"{secs}s")
    return " ".join(parts) or f"{seconds}s"


def _extract_video_id(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url)
    if "youtu" not in parsed.netloc:
        return None
    if parsed.netloc.endswith("youtu.be"):
        vid = parsed.path.strip("/")
        return vid or None
    if "watch" in parsed.path:
        params = parse_qs(parsed.query)
        candidates = params.get("v")
        if candidates:
            return candidates[0]
    if parsed.path.startswith("/embed/"):
        return parsed.path.split("/embed/")[-1]
    return None
*** End of File