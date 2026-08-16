"""Push notification sending via Firebase Cloud Messaging (FCM).

Works for both Android and iOS (APNs via FCM) and web push, so one code
path covers all platforms. Requires FCM_SERVER_KEY (legacy HTTP API) or,
preferably, a Firebase service account for the v1 API — this uses the
simpler legacy key for now; swap in the v1 API + OAuth if you need richer
delivery receipts.

If FCM_SERVER_KEY isn't configured, sends are logged and skipped instead
of failing, so local dev / no-push deployments still work.
"""
import logging

import httpx

from app.core.config import get_settings

logger = logging.getLogger("push_notifications")
settings = get_settings()

_FCM_URL = "https://fcm.googleapis.com/fcm/send"


class PushSendError(Exception):
    pass


async def send_push(token: str, title: str, body: str, data: dict | None = None) -> bool:
    """Sends a single push notification. Returns True if sent (or skipped
    because push isn't configured), False on a hard failure."""
    if not settings.FCM_SERVER_KEY:
        logger.info("FCM not configured — would send push: %s / %s", title, body)
        return True

    payload = {
        "to": token,
        "notification": {"title": title, "body": body},
        "data": data or {},
        "priority": "high",
    }
    headers = {
        "Authorization": f"key={settings.FCM_SERVER_KEY}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(_FCM_URL, json=payload, headers=headers)
            resp.raise_for_status()
            result = resp.json()
            if result.get("failure", 0) > 0:
                logger.warning("FCM reported failure for token %s...: %s", token[:12], result)
                return False
            return True
    except httpx.HTTPError as exc:
        logger.error("Push send failed: %s", exc)
        return False


def build_upload_reminder(video_title: str, posting_time: str) -> tuple[str, str]:
    return (
        "Time to post 🎬",
        f"\"{video_title}\" is scheduled for {posting_time}. Don't break your streak!",
    )


def build_missed_day_nudge(video_title: str) -> tuple[str, str]:
    return (
        "You missed a day",
        f"\"{video_title}\" wasn't uploaded on schedule. Tap to reschedule or tell us why.",
    )
