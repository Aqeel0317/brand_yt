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


class ChannelFetchError(Exception):
    pass


def _normalize_channel_url(raw: str) -> str:
    raw = raw.strip()
    if not raw.startswith("http"):
        raw = f"https://www.youtube.com/{raw.lstrip('/')}" if not raw.startswith("@") else f"https://www.youtube.com/{raw}"
    return raw


async def fetch_channel_metadata(channel_url: str) -> dict:
    """Scrapes a channel's public "About" page for name/description/
    subscriber count/channel id, then pulls recent video titles from the
    channel's public RSS feed. Works for /@handle, /channel/UC..., and
    /c/CustomName URLs without needing a YouTube Data API key."""
    url = _normalize_channel_url(channel_url)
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
            "Couldn't find that channel. Double-check the link (e.g. "
            "https://www.youtube.com/@handle) and try again."
        )

    return {
        "channel_id": channel_id,
        "channel_name": (channel_name or "").replace(" - YouTube", "").strip() or None,
        "description": (description or "").strip() or None,
        "subscriber_count": subscriber_count,
        "recent_video_titles": [v["title"] for v in recent_videos],
        "recent_videos": recent_videos,  # richer data: views, rating, published date
    }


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
