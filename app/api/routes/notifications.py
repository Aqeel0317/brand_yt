import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import DeviceToken, User, UserNotification
from app.schemas.notifications import (
    DeviceTokenOut,
    DeviceTokenRegisterRequest,
    DeviceTokenUnregisterRequest,
    ReminderPreferenceUpdateRequest,
    UserNotificationOut,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _validate_delivery_provider(provider: str, token: str) -> None:
    lowered = provider.lower()
    if lowered == "expo" and not (
        token.startswith("ExpoPushToken[") or token.startswith("ExponentPushToken[")
    ):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid Expo push token")


@router.post("/register-device", response_model=DeviceTokenOut, status_code=status.HTTP_201_CREATED)
def register_device(
    body: DeviceTokenRegisterRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Call this from the mobile app / PWA once it has a push token (FCM
    on Android/web, APNs-via-FCM on iOS). Upserts by token so re-registering
    on app open just refreshes ownership/prefs instead of duplicating."""
    _validate_delivery_provider(body.delivery_provider, body.token)

    existing = db.query(DeviceToken).filter(DeviceToken.token == body.token).first()
    if existing:
        existing.user_id = user.id
        existing.platform = body.platform
        existing.delivery_provider = body.delivery_provider
        existing.reminders_enabled = body.reminders_enabled
        existing.reminder_lead_minutes = body.reminder_lead_minutes
        existing.last_used_at = dt.datetime.now(dt.timezone.utc)
        db.commit()
        db.refresh(existing)
        return existing

    device = DeviceToken(
        user_id=user.id,
        token=body.token,
        platform=body.platform,
        delivery_provider=body.delivery_provider,
        reminders_enabled=body.reminders_enabled,
        reminder_lead_minutes=body.reminder_lead_minutes,
    )
    db.add(device)
    db.commit()
    db.refresh(device)
    return device


@router.post("/unregister-device", status_code=status.HTTP_204_NO_CONTENT)
def unregister_device(
    body: DeviceTokenUnregisterRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    device = (
        db.query(DeviceToken)
        .filter(DeviceToken.token == body.token, DeviceToken.user_id == user.id)
        .first()
    )
    if device:
        db.delete(device)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/devices", response_model=list[DeviceTokenOut])
def list_devices(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(DeviceToken).filter(DeviceToken.user_id == user.id).all()


@router.patch("/devices/{device_id}", response_model=DeviceTokenOut)
def update_reminder_prefs(
    device_id: int,
    body: ReminderPreferenceUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    device = db.query(DeviceToken).filter(DeviceToken.id == device_id, DeviceToken.user_id == user.id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    if body.reminders_enabled is not None:
        device.reminders_enabled = body.reminders_enabled
    if body.reminder_lead_minutes is not None:
        device.reminder_lead_minutes = body.reminder_lead_minutes

    db.commit()
    db.refresh(device)
    return device


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_device(device_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    device = db.query(DeviceToken).filter(DeviceToken.id == device_id, DeviceToken.user_id == user.id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    db.delete(device)
    db.commit()


@router.get("/feed", response_model=list[UserNotificationOut])
def list_notifications(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return (
        db.query(UserNotification)
        .filter(UserNotification.user_id == user.id)
        .order_by(UserNotification.created_at.desc())
        .limit(100)
        .all()
    )


@router.post("/feed/{notification_id}/read", response_model=UserNotificationOut)
def mark_notification_read(
    notification_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserNotificationOut:
    notification = (
        db.query(UserNotification)
        .filter(UserNotification.id == notification_id, UserNotification.user_id == user.id)
        .first()
    )
    if not notification:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")

    if notification.read_at is None:
        notification.read_at = dt.datetime.now(dt.timezone.utc)
        db.commit()
        db.refresh(notification)
    return notification


@router.post("/feed/mark-all-read", status_code=status.HTTP_204_NO_CONTENT)
def mark_all_notifications_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    db.query(UserNotification).filter(
        UserNotification.user_id == user.id,
        UserNotification.read_at.is_(None),
    ).update({"read_at": dt.datetime.now(dt.timezone.utc)}, synchronize_session=False)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
