"""Utility helpers for managing Jarvis usage time allocations.

Tracks per-user grants (free trial + admin top-ups) and exposes helpers to
reserve/consume time whenever the voice assistant hits Azure Speech/OpenAI.
"""
from __future__ import annotations

import datetime as dt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import JarvisUsageGrant, JarvisUsageLedger, utcnow

FREE_TRIAL_SECONDS = 3600  # 1 hour
TRIAL_LABEL = "Free 1 hour Jarvis pass"


class JarvisQuotaError(RuntimeError):
    """Raised when a user tries to use Jarvis without remaining time."""


def _active_grants_stmt(user_id: int) -> select:
    now = utcnow()
    return (
        select(JarvisUsageGrant)
        .where(JarvisUsageGrant.user_id == user_id)
        .where((JarvisUsageGrant.expires_at.is_(None)) | (JarvisUsageGrant.expires_at > now))
        .order_by(JarvisUsageGrant.created_at.asc(), JarvisUsageGrant.id.asc())
    )


def ensure_trial_grant(db: Session, user_id: int) -> JarvisUsageGrant:
    """Makes sure every user gets a one-time free hour."""
    exists_stmt = select(JarvisUsageGrant.id).where(JarvisUsageGrant.user_id == user_id).limit(1)
    if db.execute(exists_stmt).first():
        return db.execute(_active_grants_stmt(user_id)).scalars().first()

    grant = JarvisUsageGrant(
        user_id=user_id,
        label=TRIAL_LABEL,
        source="trial",
        seconds_granted=FREE_TRIAL_SECONDS,
        created_by_admin=False,
    )
    db.add(grant)
    db.commit()
    db.refresh(grant)
    return grant


def get_active_grants(db: Session, user_id: int) -> list[JarvisUsageGrant]:
    return list(db.execute(_active_grants_stmt(user_id)).scalars())


def get_remaining_seconds(db: Session, user_id: int) -> int:
    return sum(max(grant.seconds_granted - grant.seconds_used, 0) for grant in get_active_grants(db, user_id))


def has_available_seconds(db: Session, user_id: int, seconds: int) -> bool:
    if seconds <= 0:
        return True
    return get_remaining_seconds(db, user_id) >= seconds


def grant_seconds(
    db: Session,
    user_id: int,
    seconds: int,
    *,
    label: str,
    source: str = "admin",
    note: str | None = None,
    expires_at: dt.datetime | None = None,
    created_by_admin: bool = True,
) -> JarvisUsageGrant:
    if seconds <= 0:
        raise ValueError("seconds must be positive")
    grant = JarvisUsageGrant(
        user_id=user_id,
        label=label,
        source=source,
        note=note,
        seconds_granted=seconds,
        created_by_admin=created_by_admin,
        expires_at=expires_at,
    )
    db.add(grant)
    db.commit()
    db.refresh(grant)
    return grant


def consume_seconds(db: Session, user_id: int, seconds: int, *, reason: str) -> int:
    if seconds <= 0:
        return get_remaining_seconds(db, user_id)

    remaining = seconds
    now = utcnow()
    grants = get_active_grants(db, user_id)
    if not grants:
        raise JarvisQuotaError("No active Jarvis grants.")

    for grant in grants:
        available = max(grant.seconds_granted - grant.seconds_used, 0)
        if available <= 0:
            continue
        chunk = min(available, remaining)
        grant.seconds_used += chunk
        grant.last_consumed_at = now
        db.add(
            JarvisUsageLedger(
                grant_id=grant.id,
                user_id=user_id,
                seconds=chunk,
                reason=reason,
            )
        )
        remaining -= chunk
        if remaining == 0:
            break

    if remaining > 0:
        raise JarvisQuotaError("Jarvis quota exhausted.")

    db.commit()
    return get_remaining_seconds(db, user_id)


*** End File