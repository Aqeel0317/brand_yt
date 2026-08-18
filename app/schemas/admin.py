from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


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
