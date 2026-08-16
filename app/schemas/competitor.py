import datetime as dt

from pydantic import BaseModel, Field


class CompetitorCreateRequest(BaseModel):
    channel_url: str = Field(min_length=3, max_length=500)  # the user's own channel this is tracked against
    competitor_channel_url: str = Field(min_length=3, max_length=500)


class CompetitorOut(BaseModel):
    id: int
    channel_id: int
    competitor_channel_url: str
    competitor_channel_id: str | None
    competitor_name: str | None
    subscriber_count: str | None
    analytics: dict
    benchmark: dict
    created_at: dt.datetime
    updated_at: dt.datetime

    class Config:
        from_attributes = True
