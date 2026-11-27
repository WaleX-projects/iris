import asyncio
import base64
import json
import logging

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("iris")

app = FastAPI()


@app.get("/health")
async def health():
    return {"ok": True}


async def send(ws: WebSocket, **msg):
    await ws.send_text(json.dumps(msg))


async def run_turn(ws: WebSocket, turn: dict):
    """One user turn: audio + screenshot in, events out.

    Right now everything is fake. Later this is where STT, Kimi and TTS go:
      1. STT:  audio -> transcript text
      2. Kimi: transcript + screenshot -> streamed text
      3. TTS:  each finished sentence -> audio chunks
    Each stage will send its events to the app the moment it has them.
    """
    audio = base64.b64decode(turn.get("audio", ""))
    shot = base64.b64decode(turn.get("screenshot", ""))
    screen = turn.get("screen", {})
    log.info("turn: audio=%d bytes, screenshot=%d bytes, screen=%s", len(audio), len(shot), screen)

    await asyncio.sleep(0.3)
    await send(ws, type="transcript", text="(fake) how do I open the file menu?")

    await asyncio.sleep(0.5)
    # x and y are fractions of the screen (0..1), so the app can scale them
    await send(ws, type="point", x=0.42, y=0.31, label="File menu")

    await asyncio.sleep(0.3)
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