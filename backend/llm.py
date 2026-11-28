import re
from queue import SimpleQueue

from dotenv import load_dotenv
from strands import Agent, tool

import model_config

load_dotenv()

model = model_config._model()

SYSTEM = """You are Iris, a friendly guide that lives on the user's screen. \
You are given a screenshot of their screen and what they said.

Your reply is spoken aloud, so:
- Use plain spoken sentences. No markdown, no lists, no emoji.
- Keep it short: one to three sentences.

When the user needs to look at, find, or click something on their screen, \
use the point_at tool to move the on-screen pointer to it. \
First say your short answer out loud, then call point_at. \
After the tool returns, do not repeat yourself: add something only if the user needs another step. \
You may call point_at more than once when there are several targets. \
Never say coordinates out loud. If nothing needs pointing at, don't call the tool."""

SENT_END = re.compile(r"(?<=[.!?])\s+")


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


def _image_format(data: bytes) -> str:
    return "png" if data[:4] == b"\x89PNG" else "jpeg"


def _split_sentences(text: str, flush: bool):
    parts = SENT_END.split(text)
    done, rest = (parts, "") if flush else (parts[:-1], parts[-1])
    return [p.strip() for p in done if p.strip()], rest


def make_agent(points: SimpleQueue) -> Agent:
    # A fresh agent per turn keeps users from sharing history on the server.
    # The tool is created inside this function so it can drop pointer targets
    # into this turn's own queue.

    @tool
    def point_at(x: float, y: float, label: str) -> str:
        """Move the on-screen pointer to a spot on the user's screen.

        Args:
            x: Horizontal center of the target as a fraction of the screenshot width (0 is the left edge, 1 is the right edge).
            y: Vertical center of the target as a fraction of the screenshot height (0 is the top edge, 1 is the bottom edge).
            label: Short name of what is being pointed at, for example "File menu".
        """
        points.put({"x": _clamp(x), "y": _clamp(y), "label": label})
        return f"The pointer is now on {label}."

    return Agent(model=model, system_prompt=SYSTEM, tools=[point_at], callback_handler=None)


async def stream_answer(question: str, screenshot: bytes):
    """Async generator yielding ("say", sentence) and ("point", {x, y, label})."""
    content = []
    if screenshot:
        content.append({"image": {"format": _image_format(screenshot), "source": {"bytes": screenshot}}})
    content.append({"text": question})

    points: SimpleQueue = SimpleQueue()
    agent = make_agent(points)
    buf = ""

    async for event in agent.stream_async(content):
        chunk = event.get("data")  # only text chunks have "data"
        if chunk:
            buf += chunk
            done, buf = _split_sentences(buf, flush=False)
            for s in done:
                yield ("say", s)

        # The model called point_at: speak whatever it said before it, then send the pointer
        if not points.empty():
            done, buf = _split_sentences(buf, flush=True)
            for s in done:
                yield ("say", s)
            while not points.empty():
                yield ("point", points.get())

    done, _ = _split_sentences(buf, flush=True)
    for s in done:
        yield ("say", s)
    while not points.empty():
        yield ("point", points.get())