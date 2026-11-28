import asyncio
import base64
import json
import logging
import time 
import llm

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
    # speech-to-text isn't built yet: use "text" if the client sent one
    question = turn.get("text") or DEFAULT_QUESTION
    log.info("turn: audio=%d B, screenshot=%d B, question=%r", len(audio), len(shot), question)

    await send(ws, type="transcript", text=question)

    t0 = time.perf_counter()
    first = True
    try:
        async for kind, data in llm.stream_answer(question, shot):
            if first:
                log.info("first output after %.2fs", time.perf_counter() - t0)
                first = False
            if kind == "say":
                log.info("say: %s", data)
                await send(ws, type="say", text=data)
            else:
                log.info("point: %s", data)
                await send(ws, type="point", **data)
    except Exception as e:
        log.exception("llm failed")
        await send(ws, type="error", message=str(e))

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