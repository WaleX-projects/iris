import os

import httpx
from dotenv import load_dotenv

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
LANGUAGE = os.getenv("STT_LANGUAGE", "en")
MODEL = os.getenv("STT_MODEL", "whisper-large-v3-turbo")
URL = "https://api.groq.com/openai/v1/audio/transcriptions"

_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=30)
    return _client


async def transcribe(wav: bytes) -> str:
    """Send a WAV recording to Groq Whisper and return the transcript ("" if nothing was heard)."""
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not set in backend/.env")

    r = await _get_client().post(
        URL,
        headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
        data={"model": MODEL, "language": LANGUAGE, "response_format": "json", "temperature": "0"},
        files={"file": ("audio.wav", wav, "audio/wav")},
    )
    r.raise_for_status()
    return (r.json().get("text") or "").strip()