import datetime as dt
import logging
import re
import xml.etree.ElementTree as ET

import httpx

from app.core.config import get_settings

logger = logging.getLogger("youtube_analyzer")
settings = get_settings()

_RSS_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "media": "http://search.yahoo.com/mrss/",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

_YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"


class ChannelFetchError(Exception):
    def __init__(self, message: str, *, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal


def _normalize_channel_url(raw: str) -> str:
    raw = raw.strip()
    if not raw.startswith("http"):
        raw = f"https://www.youtube.com/{raw.lstrip('/')}" if not raw.startswith("@") else f"https://www.youtube.com/{raw}"
    return raw


async def fetch_channel_metadata(channel_url: str) -> dict:
    """Return accurate channel metadata + latest video stats.

    Prefers the official YouTube Data API when a YOUTUBE_API_KEY is
    configured (real view counts, upload playlist, etc.) and falls back
    to the legacy About-page/RSS scrape otherwise so existing behavior
    still works without an API key."""
    url = _normalize_channel_url(channel_url)
    handle = _extract_handle_from_url(url)
    channel_id_from_url = _extract_channel_id_from_url(url)
    api_configured = bool(settings.YOUTUBE_API_KEY)

    if api_configured and (channel_id_from_url or handle):
        try:
            return await _fetch_metadata_via_data_api(channel_id_from_url, handle)
        except ChannelFetchError as exc:
            if exc.fatal:
                raise
            logger.warning("YouTube Data API lookup failed (%s). Falling back to RSS scrape.", exc)

    scraped = await _scrape_channel_metadata(url)

    if api_configured and not (channel_id_from_url or handle) and scraped.get("channel_id"):
        try:
            return await _fetch_metadata_via_data_api(scraped.get("channel_id"), None)
        except ChannelFetchError as exc:
            if exc.fatal:
                raise
            logger.warning(
                "YouTube Data API retry with scraped channel_id failed (%s). Keeping scraped data.",
                exc,
            )

    return scraped


async def _fetch_metadata_via_data_api(channel_id: str | None, handle: str | None) -> dict:
    api_key = settings.YOUTUBE_API_KEY
    if not api_key:
        raise ChannelFetchError("YouTube Data API key is not configured.")

    params = {"part": "snippet,contentDetails,statistics", "key": api_key}
    if channel_id:
        params["id"] = channel_id
    elif handle:
        params["forHandle"] = handle.lstrip("@")
    else:
        raise ChannelFetchError(
            "Channel URL must include a /channel/UC... id or @handle for Data API lookups."
        )

    async with httpx.AsyncClient(timeout=settings.CHANNEL_FETCH_TIMEOUT_SECONDS) as client:
        try:
            resp = await client.get(f"{_YOUTUBE_API_BASE}/channels", params=params)
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            fatal = exc.response.status_code in (400, 401, 403)
            message = "YouTube Data API rejected the request; verify YOUTUBE_API_KEY and channel URL."
            raise ChannelFetchError(message, fatal=fatal) from exc
        except httpx.HTTPError as exc:
            raise ChannelFetchError("Unable to reach YouTube Data API") from exc

        payload = resp.json()
        items = payload.get("items") or []
        if not items:
            raise ChannelFetchError("YouTube Data API could not locate that channel.")

        channel = items[0]
        uploads_playlist = (
            channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
        )
        if not uploads_playlist:
            raise ChannelFetchError("Channel does not expose an uploads playlist via the API.")

        recent_videos = await _fetch_recent_videos_via_api(client, uploads_playlist, api_key)

        snippet = channel.get("snippet", {})
        statistics = channel.get("statistics", {})
        return {
            "channel_id": channel.get("id"),
            "channel_name": snippet.get("title"),
            "description": snippet.get("description"),
            "subscriber_count": statistics.get("subscriberCount"),
            "recent_video_titles": [v.get("title", "") for v in recent_videos],
            "recent_videos": recent_videos,
        }


async def _fetch_recent_videos_via_api(client: httpx.AsyncClient, playlist_id: str, api_key: str) -> list[dict]:
    params = {
        "part": "contentDetails,snippet",
        "playlistId": playlist_id,
        "maxResults": 15,
        "key": api_key,
    }
    try:
        resp = await client.get(f"{_YOUTUBE_API_BASE}/playlistItems", params=params)
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        fatal = exc.response.status_code in (400, 401, 403)
        raise ChannelFetchError("Unable to read uploads playlist via Data API.", fatal=fatal) from exc
    except httpx.HTTPError as exc:
        raise ChannelFetchError("Uploads playlist request failed.") from exc

    playlist_items = resp.json().get("items", [])
    video_order: list[str] = []
    video_meta: dict[str, dict] = {}
    for entry in playlist_items:
        details = entry.get("contentDetails") or {}
        snippet = entry.get("snippet") or {}
        video_id = details.get("videoId")
        if not video_id:
            continue
        video_order.append(video_id)
        video_meta[video_id] = {
            "video_id": video_id,
            "title": snippet.get("title", ""),
            "published": details.get("videoPublishedAt") or snippet.get("publishedAt"),
        }

    if not video_order:
        return []

    stats_index: dict[str, dict] = {}
    for chunk in _chunked(video_order, 50):
        stats_params = {"part": "statistics", "id": ",".join(chunk), "key": api_key}
        try:
            stats_resp = await client.get(f"{_YOUTUBE_API_BASE}/videos", params=stats_params)
            stats_resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            fatal = exc.response.status_code in (400, 401, 403)
            raise ChannelFetchError("Video stats lookup failed via Data API.", fatal=fatal) from exc
        except httpx.HTTPError as exc:
            raise ChannelFetchError("Video stats request failed.") from exc

        for item in stats_resp.json().get("items", []):
            video_id = item.get("id")
            stats_payload = item.get("statistics", {})
            stats_index[video_id] = {
                "views": _safe_int(stats_payload.get("viewCount")),
                "rating_count": _safe_int(stats_payload.get("likeCount")),
            }

    enriched: list[dict] = []
    for video_id in video_order:
        base = video_meta.get(video_id, {"video_id": video_id})
        stats_payload = stats_index.get(video_id, {})
        enriched.append(
            {
                "video_id": video_id,
                "title": base.get("title", ""),
                "published": base.get("published"),
                "views": stats_payload.get("views"),
                "rating_count": stats_payload.get("rating_count"),
            }
        )

    return enriched


async def _scrape_channel_metadata(url: str) -> dict:
    about_url = url.rstrip("/") + "/about"

    async with httpx.AsyncClient(
        headers=_HEADERS, timeout=settings.CHANNEL_FETCH_TIMEOUT_SECONDS, follow_redirects=True
    ) as client:
        try:
            resp = await client.get(about_url)
            resp.raise_for_status()
            html = resp.text
        except httpx.HTTPError as e:
            raise ChannelFetchError(f"Could not reach the channel page: {e}") from e

        channel_id = _extract(r'"channelId":"(UC[\w-]{22})"', html) or _extract(
            r'"externalId":"(UC[\w-]{22})"', html
        )
        channel_name = _extract(r'"title":"([^"]+)","description"', html) or _extract(
            r"<title>(.*?)</title>", html
        )
        description = _extract(r'"description":\{"simpleText":"((?:[^"\\]|\\.)*)"\}', html)
        if description:
            description = description.encode().decode("unicode_escape", errors="ignore")

        subscriber_count = _extract(
            r'"subscriberCountText":\{"simpleText":"([^"]+)"', html
        ) or _extract(r'"subscriberCountText":\{"accessibility":\{"accessibilityData":\{"label":"([^"]+)"', html)

        recent_videos: list[dict] = []
        if channel_id:
            try:
                feed_resp = await client.get(
                    "https://www.youtube.com/feeds/videos.xml", params={"channel_id": channel_id}
                )
                if feed_resp.status_code == 200:
                    recent_videos = _parse_video_feed(feed_resp.text)
            except httpx.HTTPError:
                logger.warning("RSS feed fetch failed for channel_id=%s", channel_id)

    if not channel_name and not channel_id:
        raise ChannelFetchError(
            "Couldn't find that channel. Double-check the link (e.g. https://www.youtube.com/@handle) and try again."
        )

    return {
        "channel_id": channel_id,
        "channel_name": (channel_name or "").replace(" - YouTube", "").strip() or None,
        "description": (description or "").strip() or None,
        "subscriber_count": subscriber_count,
        "recent_video_titles": [v["title"] for v in recent_videos],
        "recent_videos": recent_videos,
    }


def _extract_handle_from_url(url: str) -> str | None:
    handle_match = re.search(r"youtube\.com/@([A-Za-z0-9._-]+)", url)
    if handle_match:
        return f"@{handle_match.group(1)}"
    if url.startswith("https://www.youtube.com/@"):
        return url.split("youtube.com/")[-1]
    return None


def _extract_channel_id_from_url(url: str) -> str | None:
    match = re.search(r"/channel/(UC[\w-]{22})", url)
    return match.group(1) if match else None


def _chunked(sequence: list[str], size: int) -> list[list[str]]:
    return [sequence[i : i + size] for i in range(0, len(sequence), size)]


def _safe_int(value: str | int | None) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_video_feed(xml_text: str) -> list[dict]:
    """Parses the channel's public RSS feed into per-video stats. YouTube's
    feed includes <media:community><media:statistics views=...> and
    <media:starRating> per entry — this gives real view counts and an
    engagement signal (rating count/average) WITHOUT needing a YouTube
    Data API key. Feed is capped at the 15 most recent uploads by YouTube
    itself."""
    videos: list[dict] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        logger.warning("Could not parse YouTube RSS feed XML")
        return videos

    for entry in root.findall("atom:entry", _RSS_NS):
        title_el = entry.find("atom:title", _RSS_NS)
        video_id_el = entry.find("yt:videoId", _RSS_NS)
        published_el = entry.find("atom:published", _RSS_NS)
        group = entry.find("media:group", _RSS_NS)

        views = None
        rating_avg = None
        rating_count = None
        if group is not None:
            stats_el = group.find("media:community/media:statistics", _RSS_NS)
            if stats_el is not None and stats_el.get("views") is not None:
                views = int(stats_el.get("views"))
            rating_el = group.find("media:community/media:starRating", _RSS_NS)
            if rating_el is not None:
                rating_avg = float(rating_el.get("average", 0) or 0)
                rating_count = int(rating_el.get("count", 0) or 0)

        published = None
        if published_el is not None and published_el.text:
            try:
                published = dt.datetime.fromisoformat(published_el.text.replace("Z", "+00:00"))
            except ValueError:
                published = None

        videos.append(
            {
                "video_id": video_id_el.text if video_id_el is not None else None,
                "title": title_el.text if title_el is not None else "",
                "published": published.isoformat() if published else None,
                "views": views,
                "rating_avg": rating_avg,
                "rating_count": rating_count,
            }
        )
    return videos


def _extract(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text)
    return m.group(1) if m else None
