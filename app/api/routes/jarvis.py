import asyncio

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status

from app.api.deps import get_current_user
from app.db.models import User
from app.schemas.jarvis import JarvisChatRequest, JarvisChatResponse, SpeechTranscriptionResponse, TtsRequest
from app.services.azure_openai_client import AzureOpenAIError, azure_chat_json
from app.services.azure_speech import AzureSpeechError, synthesize_speech, transcribe_audio
from app.services.jarvis_agent import build_messages, parse_agent_reply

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


@router.post("/chat", response_model=JarvisChatResponse)
async def jarvis_chat(
    body: JarvisChatRequest,
    _user: User = Depends(get_current_user),
):
    """Jarvis brain — owns the system prompt and reply parsing server-side
    (see app/services/jarvis_agent.py). The frontend sends the raw
    utterance + a small context snapshot and gets back a validated action
    plan, never a raw model string it has to parse itself."""
    messages = build_messages(body)
    try:
        content, _prompt_tokens, _completion_tokens = await asyncio.wait_for(
            azure_chat_json(messages, temperature=0.6, max_completion_tokens=600),
            timeout=JARVIS_TIMEOUT_SECONDS,
        )
        return parse_agent_reply(content)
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
):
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
    return Response(content=audio_bytes, media_type="audio/mpeg")


@router.post("/speech/transcribe", response_model=SpeechTranscriptionResponse)
async def speech_to_text(
    file: UploadFile = File(...),
    language: str | None = None,
    _user: User = Depends(get_current_user),
):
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

    return SpeechTranscriptionResponse(text=text)
