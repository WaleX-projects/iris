import { useEffect, useRef, useState, type ReactElement } from "react";
import { listen } from "@tauri-apps/api/event";
import "./Overlay.css";

const OFFSET = { x: 14, y: 14 }; // how far the dot sits from your real cursor
const HOLD_MS = 10000; // how long it stays on a single-step target before returning
const WAIT_MS = 90000; // how long it waits for you to click a multi-step target
const THINK_MS = 10000; // how long to keep "thinking…" after you click
const RETURN_MS = 700; // how long the faster "fly back" lasts
const DRAW_MS = 45000; // how long drawings stay on screen
const STIFFNESS = 0.22; // spring follow speed (Bouncy mode only)
const RETURN_STIFFNESS = 0.3; // spring speed while flying back (Bouncy mode only)
const BARS = 7; // number of waveform bars
const LEVEL_GAIN = 7; // raise if the waveform looks too flat, lower if it's always maxed

type Timer = ReturnType<typeof setTimeout> | null;
type Follow = "locked" | "smooth" | "floaty" | "bouncy";
const SMOOTHING = { locked: 1, smooth: 0.3, floaty: 0.13 }; // how much of the gap closes each frame

const ARROW = "M13 2 L24 22 Q13 17 2 22 Z"; // the original triangle

type Shape = {
  id: number;
  op: "circle" | "box" | "arrow" | "text";
  x: number;
  y: number;
  x2?: number;
  y2?: number;
  w?: number;
  h?: number;
  r?: number;
  text?: string;
};
type DrawMsg = Omit<Shape, "id" | "op"> & { op: Shape["op"] | "clear" };

/** One stroke of a shape. Each shape is drawn twice: a white underlay and a sage line on top. */
function geometry(s: Shape, cls: string): ReactElement | null {
  switch (s.op) {
    case "circle":
      return <circle className={cls} cx={s.x} cy={s.y} r={s.r ?? 30} pathLength={1} />;
    case "box":
      return <rect className={cls} x={s.x} y={s.y} width={s.w ?? 100} height={s.h ?? 40} rx={8} pathLength={1} />;
    case "arrow": {
      const x2 = s.x2 ?? s.x;
      const y2 = s.y2 ?? s.y;
      const a = Math.atan2(y2 - s.y, x2 - s.x);
      const L = 16;
      const h1 = [x2 - L * Math.cos(a - 0.45), y2 - L * Math.sin(a - 0.45)];
      const h2 = [x2 - L * Math.cos(a + 0.45), y2 - L * Math.sin(a + 0.45)];
      const d = `M${s.x} ${s.y} L${x2} ${y2} M${h1[0]} ${h1[1]} L${x2} ${y2} L${h2[0]} ${h2[1]}`;
      return <path className={cls} d={d} pathLength={1} />;
    }
    default:
      return null;
  }
}

