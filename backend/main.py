



import asyncio
import base64
import json
import logging
import time 
import llm
import stt
import tts
import random 
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from contextlib import asynccontextmanager

import hashlib
import pathlib
import wave
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("iris")



FILLERS = ["Okay.", "Got it.", "Nice.", "Alright, one moment.", "Let me look."]
_filler_audio: dict[str, tuple[bytes, int]] = {}


CACHE_DIR = pathlib.Path(__file__).parent / ".filler_cache"
ERROR_LINES = {
    "hear": "Sorry, I couldn't hear that. Please try again.",
    "catch": "Sorry, I didn't catch that. Could you say it again?",
    "think": "Sorry, I'm having trouble thinking right now. Please try again in a moment.",
    "voice": "Sorry, my voice isn't working right now.",
}

SESSION_TTL = 1800  # forget a conversation after 30 minutes idle
MAX_TURNS = 6  # how many recent exchanges Iris remembers
sessions: dict[str, dict] = {}

 
def _prune_sessions():
    now = time.time()
    for k in [k for k, v in sessions.items() if now - v["t"] > SESSION_TTL]:
        del sessions[k]
    while len(sessions) > 500:  # safety cap
        del sessions[next(iter(sessions))]


def _session(sid: str) -> dict:
    sess = sessions.setdefault(sid, {"turns": [], "t": time.time()})
    sess["t"] = time.time()
    return sess


def history_text(sess: dict) -> str:
    lines = []
    for t in sess["turns"][-MAX_TURNS:]:
        line = f'- The user said: "{t["q"]}". You answered: "{t["a"]}"'
        if t["acts"]:
            line += " (" + "; ".join(t["acts"]) + ")"
        lines.append(line)
    if not lines:
        return ""
    return (
        "Earlier in this conversation, oldest first. Use it to understand follow-ups; "
        "the screenshot shows the screen right now:\n" + "\n".join(lines)
    )

def _cache_path(text: str) -> pathlib.Path:
    # the voice and model are part of the key, so changing them regenerates the clips
    key = hashlib.md5(f"{tts.MODEL}:{tts.VOICE}:{text}".encode()).hexdigest()
    return CACHE_DIR / f"{key}.wav"


async def _filler_clip(text: str):
    if text in _filler_audio:
        return _filler_audio[text]

    path = _cache_path(text)
    if path.exists():
        with wave.open(str(path)) as w:
            clip = (w.readframes(w.getnframes()), w.getframerate())
    else:
        pcm, rate = await tts.synthesize(text)
        CACHE_DIR.mkdir(exist_ok=True)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        clip = (pcm, rate)

    _filler_audio[text] = clip
    return clip

async def warm_fillers():
    """Generate the filler clips once at startup so they're instant later."""
    for text in FILLERS + list(ERROR_LINES.values()):
        try:
            await _filler_clip(text)
        except Exception as e:
            log.error("could not prepare filler %r: %s", text, e)
            return


async def send_error_voice(ws: WebSocket, key: str):
    """Say a short error message out loud (pre-recorded and cached, so it works even when TTS is down)."""
    try:
        pcm, rate = await _filler_clip(ERROR_LINES[key])
        await send(ws, type="audio_chunk", pcm=base64.b64encode(pcm).decode(), rate=rate)
    except Exception as e:
        log.error("could not speak the error message: %s", e)

async def send_filler(ws: WebSocket):
    try:
        pcm, rate = await _filler_clip(random.choice(FILLERS))
        await send(ws, type="audio_chunk", pcm=base64.b64encode(pcm).decode(), rate=rate)
    except Exception as e:
        log.error("filler failed: %s", e)
       
@asynccontextmanager
async def lifespan(app: FastAPI):
    asyncio.create_task(warm_fillers())
    yield


app = FastAPI(lifespan=lifespan)






MAX_STEPS = 15   # safety limit for one multi-step task
TASK_TTL = 900   # forget tasks after 15 minutes
tasks: dict[str, dict] = {}


def _prune_tasks():
    now = time.time()
    for k in [k for k, v in tasks.items() if now - v["t"] > TASK_TTL]:
        del tasks[k]


def followup_question(task: dict, fu: dict) -> str:
    done = "; ".join(task["steps"]) or "none yet"
    return (
        f'The user is following your multi-step guidance. Their goal: "{task["goal"]}". '
        f"Steps already shown: {done}. "
        f'You had pointed at "{fu.get("label", "")}" and the user just clicked at about '
        f'x={float(fu.get("x", 0)):.2f}, y={float(fu.get("y", 0)):.2f} (fractions of the screen). '
        "The attached screenshot shows their screen now. "
        "If the click did not land on the right thing or the screen looks wrong, say how to fix it. "
        "If the task is finished, say so in one short sentence and do not point. "
        "Otherwise tell them only the next step and point at it."
    )


async def speak(ws: WebSocket, text: str):
    await send(ws, type="say", text=text)
    try:
        pcm, rate = await tts.synthesize(text)
        await send(ws, type="audio_chunk", pcm=base64.b64encode(pcm).decode(), rate=rate)
    except Exception as e:
        log.error("tts failed: %s", e)

@app.get("/health")
async def health():
    return {"ok": True}


async def send(ws: WebSocket, **msg):
    try:
        await ws.send_text(json.dumps(msg))
    except Exception:
        pass  # the app dropped this turn (the user clicked or asked again)

DEFAULT_QUESTION = "Look at my screen. Briefly tell me what I'm looking at and point at the most important thing."

