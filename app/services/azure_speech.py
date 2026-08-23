"""Azure AI Speech integration — the Jarvis voice layer.

Two things live here:

1. `mint_speech_token()` — Azure Speech's browser SDK (for continuous,
   low-latency mic streaming + wake-word-style listening) needs a
   short-lived (10 min) auth token, never the raw subscription key. We
   mint that token server-side so `AZURE_SPEECH_KEY` never reaches the
   browser bundle, and hand the frontend only the token + region.

2. `synthesize_speech()` — server-side Neural TTS over the REST endpoint.
   Takes text, returns MP3 bytes. Used when we want a full "Jarvis talks
   back" response without shipping the key to the client at all (simplest
   path; the SDK-token flow above is only needed if/when we move to
   client-side continuous recognition for a true wake-word experience).

Both are plain `httpx` REST calls — no native Azure Speech SDK dependency
required, which keeps the backend container light.
"""
from __future__ import annotations

import httpx

from app.core.config import get_settings

settings = get_settings()


class AzureSpeechError(RuntimeError):
    pass


def _require_configured() -> None:
    if not settings.AZURE_SPEECH_KEY or not settings.AZURE_SPEECH_REGION:
        raise AzureSpeechError(
            "Azure Speech is not configured — set AZURE_SPEECH_KEY and "
            "AZURE_SPEECH_REGION in the backend environment."
        )


async def mint_speech_token() -> dict:
    """Returns a short-lived (10 minute) auth token for the Azure Speech
    SDK, plus the region/voice/language the frontend should use with it.
    """
    _require_configured()
    url = f"https://{settings.AZURE_SPEECH_REGION}.api.cognitive.microsoft.com/sts/v1.0/issueToken"
    headers = {"Ocp-Apim-Subscription-Key": settings.AZURE_SPEECH_KEY}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, headers=headers)
            resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise AzureSpeechError(f"Azure Speech token mint failed: {exc.response.status_code}") from exc
    except httpx.HTTPError as exc:
        raise AzureSpeechError(f"Azure Speech token mint failed: {exc}") from exc

    return {
        "token": resp.text,
        "region": settings.AZURE_SPEECH_REGION,
        "voice": settings.AZURE_SPEECH_VOICE,
        "language": settings.AZURE_SPEECH_LANGUAGE,
        "expiresInSeconds": 600,
    }


def _escape_ssml(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


async def synthesize_speech(
    text: str,
    voice: str | None = None,
    language: str | None = None,
    style: str | None = None,
) -> bytes:
    """Neural TTS via REST. Returns audio/mpeg (MP3) bytes ready to stream
    straight back to the browser's <audio> element."""
    _require_configured()
    if not text or not text.strip():
        raise AzureSpeechError("No text provided to synthesize.")

    voice = voice or settings.AZURE_SPEECH_VOICE
    language = language or settings.AZURE_SPEECH_LANGUAGE
    safe_text = _escape_ssml(text.strip()[:3000])  # guard against runaway TTS bills

    if style:
        voice_body = (
            f'<mstts:express-as style="{style}">{safe_text}</mstts:express-as>'
        )
        xmlns_extra = ' xmlns:mstts="http://www.w3.org/2001/mstts"'
    else:
        voice_body = safe_text
        xmlns_extra = ""

    ssml = (
        f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis"{xmlns_extra} xml:lang="{language}">'
        f'<voice name="{voice}">{voice_body}</voice>'
        f"</speak>"
    )

    url = f"https://{settings.AZURE_SPEECH_REGION}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {
        "Ocp-Apim-Subscription-Key": settings.AZURE_SPEECH_KEY,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "audio-24khz-96kbitrate-mono-mp3",
        "User-Agent": "yt-growth-copilot-jarvis",
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, headers=headers, content=ssml.encode("utf-8"))
            resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise AzureSpeechError(f"Azure TTS failed: {exc.response.status_code} {exc.response.text[:200]}") from exc
    except httpx.HTTPError as exc:
        raise AzureSpeechError(f"Azure TTS failed: {exc}") from exc

    return resp.content


async def transcribe_audio(
    audio_bytes: bytes,
    content_type: str = "audio/wav",
    language: str | None = None,
) -> str:
    """Speech-to-text via Azure's short-audio REST endpoint. Simpler
    alternative to the GPT-Realtime transcription path already in
    realtime_client.py — use whichever key you have configured. Expects
    16kHz/16-bit mono WAV/OGG/WEBM for best accuracy."""
    _require_configured()
    language = language or settings.AZURE_SPEECH_LANGUAGE

    url = (
        f"https://{settings.AZURE_SPEECH_REGION}.stt.speech.microsoft.com/"
        f"speech/recognition/conversation/cognitiveservices/v1"
        f"?language={language}&format=detailed"
    )
    headers = {
        "Ocp-Apim-Subscription-Key": settings.AZURE_SPEECH_KEY,
        "Content-Type": content_type,
        "Accept": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, headers=headers, content=audio_bytes)
            resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise AzureSpeechError(f"Azure STT failed: {exc.response.status_code} {exc.response.text[:200]}") from exc
    except httpx.HTTPError as exc:
        raise AzureSpeechError(f"Azure STT failed: {exc}") from exc

    data = resp.json()
    if data.get("RecognitionStatus") != "Success":
        raise AzureSpeechError(f"Azure STT could not recognize speech: {data.get('RecognitionStatus')}")
    return data.get("DisplayText", "")
