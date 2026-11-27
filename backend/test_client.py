import asyncio
import base64
import json

import websockets


async def main():
    async with websockets.connect("ws://127.0.0.1:8000/ws") as ws:
        await ws.send(json.dumps({
            "type": "turn",
            "audio": base64.b64encode(b"fake-audio").decode(),
            "screenshot": base64.b64encode(b"fake-image").decode(),
            "screen": {"w": 1920, "h": 1080},
        }))
        while True:
            msg = json.loads(await ws.recv())
            print(msg)
            if msg["type"] == "done":
                break


asyncio.run(main())