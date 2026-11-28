import os
import re

from botocore.config import Config
from dotenv import load_dotenv
from strands import Agent
from strands.models import BedrockModel
import model_config 
load_dotenv()

model = model_config._model()



SYSTEM = """You are Iris, a friendly guide that lives on the user's screen. \
You are given a screenshot of their screen and what they said.

Your reply is spoken aloud, so:
- Use plain spoken sentences. No markdown, no lists, no emoji.
- Keep it short: one to three sentences.

When the user needs to look at or click something, include exactly one tag like
<point x="0.42" y="0.31" label="File menu"/>
x and y are the CENTER of the target as fractions of the screenshot: \
(0,0) is the top-left corner and (1,1) is the bottom-right corner.
Put the tag right before the sentence that refers to it. Never mention the tag.
If nothing needs pointing at, leave it out."""

TAG = re.compile(r'<point\s+x="(\d*\.?\d+)"\s+y="(\d*\.?\d+)"\s+label="([^"]*)"\s*/>')
SENT_END = re.compile(r"(?<=[.!?])\s+")


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


def _image_format(data: bytes) -> str:
    return "png" if data[:4] == b"\x89PNG" else "jpeg"


def _split_sentences(text: str, flush: bool):
    parts = SENT_END.split(text)
    done, rest = (parts, "") if flush else (parts[:-1], parts[-1])
    return [p.strip() for p in done if p.strip()], rest


def _parse(buf: str, final: bool):
    """Turn streamed text into ("say", sentence) and ("point", {...}) events.
    Returns (events, leftover text that isn't complete yet)."""
    events = []
    while True:
        m = TAG.search(buf)
        if m:
            done, _ = _split_sentences(buf[: m.start()], flush=True)
            events += [("say", s) for s in done]
            events.append(
                ("point", {"x": _clamp(float(m.group(1))), "y": _clamp(float(m.group(2))), "label": m.group(3)})
            )
            buf = buf[m.end():]
            continue

        lt = buf.find("<")
        if lt != -1 and not final:
            # might be the start of a tag that hasn't finished streaming: hold it back
            done, rest = _split_sentences(buf[:lt], flush=False)
            events += [("say", s) for s in done]
            return events, rest + buf[lt:]
        if lt != -1 and final:
            buf = buf[:lt]  # drop a broken half tag

        done, rest = _split_sentences(buf, flush=final)
        events += [("say", s) for s in done]
        return events, rest


def make_agent() -> Agent:
    # A fresh agent per turn keeps users from sharing history on the server.
    # Later, add tools here: tools=[my_tool]
    
    return Agent(model=model, system_prompt=SYSTEM, 
    #tools=[],
     callback_handler=None)


async def stream_answer(question: str, screenshot: bytes):
    """Async generator yielding ("say", sentence) and ("point", {x, y, label})."""
    content = []
    if screenshot:
        content.append({"image": {"format": _image_format(screenshot), "source": {"bytes": screenshot}}})
    content.append({"text": question})

    agent = make_agent()
    buf = ""
    async for event in agent.stream_async(content):
        chunk = event.get("data")  # only text chunks have "data"; reasoning and other events are skipped
        if not chunk:
            continue
        buf += chunk
        events, buf = _parse(buf, final=False)
        for ev in events:
            yield ev

    events, _ = _parse(buf, final=True)
    for ev in events:
        yield ev