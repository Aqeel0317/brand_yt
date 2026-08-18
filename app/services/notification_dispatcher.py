"""Single place responsible for choosing the correct transport for a
DeviceToken. Later, wiring in Redis or another queue simply requires
swapping the implementation here without touching the route logic."""
from __future__ import annotations

from typing import Any

from app.db.models import DeviceToken
from app.services.expo_push import send_expo_push
from app.services.push_notifications import send_push


async def deliver_to_device(token: DeviceToken, title: str, body: str, data: dict[str, Any] | None = None) -> bool:
    provider = (token.delivery_provider or "fcm").lower()
    if provider == "fcm" and token.platform == "web" and token.token.startswith("web-"):
        provider = "web_local"
    if provider == "expo":
        return await send_expo_push(token.token, title, body, data)
    if provider in {"web", "web_local"}:
        # Web demo tokens do not have a real push provider yet; treat as success
        # so the UX can surface the notification feed without errors.
        return True
    return await send_push(token.token, title, body, data)
*** End File