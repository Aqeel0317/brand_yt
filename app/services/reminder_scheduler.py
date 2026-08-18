"""Background job: scans video ideas due soon (or overdue) and sends push
reminders to each user's registered devices. Runs on a simple interval
via APScheduler, started from main.py's startup event.

This is intentionally dependency-light (no Celery/Redis) since roadmap
volumes are small per user — an in-process scheduler is enough.
"""
import datetime as dt
import logging

from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.db.models import Channel, DeviceToken, NotificationLog, Roadmap, User, VideoIdea
from app.services.notification_dispatcher import deliver_to_device
from app.services.push_notifications import build_missed_day_nudge, build_upload_reminder

logger = logging.getLogger("reminder_scheduler")


def _parse_posting_time_to_datetime(posting_time: str, week_start: dt.date) -> dt.datetime | None:
    """posting_time is a loose AI-generated string like 'Tuesday 6:00 PM'.
    Best-effort parse against the roadmap's week_start; returns None if it
    can't be confidently parsed (reminder is skipped rather than guessed)."""
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    lowered = posting_time.lower()
    day_offset = next((i for i, d in enumerate(days) if d in lowered), None)
    if day_offset is None:
        return None

    time_part = "18:00"
    for fmt_try in posting_time.split():
        if ":" in fmt_try:
            time_part = fmt_try.strip(".,")
            break

    try:
        target_date = week_start + dt.timedelta(days=day_offset)
        hour_min, meridiem = time_part, None
        if "pm" in lowered or "am" in lowered:
            meridiem = "pm" if "pm" in lowered else "am"
        hour_min = hour_min.lower().replace("am", "").replace("pm", "").strip()
        hh, _, mm = hour_min.partition(":")
        hour = int(hh)
        minute = int(mm) if mm else 0
        if meridiem == "pm" and hour != 12:
            hour += 12
        if meridiem == "am" and hour == 12:
            hour = 0
        return dt.datetime.combine(target_date, dt.time(hour=hour, minute=minute), tzinfo=dt.timezone.utc)
    except (ValueError, IndexError):
        return None


async def run_reminder_sweep() -> dict:
    """Called on a schedule. Sends 'upload_reminder' pushes for ideas due
    within their reminder_lead_minutes window, and 'missed_day_nudge'
    pushes for ideas whose posting time has passed unuploaded."""
    db: Session = SessionLocal()
    sent = 0
    try:
        now = dt.datetime.now(dt.timezone.utc)
        pending = (
            db.query(VideoIdea, Roadmap, Channel, User)
            .join(Roadmap, VideoIdea.roadmap_id == Roadmap.id)
            .join(Channel, Roadmap.channel_id == Channel.id)
            .join(User, Channel.user_id == User.id)
            .filter(VideoIdea.is_uploaded.is_(False))
            .all()
        )

        for idea, roadmap, channel, user in pending:
            target_dt = _parse_posting_time_to_datetime(idea.posting_time, roadmap.week_start.date())
            if not target_dt:
                continue

            tokens = db.query(DeviceToken).filter(
                DeviceToken.user_id == user.id, DeviceToken.reminders_enabled.is_(True)
            ).all()

            for token in tokens:
                lead = dt.timedelta(minutes=token.reminder_lead_minutes)
                already_sent = lambda kind: db.query(NotificationLog).filter(
                    NotificationLog.device_token_id == token.id,
                    NotificationLog.video_idea_id == idea.id,
                    NotificationLog.kind == kind,
                ).first()

                if target_dt - lead <= now < target_dt and not already_sent("upload_reminder"):
                    title, body = build_upload_reminder(idea.title, idea.posting_time)
                    if await deliver_to_device(token, title, body, {"video_idea_id": str(idea.id)}):
                        db.add(NotificationLog(device_token_id=token.id, video_idea_id=idea.id, kind="upload_reminder"))
                        sent += 1

                elif now >= target_dt + dt.timedelta(hours=6) and not already_sent("missed_day_nudge"):
                    title, body = build_missed_day_nudge(idea.title)
                    if await deliver_to_device(token, title, body, {"video_idea_id": str(idea.id)}):
                        db.add(NotificationLog(device_token_id=token.id, video_idea_id=idea.id, kind="missed_day_nudge"))
                        sent += 1

        db.commit()
        return {"checked": len(pending), "sent": sent}
    finally:
        db.close()
