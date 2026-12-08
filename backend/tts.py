import io
import os
import wave

import httpx
from dotenv import load_dotenv

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY_TTS", "")
MODEL = os.getenv("TTS_MODEL", "canopylabs/orpheus-v1-english")
VOICE = os.getenv("TTS_VOICE", "hannah")  # English voices: autumn, diana, hannah, austin, daniel, troy
URL = "https://api.groq.com/openai/v1/audio/speech"
MAX_CHARS = 190  # keep each request short

_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=30)
    return _client


def _chunks(text: str) -> list[str]:
    """Split long text at spaces so each request stays short."""
    text = text.strip()
    out = []
    while len(text) > MAX_CHARS:
        cut = max(text.rfind(", ", 0, MAX_CHARS), text.rfind(" ", 0, MAX_CHARS))
        if cut <= 0:
            cut = MAX_CHARS
        out.append(text[:cut].strip())
        text = text[cut:].strip(" ,")
    if text:
        out.append(text)
    return out


def _wav_to_pcm(data: bytes) -> tuple[bytes, int]:
    """Unwrap a WAV file into raw 16-bit mono PCM plus its sample rate."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            if w.getsampwidth() != 2 or w.getnchannels() != 1:
                raise ValueError("expected 16-bit mono audio")
            return w.readframes(w.getnframes()), w.getframerate()
    except (wave.Error, EOFError):
        return data[44:], 24000  # unusual header: assume a plain 44-byte one


async def _groq(text: str) -> bytes:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not set in backend/.env")
    r = await _get_client().post(
        URL,
        headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
        json={"model": MODEL, "voice": VOICE, "input": text, "response_format": "wav"},
    )
    if r.status_code != 200:
        raise RuntimeError(f"Groq TTS {r.status_code}: {r.text[:300]}")
    return r.content


async def synthesize(text: str) -> tuple[bytes, int]:
    """Text in, (raw 16-bit mono PCM, sample rate) out.
    To switch to ElevenLabs later, only this function has to change."""
    pcm_parts = []
    rate = 24000
    for piece in _chunks(text):
        pcm, rate = _wav_to_pcm(await _groq(piece))
        pcm_parts.append(pcm)
    return b"".join(pcm_parts), rate