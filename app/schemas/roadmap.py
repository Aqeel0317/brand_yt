import datetime as dt
from typing import Literal

from pydantic import BaseModel


class RoadmapGenerateRequest(BaseModel):
    channel_id: int
    # Optional overrides — if omitted, pulled from the user's onboarding profile.
    focus_note: str | None = None


class RoadmapBriefQuestion(BaseModel):
    key: str
    question: str
    helper: str
    type: Literal["select", "text"]
    options: list[str] | None = None


class RoadmapBriefQuestionList(BaseModel):
    questions: list[RoadmapBriefQuestion]


class RoadmapBriefGenerateRequest(BaseModel):
    channel_id: int
    answers: dict[str, str]


class VideoIdeaOut(BaseModel):
    id: int
    day_index: int
    day_label: str
    video_type: str
    title: str
    description: str
    thumbnail_prompt: str
    caption: str
    hashtags: list[str]
    posting_time: str
    trending_topic_used: str | None
    is_uploaded: bool = False
    uploaded_at: dt.datetime | None = None
    script: str | None = None
    script_generated_at: dt.datetime | None = None

    class Config:
        from_attributes = True


class RoadmapOut(BaseModel):
    id: int
    channel_id: int
    week_start: dt.datetime
    week_end: dt.datetime
    trending_topics: list[str]
    summary: str | None
    created_at: dt.datetime
    video_ideas: list[VideoIdeaOut]

    class Config:
        from_attributes = True


class VideoIdeaUploadRequest(BaseModel):
    is_uploaded: bool = True


class JustifyMissedDayRequest(BaseModel):
    reason: str


class JustifyMissedDayResponse(BaseModel):
    roadmap: RoadmapOut
    message: str


class LessonProgressOut(BaseModel):
    lesson_id: str
    completed: bool
    completed_at: dt.datetime | None = None

    class Config:
        from_attributes = True


class LessonProgressUpdateRequest(BaseModel):
    lesson_id: str
    completed: bool = True


class LessonVideoEntry(BaseModel):
    title: str
    watch_url: str
    video_id: str | None = None
    channel_title: str | None = None
    description: str | None = None
    duration: str | None = None
    published_at: str | None = None
    thumbnail_url: str | None = None


class LessonVideoRecommendationsOut(BaseModel):
    fetched_for_date: dt.date
    need_tags: list[str]
    videos_by_tag: dict[str, list[LessonVideoEntry]]
    refreshed_at: dt.datetime
