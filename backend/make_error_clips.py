import asyncio
import pathlib
import wave

import tts

CLIPS = {
    "offline": "Sorry, I can't reach my server right now. Please check your internet connection.",
    "error": "Sorry, something went wrong. Please try again.",
}


async def main():
    out = pathlib.Path(__file__).parent.parent / "frontend" / "src-tauri" / "assets"
    out.mkdir(parents=True, exist_ok=True)
    for name, text in CLIPS.items():
        pcm, rate = await tts.synthesize(text)
        path = out / f"{name}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        print("wrote", path)


asyncio.run(main())