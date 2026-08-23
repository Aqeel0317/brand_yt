from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.schemas.jarvis import JarvisUsageGrantOut


class AdminLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=4, max_length=128)


class AdminTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    admin_email: EmailStr


class AdminUserOut(BaseModel):
    id: int
    name: str
    email: EmailStr
    created_at: datetime
    has_onboarding: bool = False

    class Config:
        from_attributes = True


class AdminUsersResponse(BaseModel):
    count: int
    users: list[AdminUserOut]


class AdminNotificationCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    body: str = Field(min_length=5, max_length=2000)
    send_push: bool = True


class AdminJarvisGrantRequest(BaseModel):
    minutes: int = Field(gt=0, le=24 * 60)
    label: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)
    expires_in_hours: int | None = Field(default=None, gt=0, le=24 * 30)


class AdminJarvisGrantResponse(JarvisUsageGrantOut):
    pass
