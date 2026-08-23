from datetime import datetime

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: str
    content: str


class TtsRequest(BaseModel):
    text: str = Field(..., max_length=3000)
    voice: str | None = None
    language: str | None = None
    style: str | None = None


class SpeechTranscriptionResponse(BaseModel):
    text: str


# ── Atlas voice assistant ───────────────────────────────────────────────
# Server-owned brain: the frontend sends the raw utterance + a small
# snapshot of what's on screen (active channel stats, roadmap status,
# lesson progress), and gets back a validated action plan. The system
# prompt and the model's JSON parsing both live server-side (see
# app/services/jarvis_agent.py) rather than in the browser bundle.

class JarvisChannelSnapshot(BaseModel):
    channelName: str | None = None
    niche: str | None = None
    subscriberCount: str | None = None
    avgViews: float | None = None
    uploadCadence: str | None = None
    daysSinceLastUpload: int | None = None
    viewTrend: str | None = None


class JarvisRoadmapSnapshot(BaseModel):
    hasRoadmap: bool = False
    weekSummary: str | None = None
    totalIdeas: int = 0
    uploadedCount: int = 0
    missedCount: int = 0
    ideaTitles: list[str] = Field(default_factory=list)


class JarvisContext(BaseModel):
    hasChannel: bool = False
    channel: JarvisChannelSnapshot | None = None
    roadmap: JarvisRoadmapSnapshot | None = None
    lessonPlanComplete: bool = False
    unreadNotifications: int = 0
    competitorCount: int = 0


class JarvisChatRequest(BaseModel):
    message: str = Field(..., max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    context: JarvisContext


class JarvisChatResponse(BaseModel):
    reply: str
    actions: list[str] = Field(default_factory=list)
    insights: list[str] = Field(default_factory=list)
    degraded: bool = False
    focus_module: str | None = None
    remaining_seconds: int | None = None


class JarvisUsageGrantOut(BaseModel):
    id: int
    label: str
    source: str
    note: str | None = None
    seconds_granted: int
    seconds_used: int
    remaining_seconds: int
    created_by_admin: bool
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class JarvisQuotaStatus(BaseModel):
    remaining_seconds: int
    total_seconds: int
    grants: list[JarvisUsageGrantOut]


class JarvisSpeechTokenResponse(BaseModel):
    token: str
    region: str
    voice: str | None = None
    language: str | None = None
    expiresInSeconds: int
    remaining_seconds: int
