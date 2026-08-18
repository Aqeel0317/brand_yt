from datetime import datetime

from pydantic import BaseModel, Field


class DeviceTokenRegisterRequest(BaseModel):
    token: str = Field(min_length=10, max_length=512)
    platform: str = Field(default="web", pattern="^(ios|android|web)$")
    delivery_provider: str = Field(default="fcm", pattern="^(fcm|expo|web|web_local)$")
    reminders_enabled: bool = True
    reminder_lead_minutes: int = Field(default=60, ge=0, le=1440)


class DeviceTokenUnregisterRequest(BaseModel):
    token: str = Field(min_length=10, max_length=512)


class DeviceTokenOut(BaseModel):
    id: int
    token: str
    platform: str
    delivery_provider: str
    reminders_enabled: bool
    reminder_lead_minutes: int

    class Config:
        from_attributes = True


class ReminderPreferenceUpdateRequest(BaseModel):
    reminders_enabled: bool | None = None
    reminder_lead_minutes: int | None = Field(default=None, ge=0, le=1440)


class UserNotificationOut(BaseModel):
    id: int
    title: str
    body: str
    created_at: datetime
    read_at: datetime | None

    class Config:
        from_attributes = True
