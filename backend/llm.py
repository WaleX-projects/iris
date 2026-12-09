import re
from queue import SimpleQueue

from dotenv import load_dotenv
from strands import Agent, tool
from strands.vended_tools import make_web_fetch
import asyncio
import io

from PIL import Image, ImageDraw, ImageFont
import model_config

from strands.types.content import SystemContentBlock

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
If you are told the task is finished, say so in one short sentence and do not point.

You can also draw on the user's screen with draw_circle, draw_box, draw_arrow, write_note and clear_drawings. \
Use them when you need to highlight an item, outline a region, show how two things relate, or label something. \
Say your sentence first, then draw what you just described. \
Draw at most four shapes per answer and keep notes under eight words. \
All coordinates are fractions of the screenshot, just like point_at. \
Use point_at when a single "click here" is enough.

When a question is about a webpage and the screenshot does not show enough information to answer, \
use the web_fetch tool to get more information from the page. Use the page URL only if it is visible \
in the screenshot or the user has provided it. If you cannot determine the URL, ask the user to share it; \
do not guess. Use information from the fetched page to answer the user's question.

The screenshot has a faint magenta grid that Iris added to help you measure. \
Labels run from 0.1 to 0.9 across the top and bottom and down both sides, with a fainter line every 0.05. \
Read your coordinates from the grid: find the target's position between the lines. \
Boxes should hug the target with a little padding. Never mention the grid and never draw it.
First say the sentence that mentions the target, then call point_at right away.
"""

LEVELS = {
    "beginner": "new to computers and software, so explain simply and avoid jargon",
    "comfortable": "comfortable with computers, so skip the very basics",
    "expert": "an advanced user, so be brief and skip the basics",
}
STYLES = {
    "short": "short answers",
    "detailed": "a bit more step-by-step explanation when it helps",
}

SENT_END = re.compile(r"(?<=[.!?])\s+")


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


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(v)))


def _image_format(data: bytes) -> str:
    return "png" if data[:4] == b"\x89PNG" else "jpeg"


def _split_sentences(text: str, flush: bool):
    parts = SENT_END.split(text)
    done, rest = (parts, "") if flush else (parts[:-1], parts[-1])
    return [p.strip() for p in done if p.strip()], rest


def add_grid(jpeg: bytes) -> bytes:
    """Overlay a faint labeled grid, so the model can read coordinates off it. The user never sees it."""
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    w, h = img.size
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    try:
        font = ImageFont.load_default(size=13)
    except TypeError:  # older Pillow
        font = ImageFont.load_default()

    def label(pos, text):
        box = d.textbbox(pos, text, font=font)
        d.rectangle((box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1), fill=(255, 255, 255, 215))
        d.text(pos, text, fill=(200, 0, 120, 255), font=font)

    for i in range(1, 20):  # a line every 0.05; labeled every 0.1
        f = i / 20
        x, y = round(f * w), round(f * h)
        color = (255, 0, 160, 150 if i % 2 == 0 else 70)
        d.line([(x, 0), (x, h)], fill=color, width=1)
        d.line([(0, y), (w, y)], fill=color, width=1)
        if i % 2 == 0:
            t = f"{f:.1f}"
            label((x + 2, 2), t)
            label((x + 2, h - 18), t)
            label((2, y + 1), t)
            label((w - 28, y + 1), t)

    out = Image.alpha_composite(img.convert("RGBA"), over).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=80)
    return buf.getvalue()






def make_agent(events: SimpleQueue, extra: str = "") -> Agent:
    # A fresh agent per turn keeps users from sharing history on the server.
    # The tools are created inside this function so they can drop events
    # into this turn's own queue, in the order the model calls them.


    @tool
    def point_at(x: float, y: float, label: str, more_steps: bool = False) -> str:
        """Move the on-screen pointer to a spot on the user's screen.

        Args:
            x: Horizontal center of the target as a fraction of the screenshot width (0 is the left edge, 1 is the right edge).
            y: Vertical center of the target as a fraction of the screenshot height (0 is the top edge, 1 is the bottom edge).
            label: Short name of what is being pointed at, for example "File menu".
            more_steps: True when this click is only one step of a longer task and you want to see the screen after the user clicks it, so you can show the next step. False for a single answer or for the last step.
        """
        events.put(("point", {"x": _clamp(x), "y": _clamp(y), "label": label[:60], "wait": bool(more_steps)}))
        extra_note = " You will get a new screenshot after the user clicks it." if more_steps else ""
        return f"The pointer is now on {label}.{extra_note}"

    @tool
    def draw_circle(x: float, y: float, radius: float = 0.03) -> str:
        """Draw a circle around something on the user's screen.

        Args:
            x: Horizontal center as a fraction of the screenshot width (0 is the left edge, 1 is the right edge).
            y: Vertical center as a fraction of the screenshot height (0 is the top edge, 1 is the bottom edge).
            radius: Radius as a fraction of the screenshot width. About 0.02 for a small icon, 0.06 for a large item.
        """
        events.put(("draw", {"op": "circle", "x": _clamp(x), "y": _clamp(y), "r": _clamp(radius, 0.005, 0.3)}))
        return "Circle drawn."

    @tool
    def draw_box(center_x: float, center_y: float, width: float, height: float) -> str:
        """Draw a rectangle around a region of the user's screen.

        Args:
            center_x: Horizontal center of the box as a fraction of the screenshot width (0 is the left edge, 1 is the right edge).
            center_y: Vertical center of the box as a fraction of the screenshot height (0 is the top, 1 is the bottom).
            width: Box width as a fraction of the screenshot width.
            height: Box height as a fraction of the screenshot height.
        """
        w, h = _clamp(width, 0.01, 1), _clamp(height, 0.01, 1)
        x = _clamp(center_x - w / 2)
        y = _clamp(center_y - h / 2)
        events.put(("draw", {"op": "box", "x": x, "y": y, "w": w, "h": h}))
        return "Box drawn."

    @tool
    def draw_arrow(from_x: float, from_y: float, to_x: float, to_y: float) -> str:
        """Draw an arrow on the user's screen. The arrowhead is at the end point.

        Args:
            from_x: Start, horizontal position as a fraction of the screenshot width.
            from_y: Start, vertical position as a fraction of the screenshot height.
            to_x: End (arrowhead), horizontal position as a fraction of the screenshot width.
            to_y: End (arrowhead), vertical position as a fraction of the screenshot height.
        """
        events.put(
            ("draw", {"op": "arrow", "x": _clamp(from_x), "y": _clamp(from_y), "x2": _clamp(to_x), "y2": _clamp(to_y)})
        )
        return "Arrow drawn."

    @tool
    def write_note(x: float, y: float, text: str) -> str:
        """Write a short note on the user's screen.

        Args:
            x: Left edge of the note as a fraction of the screenshot width.
            y: Top edge of the note as a fraction of the screenshot height.
            text: The note, under eight words.
        """
        events.put(("draw", {"op": "text", "x": _clamp(x), "y": _clamp(y), "text": " ".join(text.split())[:60]}))
        return "Note written."

    @tool
    def clear_drawings() -> str:
        """Remove everything you have drawn on the user's screen."""
        events.put(("draw", {"op": "clear"}))
        return "Drawings cleared."



    system_content = [
        SystemContentBlock(
            text=f"{SYSTEM + extra}" 
        ),
        SystemContentBlock(cachePoint={"type": "default"})
    ]

    web_fetch = make_web_fetch(mode="markdown")
    return Agent(
        model=model,
        system_prompt=SYSTEM + extra,
        tools=[point_at, draw_circle, draw_box, draw_arrow, write_note, clear_drawings, web_fetch],
        callback_handler=None,
    )


