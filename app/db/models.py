import datetime as dt

from sqlalchemy import (
    JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    onboarding: Mapped["OnboardingProfile"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    channels: Mapped[list["Channel"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["UserNotification"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    jarvis_usage_grants: Mapped[list["JarvisUsageGrant"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class OnboardingProfile(Base):
    """Stores the user's answers to the onboarding questionnaire plus the
    resulting niche/channel suggestions, so we don't have to re-run the
    quiz or re-call the AI every time the dashboard loads."""

    __tablename__ = "onboarding_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)

    answers: Mapped[dict] = mapped_column(JSON, default=dict)  # raw Q&A
    strengths: Mapped[list] = mapped_column(JSON, default=list)
    weaknesses: Mapped[list] = mapped_column(JSON, default=list)
    interests: Mapped[list] = mapped_column(JSON, default=list)

    suggested_niches: Mapped[list] = mapped_column(JSON, default=list)  # AI/rule output
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user: Mapped["User"] = relationship(back_populates="onboarding")


class Channel(Base):
    __tablename__ = "channels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    channel_url: Mapped[str] = mapped_column(String(500))
    channel_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    channel_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    niche: Mapped[str | None] = mapped_column(String(120), nullable=True)
    subscriber_count: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recent_video_titles: Mapped[list] = mapped_column(JSON, default=list)
    recent_videos: Mapped[list] = mapped_column(JSON, default=list)  # per-video views/rating/date from RSS
    analytics: Mapped[dict] = mapped_column(JSON, default=dict)  # computed view trend/cadence/best-worst
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)  # AI: niche, strengths, mistakes, ideas

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user: Mapped["User"] = relationship(back_populates="channels")
    roadmaps: Mapped[list["Roadmap"]] = relationship(
        back_populates="channel", cascade="all, delete-orphan"
    )
    lesson_progress: Mapped[list["LessonProgress"]] = relationship(
        back_populates="channel", cascade="all, delete-orphan"
    )
    lesson_video_cache: Mapped[list["LessonVideoCache"]] = relationship(
        back_populates="channel", cascade="all, delete-orphan"
    )
    missed_day_justifications: Mapped[list["MissedDayJustification"]] = relationship(
        back_populates="channel", cascade="all, delete-orphan"
    )
    competitors: Mapped[list["Competitor"]] = relationship(
        back_populates="channel", cascade="all, delete-orphan"
    )


class Roadmap(Base):
    """One generated weekly roadmap for a channel."""

    __tablename__ = "roadmaps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id"), index=True)

    week_start: Mapped[dt.date] = mapped_column(DateTime(timezone=True))
    week_end: Mapped[dt.date] = mapped_column(DateTime(timezone=True))
    trending_topics: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    channel: Mapped["Channel"] = relationship(back_populates="roadmaps")
    video_ideas: Mapped[list["VideoIdea"]] = relationship(
        back_populates="roadmap", cascade="all, delete-orphan", order_by="VideoIdea.day_index"
    )


class VideoIdea(Base):
    __tablename__ = "video_ideas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roadmap_id: Mapped[int] = mapped_column(ForeignKey("roadmaps.id"), index=True)

    day_index: Mapped[int] = mapped_column(Integer)  # 0-6 within the week
    day_label: Mapped[str] = mapped_column(String(20))  # "Monday" etc.
    video_type: Mapped[str] = mapped_column(String(10))  # "short" | "long"
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text)
    thumbnail_prompt: Mapped[str] = mapped_column(Text)
    caption: Mapped[str] = mapped_column(Text)
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    posting_time: Mapped[str] = mapped_column(String(64))
    trending_topic_used: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_uploaded: Mapped[bool] = mapped_column(Boolean, default=False)
    uploaded_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    script: Mapped[str | None] = mapped_column(Text, nullable=True)  # full script/outline, generated on demand
    script_generated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    roadmap: Mapped["Roadmap"] = relationship(back_populates="video_ideas")
    missed_day_justifications: Mapped[list["MissedDayJustification"]] = relationship(
        back_populates="video_idea", cascade="all, delete-orphan"
    )


class MissedDayJustification(Base):
    """Audit trail of why a scheduled video was missed, and how the AI
    was told to adjust the roadmap in response. Powers the dashboard's
    'you missed a day' chat flow."""

    __tablename__ = "missed_day_justifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id"), index=True)
    video_idea_id: Mapped[int] = mapped_column(ForeignKey("video_ideas.id"), index=True)

    day_label: Mapped[str] = mapped_column(String(20))
    video_title: Mapped[str] = mapped_column(String(255))
    reason: Mapped[str] = mapped_column(Text)
    resulting_roadmap_id: Mapped[int | None] = mapped_column(ForeignKey("roadmaps.id"), nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    channel: Mapped["Channel"] = relationship(back_populates="missed_day_justifications")
    video_idea: Mapped["VideoIdea"] = relationship(back_populates="missed_day_justifications")


class Competitor(Base):
    """A competitor channel the user is tracking against one of their own
    channels, so the dashboard can show side-by-side benchmarks (upload
    cadence, avg views, subscriber gap, etc.)."""

    __tablename__ = "competitors"
    __table_args__ = (
        UniqueConstraint("channel_id", "competitor_channel_url", name="uq_competitor_per_channel"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id"), index=True)  # the user's own channel

    competitor_channel_url: Mapped[str] = mapped_column(String(500))
    competitor_channel_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    competitor_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subscriber_count: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recent_videos: Mapped[list] = mapped_column(JSON, default=list)
    analytics: Mapped[dict] = mapped_column(JSON, default=dict)  # same shape as channel_analytics output

    benchmark: Mapped[dict] = mapped_column(JSON, default=dict)  # computed gap + AI takeaways vs the user's channel

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    channel: Mapped["Channel"] = relationship(back_populates="competitors")


class DeviceToken(Base):
    """A registered push-notification token (FCM/APNs) for a user's
    device, plus their reminder preferences, so a scheduled job can send
    'time to post' / 'you're about to miss a day' pushes."""

    __tablename__ = "device_tokens"
    __table_args__ = (
        UniqueConstraint("token", name="uq_device_token"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    token: Mapped[str] = mapped_column(String(512))
    platform: Mapped[str] = mapped_column(String(20), default="web")  # "ios" | "android" | "web"
    delivery_provider: Mapped[str] = mapped_column(String(30), default="fcm")  # "fcm" | "expo" | "web_local"
    delivery_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    reminder_lead_minutes: Mapped[int] = mapped_column(Integer, default=60)  # notify N mins before posting_time

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class NotificationLog(Base):
    """Audit trail of sent reminders, so we never double-send for the
    same video idea + token."""

    __tablename__ = "notification_log"
    __table_args__ = (
        UniqueConstraint("device_token_id", "video_idea_id", "kind", name="uq_notification_once"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_token_id: Mapped[int] = mapped_column(ForeignKey("device_tokens.id"), index=True)
    video_idea_id: Mapped[int] = mapped_column(ForeignKey("video_ideas.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # "upload_reminder" | "missed_day_nudge"
    sent_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserNotification(Base):
    """Custom notifications drafted by admins or the system and delivered
    to individual users. Powers the in-app inbox + push delivery."""

    __tablename__ = "user_notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    title: Mapped[str] = mapped_column(String(180))
    body: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    sent_by_admin: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    read_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="notifications")


class LessonProgress(Base):
    """Per-channel completion state for the new-channel warm-up learning
    plan, so it survives across devices instead of living only in
    localStorage."""

    __tablename__ = "lesson_progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id"), index=True)
    lesson_id: Mapped[str] = mapped_column(String(64))
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    channel: Mapped["Channel"] = relationship(back_populates="lesson_progress")


class LessonVideoCache(Base):
    """Stores the per-channel auto-curated YouTube lesson picks so we
    only hit the search APIs once per day per user."""

    __tablename__ = "lesson_video_cache"
    __table_args__ = (
        UniqueConstraint("channel_id", "fetched_for_date", name="uq_lesson_video_cache_channel_day"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id"), index=True)
    fetched_for_date: Mapped[dt.date] = mapped_column(Date, index=True)
    need_tags: Mapped[list] = mapped_column(JSON, default=list)
    videos_by_tag: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    channel: Mapped["Channel"] = relationship(back_populates="lesson_video_cache")


class JarvisUsageGrant(Base):
    """Tracks Atlas voice assistant time allocations per user."""

    __tablename__ = "jarvis_usage_grants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    label: Mapped[str] = mapped_column(String(120))
    source: Mapped[str] = mapped_column(String(30), default="trial")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    seconds_granted: Mapped[int] = mapped_column(Integer)
    seconds_used: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_by_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    last_consumed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="jarvis_usage_grants")
    ledger_entries: Mapped[list["JarvisUsageLedger"]] = relationship(
        back_populates="grant", cascade="all, delete-orphan"
    )

    @property
    def remaining_seconds(self) -> int:
        return max(0, self.seconds_granted - self.seconds_used)


class JarvisUsageLedger(Base):
    """Audit log of Atlas time consumption events."""

    __tablename__ = "jarvis_usage_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grant_id: Mapped[int] = mapped_column(ForeignKey("jarvis_usage_grants.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    seconds: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    grant: Mapped["JarvisUsageGrant"] = relationship(back_populates="ledger_entries")
