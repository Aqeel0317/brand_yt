from pydantic import BaseModel, Field


class DeviceTokenRegisterRequest(BaseModel):
    token: str = Field(min_length=10, max_length=512)
    platform: str = Field(default="web", pattern="^(ios|android|web)$")
    reminders_enabled: bool = True
    reminder_lead_minutes: int = Field(default=60, ge=0, le=1440)


class DeviceTokenOut(BaseModel):
    id: int
    platform: str
    reminders_enabled: bool
    reminder_lead_minutes: int

    class Config:
        from_attributes = True


class ReminderPreferenceUpdateRequest(BaseModel):
    reminders_enabled: bool | None = None
    reminder_lead_minutes: int | None = Field(default=None, ge=0, le=1440)