async def stream_answer(question: str, screenshot: bytes, profile=None, history: str = ""):
    """Async generator yielding ("say", sentence), ("point", {...}) and ("draw", {...}) in order."""
    content = []
    if screenshot:
        try:
            gridded = await asyncio.get_running_loop().run_in_executor(None, add_grid, screenshot)
            with open("/tmp/iris-grid.jpg", "wb") as f:
                f.write(gridded)  # so you can see exactly what Kimi sees
            screenshot = gridded
        except Exception as e:
            print("grid failed, sending the plain screenshot:", e) # if the grid fails for any reason, send the plain screenshot
        content.append({"image": {"format": _image_format(screenshot), "source": {"bytes": screenshot}}})
    content.append({"text": (history + "\n\n" if history else "") + question})
    events: SimpleQueue = SimpleQueue()
    agent = make_agent(events, profile_text(profile))
    buf = ""
    muted = False  # after a multi-step pointer, ignore anything else the model says

    async for event in agent.stream_async(content):
        chunk = event.get("data")  # only text chunks have "data"
        if chunk and not muted:
            buf += chunk
            done, buf = _split_sentences(buf, flush=False)
            for s in done:
                yield ("say", s)

        # The model called a tool: speak whatever it said before it, then send the event
        if not events.empty():
            done, buf = _split_sentences(buf, flush=True)
            for s in done:
                yield ("say", s)
            while not events.empty():
                kind, data = events.get()
                yield (kind, data)
                if kind == "point" and data.get("wait"):
                    muted = True
                    buf = ""

    if not muted:
        done, _ = _split_sentences(buf, flush=True)
        for s in done:
            yield ("say", s)
    while not events.empty():
        yield events.get()