import asyncio
import base64
import json
import sys

import websockets


async def main():
    question = sys.argv[1] if len(sys.argv) > 1 else "What is on my screen?"
    shot = open("/tmp/iris-shot.png", "rb").read()  # saved by the app when you hold Alt+Z
    async with websockets.connect("ws://127.0.0.1:8000/ws", max_size=None) as ws:
        await ws.send(json.dumps({
            "type": "turn",
            "text": question,
            "audio": "",
            "screenshot": base64.b64encode(shot).decode(),
            "screen": {"w": 1920, "h": 1080},
        }))
        while True:
            msg = json.loads(await ws.recv())
            print(msg)
            if msg["type"] == "done":
                break


asyncio.run(main())