export default function Overlay() {
  const buddy = useRef<HTMLDivElement>(null);
  const label = useRef<HTMLDivElement>(null);
  const bars = useRef<(HTMLDivElement | null)[]>([]);
  const target = useRef({ x: 0, y: 0 });
  const holdUntil = useRef(0); // while now < this, a pointer target overrides the cursor
  const returnUntil = useRef(0); // while now < this, fly back to the cursor faster
  const labelTimer = useRef<Timer>(null);
  const speakUntil = useRef(0);
  const speakTimer = useRef<Timer>(null);
  const micLevel = useRef(0);
  const follow = useRef<Follow>("smooth");
  const shapeId = useRef(0);
  const [shapes, setShapes] = useState<Shape[]>([]);

  useEffect(() => {
    // follow the cursor-motion choice saved in the desktop window
    const readFollow = () => {
      try {
        const f = JSON.parse(localStorage.getItem("iris.settings") || "{}").follow;
        if (f === "locked" || f === "smooth" || f === "floaty" || f === "bouncy") follow.current = f;
      } catch {
        /* ignore */
      }
    };
    readFollow();
    window.addEventListener("storage", readFollow);

    const cls = (name: string, on: boolean) => buddy.current?.classList.toggle(name, on);
    const flash = (name: string, ms: number) => {
      cls(name, true);
      setTimeout(() => cls(name, false), ms);
    };

    const stopSpeaking = () => {
      speakUntil.current = 0;
      if (speakTimer.current) clearTimeout(speakTimer.current);
      cls("speaking", false);
    };

    const clearHold = () => {
      holdUntil.current = 0;
      if (labelTimer.current) clearTimeout(labelTimer.current);
      cls("pointing", false);
      cls("waiting", false);
      cls("thinking", false);
    };

    const release = (ms: number) => {
      if (labelTimer.current) clearTimeout(labelTimer.current);
      labelTimer.current = setTimeout(() => {
        cls("pointing", false);
        cls("waiting", false);
        cls("thinking", false);
        returnUntil.current = Date.now() + RETURN_MS;
      }, ms);
    };

    const unlisten = listen<{ x: number; y: number }>("cursor", (e) => {
      if (Date.now() < holdUntil.current) return;
      target.current = { x: e.payload.x + OFFSET.x, y: e.payload.y + OFFSET.y };
    });

    const u1 = listen("talk-start", () => {
      clearHold(); // a new question cancels any step we were waiting on
      stopSpeaking();
      setShapes([]);
      cls("listening", true);
    });

    const u2 = listen("talk-stop", () => {
      cls("listening", false);
      cls("thinking", true); // waiting for the answer
    });

    const u3 = listen<{ x: number; y: number; label: string; wait?: boolean }>("point", (e) => {
      const wait = e.payload.wait === true;
      const ms = wait ? WAIT_MS : HOLD_MS;
      holdUntil.current = Date.now() + ms;
      target.current = { x: e.payload.x, y: e.payload.y };

      if (label.current) label.current.textContent = e.payload.label;
      cls("flip", e.payload.x > window.innerWidth - 220);
      cls("waiting", wait);
      cls("pointing", true);
      release(ms);
    });

    const u4 = listen("step-clicked", () => {
      // you clicked the step: show "thinking…" until the next one arrives
      stopSpeaking();
      setShapes([]); // the screen is about to change, so the old drawings no longer apply
      if (label.current) label.current.textContent = "thinking…";
      cls("waiting", false);
      cls("thinking", true);
      holdUntil.current = Date.now() + THINK_MS;
      release(THINK_MS);
    });

    const u5 = listen("thinking-end", () => cls("thinking", false));

    // Rust tells us how many milliseconds of audio just got queued
    const u6 = listen<number>("speaking", (e) => {
      const now = Date.now();
      speakUntil.current = Math.max(speakUntil.current, now) + e.payload;
      cls("speaking", true);
      if (speakTimer.current) clearTimeout(speakTimer.current);
      speakTimer.current = setTimeout(() => cls("speaking", false), speakUntil.current - now);
    });

    const u7 = listen<number>("mic-level", (e) => {
      micLevel.current = e.payload;
    });

    // completed: a short check mark (skipped while a pointer is still on screen)
    const u8 = listen("turn-done", () => {
      if (buddy.current?.classList.contains("pointing")) return;
      cls("thinking", false);
      flash("done", 900);
    });

    // error: a short alert mark, and everything else resets
    const u9 = listen("turn-error", () => {
      clearHold();
      stopSpeaking();
      setShapes([]);
      cls("listening", false);
      flash("error", 2500);
    });

    // drawings: circles, boxes, arrows and notes, already converted to window pixels
    const u10 = listen<DrawMsg>("draw", (e) => {
      const d = e.payload;
      if (d.op === "clear") {
        setShapes([]);
        return;
      }
      const id = ++shapeId.current;
      setShapes((s) => [...s.slice(-11), { ...d, id, op: d.op as Shape["op"] }]);
      setTimeout(() => setShapes((s) => s.filter((x) => x.id !== id)), DRAW_MS);
    });

    // Motion state
    const pos = { x: 0, y: 0 };
    const vel = { x: 0, y: 0 }; // only used by Bouncy mode
    let level = 0; // smoothed mic level for the waveform
    let raf = 0;

    const tick = () => {
      const mode = follow.current;
      const returning = Date.now() < returnUntil.current;

      if (mode === "bouncy") {
        // the original spring: overshoots and settles
        const stiffness = returning ? RETURN_STIFFNESS : STIFFNESS;
        vel.x = (vel.x + (target.current.x - pos.x) * stiffness) * 0.68;
        vel.y = (vel.y + (target.current.y - pos.y) * stiffness) * 0.68;
        pos.x += vel.x;
        pos.y += vel.y;
      } else {
        // closes a fixed share of the gap each frame: it glides in and can never overshoot
        const a = Math.min(1, SMOOTHING[mode] * (returning ? 1.5 : 1));
        pos.x += (target.current.x - pos.x) * a;
        pos.y += (target.current.y - pos.y) * a;
        vel.x = 0;
        vel.y = 0;
      }

      const el = buddy.current;
      if (el) {
        el.style.transform = `translate(${pos.x}px, ${pos.y}px)`;

        // waveform bars follow your real voice level
        if (el.classList.contains("listening")) {
          level += (Math.min(1, micLevel.current * LEVEL_GAIN) - level) * 0.35;
          const t = performance.now() / 1000;
          bars.current.forEach((b, i) => {
            if (!b) return;
            const wobble = 0.55 + 0.45 * Math.sin(t * 9 + i * 1.3);
            b.style.height = `${3 + level * 18 * wobble}px`;
          });
        } else {
          level = 0;
        }
      }

      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("storage", readFollow);
      if (labelTimer.current) clearTimeout(labelTimer.current);
      if (speakTimer.current) clearTimeout(speakTimer.current);
      unlisten.then((f) => f());
      [u1, u2, u3, u4, u5, u6, u7, u8, u9, u10].forEach((u) => u.then((f) => f()));
    };
  }, []);

  return (
    <>
      <svg className="layer" aria-hidden="true">
        {shapes
          .filter((s) => s.op !== "text")
          .map((s) => (
            <g key={s.id}>
              {geometry(s, "under")}
              {geometry(s, "over")}
            </g>
          ))}
      </svg>
      {shapes
        .filter((s) => s.op === "text")
        .map((s) => (
          <div key={s.id} className="note" style={{ left: s.x, top: s.y }}>
            {s.text}
          </div>
        ))}

      <div ref={buddy} className="buddy">
        <div className="reticle" />
        <div className="dot" />
        <div className="wave">
          {Array.from({ length: BARS }, (_, i) => (
            <div
              key={i}
              className="bar"
              ref={(el) => {
                bars.current[i] = el;
              }}
            />
          ))}
        </div>
        <svg className="arrow" width="18" height="18" viewBox="0 0 26 26">
          <path d={ARROW} fill="#fff" stroke="#fff" strokeWidth="5" strokeLinejoin="round" />
          <path d={ARROW} style={{ fill: "var(--sage)" }} stroke="#101413" strokeWidth="2.2" strokeLinejoin="round" />
        </svg>
        <div className="badge ok">
          <svg width="12" height="12" viewBox="0 0 18 18" fill="none" stroke="#101413" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
            <path d="M3.5 9.5l3.6 3.6L14.5 5.5" />
          </svg>
        </div>
        <div className="badge bad">
          <svg width="12" height="12" viewBox="0 0 18 18" fill="none" stroke="#101413" strokeWidth="2.4" strokeLinecap="round">
            <path d="M9 4v6.2M9 13.6v.1" />
          </svg>
        </div>
        <div ref={label} className="label" />
      </div>
    </>
  );
}