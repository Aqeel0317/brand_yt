import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import DeviceToken, User
from app.schemas.notifications import (
    DeviceTokenOut,
    DeviceTokenRegisterRequest,
    ReminderPreferenceUpdateRequest,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.post("/register-device", response_model=DeviceTokenOut, status_code=status.HTTP_201_CREATED)
def register_device(
    body: DeviceTokenRegisterRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Call this from the mobile app / PWA once it has a push token (FCM
    on Android/web, APNs-via-FCM on iOS). Upserts by token so re-registering
    on app open just refreshes ownership/prefs instead of duplicating."""
    existing = db.query(DeviceToken).filter(DeviceToken.token == body.token).first()
    if existing:
        existing.user_id = user.id
        existing.platform = body.platform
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
        reminders_enabled=body.reminders_enabled,
        reminder_lead_minutes=body.reminder_lead_minutes,
    )
    db.add(device)
    db.commit()
    db.refresh(device)
    return device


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
