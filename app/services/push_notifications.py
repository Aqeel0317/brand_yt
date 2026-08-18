"""Push notification sending via Firebase Cloud Messaging (FCM).

Uses the modern HTTP v1 API when a Firebase service account JSON is
configured, and falls back to the legacy server key otherwise. If neither
credential is present, sends are logged (so local dev keeps working)
instead of raising.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx
from google.auth.transport.requests import Request
from google.oauth2 import service_account

from app.core.config import get_settings

logger = logging.getLogger("push_notifications")
settings = get_settings()

_FCM_LEGACY_URL = "https://fcm.googleapis.com/fcm/send"
_FCM_V1_BASE = "https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
_SCOPES = ["https://www.googleapis.com/auth/firebase.messaging"]

_service_credentials: service_account.Credentials | None = None
_service_account_project_id: str | None = None
_credentials_lock = asyncio.Lock()


class PushSendError(Exception):
    pass


async def send_push(token: str, title: str, body: str, data: dict | None = None) -> bool:
    """Sends a single push notification. Returns True if sent (or skipped
    because push isn't configured), False on a hard failure."""
    if settings.FCM_SERVICE_ACCOUNT_JSON:
        return await _send_v1(token, title, body, data)
    if settings.FCM_SERVER_KEY:
        return await _send_legacy(token, title, body, data)
    logger.info("FCM not configured — would send push: %s / %s", title, body)
    return True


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


def _serialize_data(data: dict | None) -> dict[str, str]:
    if not data:
        return {}
    return {str(k): str(v) for k, v in data.items()}


async def _send_legacy(token: str, title: str, body: str, data: dict | None) -> bool:
    payload = {
        "to": token,
        "notification": {"title": title, "body": body},
        "data": _serialize_data(data),
        "priority": "high",
    }
    headers = {
        "Authorization": f"key={settings.FCM_SERVER_KEY}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(_FCM_LEGACY_URL, json=payload, headers=headers)
            resp.raise_for_status()
            result = resp.json()
            if result.get("failure", 0) > 0:
                logger.warning("Legacy FCM failure for token %s...: %s", token[:12], result)
                return False
            return True
    except httpx.HTTPError as exc:
        logger.error("Legacy FCM push failed: %s", exc)
        return False


async def _send_v1(token: str, title: str, body: str, data: dict | None) -> bool:
    access_token = await _get_access_token()
    project_id = settings.FCM_PROJECT_ID or _service_account_project_id
    if not access_token or not project_id:
        logger.error("FCM v1 misconfigured — missing access token or project id")
        return False

    payload: dict[str, Any] = {
        "message": {
            "token": token,
            "notification": {"title": title, "body": body},
            "data": _serialize_data(data),
        }
    }
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    url = _FCM_V1_BASE.format(project_id=project_id)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            return True
    except httpx.HTTPError as exc:
        logger.error("FCM v1 push failed: %s", exc)
        return False


async def _get_access_token() -> str | None:
    creds = _load_credentials()
    if not creds:
        return None

    async with _credentials_lock:
        if creds.valid and creds.token:
            return creds.token

        def _refresh() -> str | None:
            request = Request()
            creds.refresh(request)
            return creds.token

        return await asyncio.to_thread(_refresh)


def _load_credentials() -> service_account.Credentials | None:
    global _service_credentials, _service_account_project_id
    if _service_credentials is not None:
        return _service_credentials
    if not settings.FCM_SERVICE_ACCOUNT_JSON:
        return None
    try:
        info = json.loads(settings.FCM_SERVICE_ACCOUNT_JSON)
    except json.JSONDecodeError:
        logger.error("Invalid FCM_SERVICE_ACCOUNT_JSON — not valid JSON")
        return None

    try:
        _service_credentials = service_account.Credentials.from_service_account_info(info, scopes=_SCOPES)
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("Failed to load FCM service account credentials: %s", exc)
        _service_credentials = None
        return None

    _service_account_project_id = info.get("project_id")
    return _service_credentials
