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
Never say coordinates out loud. If nothing needs pointing at, don't call the tool.

Some tasks need several clicks (for example opening a menu, then choosing an item). \
For those, give ONLY the next step, and call point_at with more_steps set to true. \
When the user clicks it, you will automatically get a new screenshot and can show the following step. \
When you point at the final step, or a single pointer is enough, set more_steps to false. \
If you are told the task is finished, say so in one short sentence and do not point."""

LEVELS = {
    "beginner": "new to computers and software, so explain simply and avoid jargon",
    "comfortable": "comfortable with computers, so skip the very basics",
    "expert": "an advanced user, so be brief and skip the basics",
}
STYLES = {
    "short": "short answers",
    "detailed": "a bit more step-by-step explanation when it helps",
}


def profile_text(profile) -> str:
    """Turn the profile from the desktop window into a short note for the model."""
    if not isinstance(profile, dict):
        return ""

    def clean(v, n=120) -> str:
        return " ".join(str(v).split())[:n]  # one line, capped length

    lines = []
    if profile.get("role"):
        lines.append(f"- What they do: {clean(profile['role'], 80)}")
    goals = profile.get("goals")
    if isinstance(goals, list) and goals:
        lines.append("- They want help with: " + ", ".join(clean(g, 60) for g in goals[:6]))
    if profile.get("tools"):
        lines.append(f"- Tools they use most: {clean(profile['tools'], 160)}")
    if profile.get("level") in LEVELS:
        lines.append(f"- They are {LEVELS[profile['level']]}")
    if profile.get("style") in STYLES:
        lines.append(f"- They prefer {STYLES[profile['style']]}")
    if not lines:
        return ""
    return (
        "\n\nWhat you know about the user. Use it to choose examples and the right level, "
        "and do not recite it back:\n" + "\n".join(lines)
    )
SENT_END = re.compile(r"(?<=[.!?])\s+")


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


def _image_format(data: bytes) -> str:
    return "png" if data[:4] == b"\x89PNG" else "jpeg"


def _split_sentences(text: str, flush: bool):
    parts = SENT_END.split(text)
    done, rest = (parts, "") if flush else (parts[:-1], parts[-1])
    return [p.strip() for p in done if p.strip()], rest



def make_agent(points: SimpleQueue, extra: str = "") -> Agent:
    # A fresh agent per turn keeps users from sharing history on the server.
    # The tool is created inside this function so it can drop pointer targets
    # into this turn's own queue.

    @tool
    def point_at(x: float, y: float, label: str, more_steps: bool = False) -> str:
        """Move the on-screen pointer to a spot on the user's screen.

        Args:
            x: Horizontal center of the target as a fraction of the screenshot width (0 is the left edge, 1 is the right edge).
            y: Vertical center of the target as a fraction of the screenshot height (0 is the top edge, 1 is the bottom edge).
            label: Short name of what is being pointed at, for example "File menu".
            more_steps: True when this click is only one step of a longer task and you want to see the screen after the user clicks it, so you can show the next step. False for a single answer or for the last step.
        """
        points.put({"x": _clamp(x), "y": _clamp(y), "label": label, "wait": bool(more_steps)})
        extra = " You will get a new screenshot after the user clicks it." if more_steps else ""
        return f"The pointer is now on {label}.{extra}"

    return Agent(model=model, system_prompt=SYSTEM + extra, tools=[point_at], callback_handler=None)


async def stream_answer(question: str, screenshot: bytes, profile=None):
    
    
    """Async generator yielding ("say", sentence) and ("point", {x, y, label})."""
    content = []
    if screenshot:
        content.append({"image": {"format": _image_format(screenshot), "source": {"bytes": screenshot}}})
    content.append({"text": question})

    points: SimpleQueue = SimpleQueue()
    
    agent = make_agent(points, profile_text(profile))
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