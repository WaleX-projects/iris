



import asyncio
import base64
import json
import logging
import time 
import llm
import stt
import tts
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("iris")

app = FastAPI()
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
    await ws.send_text(json.dumps(msg))


DEFAULT_QUESTION = "Look at my screen. Briefly tell me what I'm looking at and point at the most important thing."

async def run_turn(ws: WebSocket, turn: dict):
    audio = base64.b64decode(turn.get("audio", ""))
    shot = base64.b64decode(turn.get("screenshot", ""))
    task_id = str(turn.get("task_id") or "default")
    followup = turn.get("followup")
    _prune_tasks()
    log.info("turn: audio=%d B, screenshot=%d B, task=%s, followup=%s", len(audio), len(shot), task_id, bool(followup))

    if followup:
        # the user clicked the step we pointed at: same task, fresh screenshot
        task = tasks.setdefault(task_id, {"goal": "(unknown)", "steps": [], "t": time.time()})
        if len(task["steps"]) >= MAX_STEPS:
            await speak(ws, "That's a lot of steps, so let's stop here. Ask me again if you're still stuck.")
            await send(ws, type="done")
            return
        task["t"] = time.time()
        question = followup_question(task, followup)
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
                await send(ws, type="done")
                return
            log.info("stt took %.2fs: %r", time.perf_counter() - t_stt, question)
        else:
            question = DEFAULT_QUESTION

        await send(ws, type="transcript", text=question)
        if not question:
            await send(ws, type="say", text="Sorry, I didn't catch that.")
            await send(ws, type="done")
            return
        task = {"goal": question, "steps": [], "t": time.time()}
        tasks[task_id] = task

    # Kimi streams sentences; each one goes straight to text-to-speech
    t0 = time.perf_counter()
    speech: asyncio.Queue = asyncio.Queue()

    async def speaker():
        first = True
        while True:
            item = await speech.get()
            if item is None:
                break
            try:
                pcm, rate = await item
            except Exception as e:
                log.error("tts failed: %s", e)
                await send(ws, type="error", message=f"text-to-speech failed: {e}")
                continue
            if first:
                log.info("first audio after %.2fs", time.perf_counter() - t0)
                first = False
            await send(ws, type="audio_chunk", pcm=base64.b64encode(pcm).decode(), rate=rate)

    speaker_task = asyncio.create_task(speaker())
    try:
        async for kind, data in llm.stream_answer(question, shot):
            if kind == "say":
                log.info("say: %s", data)
                await send(ws, type="say", text=data)
                speech.put_nowait(asyncio.create_task(tts.synthesize(data)))
            else:
                log.info("point: %s", data)
                if data.get("wait"):
                    task["steps"].append(data["label"])
                await send(ws, type="point", **data)
    except Exception as e:
        log.exception("llm failed")
        await send(ws, type="error", message=str(e))

    speech.put_nowait(None)
    await speaker_task
    log.info("turn finished in %.2fs", time.perf_counter() - t0)
    await send(ws, type="done")

@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    log.info("client connected")
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await send(ws, type="error", message="invalid JSON")
                continue

            if msg.get("type") == "turn":
                # run in the background so the socket keeps listening
                asyncio.create_task(run_turn(ws, msg))
            else:
                await send(ws, type="error", message=f"unknown type: {msg.get('type')}")
    except WebSocketDisconnect:
        log.info("client disconnected")