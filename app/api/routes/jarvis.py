import asyncio

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import User
from app.schemas.jarvis import (
    JarvisChatRequest,
    JarvisChatResponse,
    JarvisQuotaStatus,
    JarvisSpeechTokenResponse,
    SpeechTranscriptionResponse,
    TtsRequest,
)
from app.services.azure_openai_client import AzureOpenAIError, azure_chat_json
from app.services.azure_speech import AzureSpeechError, mint_speech_token, synthesize_speech, transcribe_audio
from app.services.jarvis_agent import build_messages, parse_agent_reply
from app.services.jarvis_usage import (
    JarvisQuotaError,
    consume_seconds,
    ensure_trial_grant,
    get_active_grants,
    get_remaining_seconds,
    has_available_seconds,
)
from app.schemas.jarvis import JarvisUsageGrantOut

router = APIRouter(prefix="/api/jarvis", tags=["jarvis"])

MAX_AUDIO_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB

# Hard server-side ceiling so a slow/stuck Azure call can never hang a
# request indefinitely — matches the pattern used in the BrandElevate
# backend. Every call below is wrapped in asyncio.wait_for with this
# budget and returns a clean 504 instead of hanging the worker.
JARVIS_TIMEOUT_SECONDS = 30

ALLOWED_AUDIO_MIME_TYPES = {
    "audio/wav", "audio/x-wav", "audio/wave",
    "audio/webm", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/x-m4a",
}

CHAT_SECONDS_COST = 45
TTS_SECONDS_COST = 30
TRANSCRIBE_SECONDS_COST = 60
SPEECH_SDK_SECONDS_COST = 600

QUOTA_EXHAUSTED_MESSAGE = (
    "Jarvis usage time is exhausted. Please contact support or an admin to assign more tokens."
)


def _ensure_quota(db: Session, user_id: int, seconds: int) -> None:
    ensure_trial_grant(db, user_id)
    if not has_available_seconds(db, user_id, seconds):
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=QUOTA_EXHAUSTED_MESSAGE)


def _consume(db: Session, user_id: int, seconds: int, reason: str) -> int:
    try:
        return consume_seconds(db, user_id, seconds, reason=reason)
    except JarvisQuotaError as exc:  # pragma: no cover - defensive guard
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=QUOTA_EXHAUSTED_MESSAGE) from exc


@router.post("/chat", response_model=JarvisChatResponse)
async def jarvis_chat(
    body: JarvisChatRequest,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Jarvis brain — owns the system prompt and reply parsing server-side
    (see app/services/jarvis_agent.py). The frontend sends the raw
    utterance + a small context snapshot and gets back a validated action
    plan, never a raw model string it has to parse itself."""
    _ensure_quota(db, _user.id, CHAT_SECONDS_COST)
    messages = build_messages(body)
    try:
        content, _prompt_tokens, _completion_tokens = await asyncio.wait_for(
            azure_chat_json(messages, temperature=0.6, max_completion_tokens=600),
            timeout=JARVIS_TIMEOUT_SECONDS,
        )
        parsed = parse_agent_reply(content)
        remaining = _consume(db, _user.id, CHAT_SECONDS_COST, reason="chat")
        payload = parsed.model_dump()
        payload["remaining_seconds"] = remaining
        return JarvisChatResponse(**payload)
    except AzureOpenAIError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))
    except asyncio.TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Jarvis took too long to respond. Please try again.",
        )


@router.post("/speech/tts")
async def text_to_speech(
    body: TtsRequest,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _ensure_quota(db, _user.id, TTS_SECONDS_COST)
    try:
        audio_bytes = await asyncio.wait_for(
            synthesize_speech(body.text, voice=body.voice, language=body.language, style=body.style),
            timeout=JARVIS_TIMEOUT_SECONDS,
        )
    except AzureSpeechError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except asyncio.TimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Speech synthesis took too long. Please try again.",
        ) from exc
    remaining = _consume(db, _user.id, TTS_SECONDS_COST, reason="tts")
    response = Response(content=audio_bytes, media_type="audio/mpeg")
    response.headers["X-Jarvis-Seconds-Remaining"] = str(remaining)
    return response


@router.post("/speech/transcribe", response_model=SpeechTranscriptionResponse)
async def speech_to_text(
    file: UploadFile = File(...),
    language: str | None = None,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _ensure_quota(db, _user.id, TRANSCRIBE_SECONDS_COST)
    mime = file.content_type or "audio/wav"
    if mime not in ALLOWED_AUDIO_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported audio type: {mime}",
        )

    payload = await file.read()
    if len(payload) > MAX_AUDIO_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Audio upload too large (25 MB max).",
        )
    if not payload:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty audio upload.")

    try:
        text = await asyncio.wait_for(
            transcribe_audio(payload, content_type=mime, language=language),
            timeout=JARVIS_TIMEOUT_SECONDS,
        )
    except AzureSpeechError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except asyncio.TimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Transcription took too long. Please try again.",
        ) from exc
    remaining = _consume(db, _user.id, TRANSCRIBE_SECONDS_COST, reason="stt")
    return JSONResponse(
        content=SpeechTranscriptionResponse(text=text).model_dump(),
        headers={"X-Jarvis-Seconds-Remaining": str(remaining)},
    )


@router.get("/quota", response_model=JarvisQuotaStatus)
def jarvis_quota(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JarvisQuotaStatus:
    ensure_trial_grant(db, _user.id)
    grants = get_active_grants(db, _user.id)
    remaining = get_remaining_seconds(db, _user.id)
    total = sum(grant.seconds_granted for grant in grants)
    serialized = [JarvisUsageGrantOut.model_validate(grant) for grant in grants]
    return JarvisQuotaStatus(remaining_seconds=remaining, total_seconds=total, grants=serialized)


@router.post("/speech/sdk-token", response_model=JarvisSpeechTokenResponse)
async def issue_speech_sdk_token(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _ensure_quota(db, _user.id, SPEECH_SDK_SECONDS_COST)
    try:
        payload = await asyncio.wait_for(mint_speech_token(), timeout=JARVIS_TIMEOUT_SECONDS)
    except AzureSpeechError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except asyncio.TimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Speech token request timed out. Please try again.",
        ) from exc
    remaining = _consume(db, _user.id, SPEECH_SDK_SECONDS_COST, reason="speech_sdk_token")
    return JarvisSpeechTokenResponse(**payload, remaining_seconds=remaining)