async def run_turn(ws: WebSocket, turn: dict):
    audio = base64.b64decode(turn.get("audio", ""))
    shot = base64.b64decode(turn.get("screenshot", ""))
    task_id = str(turn.get("task_id") or "default")
    session_id = str(turn.get("session_id") or "default")
    followup = turn.get("followup")
    _prune_tasks()
    _prune_sessions()
    log.info("profile: %s", turn.get("profile"))
    log.info(
        "turn: audio=%d B, screenshot=%d B, task=%s, session=%s, followup=%s",
        len(audio), len(shot), task_id, session_id, bool(followup),
    )

    if followup:
        # the user clicked the step we pointed at: same task, fresh screenshot
        task = tasks.setdefault(task_id, {"goal": "(unknown)", "steps": [], "t": time.time()})
        if len(task["steps"]) >= MAX_STEPS:
            await speak(ws, "That's a lot of steps, so let's stop here. Ask me again if you're still stuck.")
            await send(ws, type="done")
            return
        task["t"] = time.time()
        await send_filler(ws)  # fill the silence while Kimi looks at the new screenshot
        question = followup_question(task, followup)
        memo_q = f'(clicked "{str(followup.get("label", ""))[:60]}")'
    else:
        # speech to text (a "text" field overrides it, handy for testing)
        if turn.get("text"):
            question = turn["text"]
        elif audio:
            t_stt = time.perf_counter()
            try:
                question = await stt.transcribe(audio)
            except Exception as e:
                log.exception("stt failed")
                await send(ws, type="error", message=f"speech-to-text failed: {e}")
                await send_error_voice(ws, "hear")
                await send(ws, type="done")
                return
            log.info("stt took %.2fs: %r", time.perf_counter() - t_stt, question)
        else:
            question = DEFAULT_QUESTION

        await send(ws, type="transcript", text=question)
        if not question:
            await send(ws, type="say", text=ERROR_LINES["catch"])
            await send_error_voice(ws, "catch")
            await send(ws, type="done")
            return
        task = {"goal": question, "steps": [], "t": time.time()}
        tasks[task_id] = task
        memo_q = question

    sess = _session(session_id)
    history = history_text(sess)

    # Kimi streams sentences; each one goes straight to text-to-speech.
    # Pointers and drawings travel through the SAME ordered queue as the audio,
    # so they always arrive after the sentence that came before them.
    t0 = time.perf_counter()
    speech: asyncio.Queue = asyncio.Queue()
    tts_failed = False

    async def speaker():
        nonlocal tts_failed
        first = True
        while True:
            item = await speech.get()
            if item is None:
                break
            kind, payload = item
            if kind == "audio":
                chunks = payload  # a queue of audio chunks for one sentence
                new = True  # marks the first chunk of the sentence
                while True:
                    item = await chunks.get()
                    if item is None:
                        break
                    if isinstance(item, Exception):
                        log.error("tts failed: %s", item)
                        tts_failed = True
                        await send(ws, type="error", message=f"text-to-speech failed: {item}")
                        break
                    if first:
                        log.info("first audio after %.2fs", time.perf_counter() - t0)
                        first = False
                    await send(ws, type="audio_chunk", pcm=base64.b64encode(item).decode(), rate=tts.RATE, new=new)
                    new = False
            else:  # "event": a pointer or a drawing
                await send(ws, **payload)


    speaker_task = asyncio.create_task(speaker())
    said: list[str] = []
    acts: list[str] = []
    failed = False
    try:
        async for kind, data in llm.stream_answer(question, shot, turn.get("profile"), history):
            if kind == "say":
                log.info("say: %s", data)
                said.append(data)
                await send(ws, type="say", text=data)
                speech.put_nowait(("audio", tts.stream(data)))
            elif kind == "point":
                log.info("point: %s", data)
                acts.append(f'you pointed at "{data["label"]}"')
                if data.get("wait"):
                    task["steps"].append(data["label"])
                speech.put_nowait(("event", {"type": "point", **data}))
            else:
                log.info("draw: %s", data)
                if data.get("op") != "clear":
                    acts.append(f'you drew a {data["op"]}')
                speech.put_nowait(("event", {"type": "draw", **data}))
    except asyncio.CancelledError:
        speaker_task.cancel()
        raise
    except Exception as e:
        failed = True
        log.exception("llm failed")
        await send(ws, type="error", message=str(e))

    speech.put_nowait(None)
    await speaker_task

    if failed:
        await send_error_voice(ws, "think")
    elif tts_failed:
        await send_error_voice(ws, "voice")
    else:
        # remember this exchange for follow-up questions
        sess["turns"].append({"q": memo_q[:300], "a": " ".join(said)[:400], "acts": acts[:6]})
        sess["turns"] = sess["turns"][-MAX_TURNS:]

    log.info("turn finished in %.2fs", time.perf_counter() - t0)
    await send(ws, type="done")




@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    log.info("client connected")
    running: set[asyncio.Task] = set()
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await send(ws, type="error", message="invalid JSON")
                continue

            if msg.get("type") == "turn":
                t = asyncio.create_task(run_turn(ws, msg))
                running.add(t)
                t.add_done_callback(running.discard)
            else:
                await send(ws, type="error", message=f"unknown type: {msg.get('type')}")
    except WebSocketDisconnect:
        log.info("client disconnected")
        for t in list(running):
            t.cancel()  # stop spending Kimi and voice calls on an answer nobody will hear