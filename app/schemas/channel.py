import datetime as dt

from pydantic import BaseModel, Field


class ChannelCreateRequest(BaseModel):
    channel_url: str = Field(min_length=3, max_length=500)


class ChannelOut(BaseModel):
    id: int
    channel_url: str
    channel_id: str | None
    channel_name: str | None
    description: str | None
    niche: str | None
    subscriber_count: str | None
    recent_video_titles: list[str]
    recent_videos: list[dict]
    analytics: dict
    analysis: dict
    created_at: dt.datetime

    class Config:
        from_attributes = True
