"""Expo push notification helper.

Keeps the transport logic encapsulated so the main API can fall back to
Redis or any worker later without changing route code. Right now this
makes a direct HTTPS call to Expo's push endpoint.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger("expo_push")
_EXPO_URL = "https://exp.host/--/api/v2/push/send"


class ExpoPushError(Exception):
    pass


async def send_expo_push(token: str, title: str, body: str, data: dict[str, Any] | None = None) -> bool:
    payload = {
        "to": token,
        "title": title,
        "body": body,
        "sound": "default",
        "priority": "high",
        "data": data or {},
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(_EXPO_URL, json=payload)
            resp.raise_for_status()
            result = resp.json()
            if result.get("data", {}).get("status") == "ok":
                return True
            logger.warning("Expo push rejection for %s: %s", token[:16], result)
            return False
    except httpx.HTTPError as exc:
        logger.error("Expo push send failed: %s", exc)
        return False
*** End File