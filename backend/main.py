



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


@app.get("/health")
async def health():
    return {"ok": True}


async def send(ws: WebSocket, **msg):
    await ws.send_text(json.dumps(msg))


DEFAULT_QUESTION = "Look at my screen. Briefly tell me what I'm looking at and point at the most important thing."

async def run_turn(ws: WebSocket, turn: dict):
    audio = base64.b64decode(turn.get("audio", ""))
    shot = base64.b64decode(turn.get("screenshot", ""))
    log.info("turn: audio=%d B, screenshot=%d B", len(audio), len(shot))

    # 1. speech to text (a "text" field overrides it, handy for testing)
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

    # 2. Kimi streams sentences; each one goes straight to text-to-speech
    t0 = time.perf_counter()
    speech: asyncio.Queue = asyncio.Queue()

    async def speaker():
        """Sends audio in order while later sentences are still being synthesized."""
        first = True
        while True:
            task = await speech.get()
            if task is None:
                break
            try:
                pcm, rate = await task
            except Exception as e:
                log.error("tts failed: %s", e)
                await send(ws, type="error", message=f"text-to-speech failed: {e}")
                continue
            if first:
                log.info("first audio after %.2fs", time.perf_counter() - t0)
                first = False
            await send(ws, type="audio_chunk", pcm=base64.b64encode(pcm).decode(), rate=rate)

    speaker_task = asyncio.create_task(speaker())
    first_out = True
    try:
        async for kind, data in llm.stream_answer(question, shot):
            if first_out:
                log.info("first sentence/point after %.2fs", time.perf_counter() - t0)
                first_out = False
            if kind == "say":
                log.info("say: %s", data)
                await send(ws, type="say", text=data)
                speech.put_nowait(asyncio.create_task(tts.synthesize(data)))
            else:
                log.info("point: %s", data)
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