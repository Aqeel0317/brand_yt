import asyncio
import datetime as dt
import secrets

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_admin_guard
from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.database import get_db
from app.db.models import DeviceToken, JarvisUsageGrant, User, UserNotification, utcnow
from app.schemas.admin import (
    AdminJarvisGrantRequest,
    AdminJarvisGrantResponse,
    AdminLoginRequest,
    AdminNotificationCreateRequest,
    AdminTokenResponse,
    AdminUserOut,
    AdminUsersResponse,
)
from app.schemas.jarvis import JarvisUsageGrantOut
from app.schemas.notifications import UserNotificationOut
from app.services.notification_dispatcher import deliver_to_device
from app.services.jarvis_usage import grant_seconds

router = APIRouter(prefix="/api/admin", tags=["admin"])
settings = get_settings()


def _credentials_match(email: str, password: str) -> bool:
    if not settings.ADMIN_EMAIL or not settings.ADMIN_PASSWORD:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Admin credentials not configured",
        )
    email_ok = secrets.compare_digest(email.lower(), settings.ADMIN_EMAIL.lower())
    password_ok = secrets.compare_digest(password, settings.ADMIN_PASSWORD)
    return email_ok and password_ok


@router.post("/login", response_model=AdminTokenResponse)
def admin_login(body: AdminLoginRequest) -> AdminTokenResponse:
    if not _credentials_match(body.email, body.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin credentials")

    token = create_access_token(subject="admin", extra_claims={"role": "admin"})
    return AdminTokenResponse(access_token=token, admin_email=settings.ADMIN_EMAIL)


@router.get("/users", response_model=AdminUsersResponse)
def list_users(
    _: dict = Depends(get_admin_guard),
    db: Session = Depends(get_db),
) -> AdminUsersResponse:
    users = (
        db.query(User)
        .order_by(User.created_at.desc())
        .all()
    )

    payload = [
        AdminUserOut(
            id=user.id,
            name=user.name,
            email=user.email,
            created_at=user.created_at,
            has_onboarding=user.onboarding is not None,
        )
        for user in users
    ]
    return AdminUsersResponse(count=len(payload), users=payload)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    _: dict = Depends(get_admin_guard),
    db: Session = Depends(get_db),
) -> Response:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    db.delete(user)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _dispatch_admin_notification(tokens: list[DeviceToken], title: str, body: str, notification_id: int) -> None:
    if not tokens:
        return
    payload = {"type": "admin_notification", "notification_id": notification_id}
    await asyncio.gather(*(deliver_to_device(token, title, body, payload) for token in tokens))


@router.post(
    "/users/{user_id}/notifications",
    response_model=UserNotificationOut,
    status_code=status.HTTP_201_CREATED,
)
async def send_custom_notification(
    user_id: int,
    body: AdminNotificationCreateRequest,
    _: dict = Depends(get_admin_guard),
    db: Session = Depends(get_db),
) -> UserNotificationOut:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    notification = UserNotification(
        user_id=user_id,
        title=body.title.strip(),
        body=body.body.strip(),
        sent_by_admin=True,
    )
    db.add(notification)
    db.commit()
    db.refresh(notification)

    if body.send_push:
        tokens = (
            db.query(DeviceToken)
            .filter(DeviceToken.user_id == user_id, DeviceToken.reminders_enabled.is_(True))
            .all()
        )
        if tokens:
            asyncio.create_task(
                _dispatch_admin_notification(tokens, notification.title, notification.body, notification.id)
            )

    return notification


@router.get(
    "/users/{user_id}/jarvis-tokens",
    response_model=list[JarvisUsageGrantOut],
)
def list_user_jarvis_tokens(
    user_id: int,
    _: dict = Depends(get_admin_guard),
    db: Session = Depends(get_db),
) -> list[JarvisUsageGrantOut]:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    grants = (
        db.query(JarvisUsageGrant)
        .filter(JarvisUsageGrant.user_id == user_id)
        .order_by(JarvisUsageGrant.created_at.desc())
        .all()
    )
    return [JarvisUsageGrantOut.model_validate(grant) for grant in grants]


@router.post(
    "/users/{user_id}/jarvis-tokens",
    response_model=AdminJarvisGrantResponse,
    status_code=status.HTTP_201_CREATED,
)
def grant_user_jarvis_tokens(
    user_id: int,
    body: AdminJarvisGrantRequest,
    _: dict = Depends(get_admin_guard),
    db: Session = Depends(get_db),
) -> AdminJarvisGrantResponse:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    expires_at = None
    if body.expires_in_hours:
        expires_at = utcnow() + dt.timedelta(hours=body.expires_in_hours)
    label = body.label.strip() if body.label else f"Admin grant ({body.minutes}m)"
    grant = grant_seconds(
        db,
        user_id=user_id,
        seconds=body.minutes * 60,
        label=label,
        note=body.note.strip() if body.note else None,
        expires_at=expires_at,
    )
    return AdminJarvisGrantResponse.model_validate(grant)
