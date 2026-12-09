import asyncio
import os
import queue
import threading
from contextlib import ExitStack

from cartesia import Cartesia
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("CARTESIA_API_KEY", "")
VOICE = os.getenv("CARTESIA_VOICE_ID", "6ccbfb76-1fc6-48f7-b71d-91ac6298247b")
MODEL = os.getenv("TTS_MODEL", "sonic-latest")
RATE = 24000
OUTPUT = {"container": "raw", "encoding": "pcm_s16le", "sample_rate": RATE}  # 16-bit mono

# Jobs are (text, event loop, output queue, attempt). One worker thread runs them in order
# over a single open WebSocket, and pushes audio chunks into each job's asyncio queue.
_jobs: "queue.Queue[tuple]" = queue.Queue()
_started = False
_start_lock = threading.Lock()
_client: Cartesia | None = None


def _get_client() -> Cartesia:
    global _client
    if _client is None:
        _client = Cartesia(api_key=API_KEY)
    return _client


def _emit(loop: asyncio.AbstractEventLoop, out: asyncio.Queue, item) -> None:
    loop.call_soon_threadsafe(out.put_nowait, item)


def _run(ws, text: str, loop, out, state: dict) -> None:
    ctx = ws.context(model_id=MODEL, voice=VOICE, output_format=OUTPUT, language="en")
    ctx.push(text)
    ctx.no_more_inputs()
    carry = b""  # keep every chunk an even number of bytes (16-bit samples)
    for response in ctx.receive():
        if response.type == "chunk" and response.audio:
            data = carry + response.audio
            if len(data) % 2:
                carry, data = data[-1:], data[:-1]
            else:
                carry = b""
            if data:
                state["sent"] = True
                _emit(loop, out, data)


def _worker() -> None:
    stack = ExitStack()
    ws = None
    retry = None
    while True:
        text, loop, out, attempt = retry or _jobs.get()
        retry = None
        state = {"sent": False}
        try:
            if ws is None:
                ws = stack.enter_context(_get_client().tts.websocket_connect())
            _run(ws, text, loop, out, state)
            _emit(loop, out, None)  # this sentence is finished
        except Exception as e:
            try:
                stack.close()  # drop the connection; the next job opens a fresh one
            except Exception:
                pass
            stack, ws = ExitStack(), None
            if not state["sent"] and attempt == 0:
                retry = (text, loop, out, 1)  # nothing was sent yet, so try once more
            else:
                _emit(loop, out, RuntimeError(f"Cartesia TTS failed: {e}"))


def _ensure_started() -> None:
    global _started
    with _start_lock:
        if not _started:
            threading.Thread(target=_worker, daemon=True, name="cartesia-tts").start()
            _started = True


def stream(text: str) -> asyncio.Queue:
    """Start speaking `text`. Returns a queue that yields audio chunks (bytes), then None when finished,
    or an Exception if it failed. Sentences are spoken in the order stream() is called."""
    out: asyncio.Queue = asyncio.Queue()
    if not API_KEY:
        out.put_nowait(RuntimeError("CARTESIA_API_KEY is not set in backend/.env"))
        return out
    _ensure_started()
    _jobs.put((text.strip(), asyncio.get_running_loop(), out, 0))
    return out


async def synthesize(text: str) -> tuple[bytes, int]:
    """The whole sentence at once (for the filler and error clips)."""
    out = stream(text)
    parts: list[bytes] = []
    while True:
        item = await out.get()
        if item is None:
            break
        if isinstance(item, Exception):
            raise item
        parts.append(item)
    return b"".join(parts), RATE