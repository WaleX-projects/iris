import { useEffect, useRef } from "react";
import { listen } from "@tauri-apps/api/event";
import "./Overlay.css";

const REST_ANGLE = -35; // degrees, the tilt when the buddy is idle
const OFFSET = { x: 22, y: 22 }; // how far it sits from your real cursor
const ROTATE = false; // set to true to turn the rotate/stretch effect back on
const HOLD_MS = 10000; // how long it stays on a pointed target before returning
const RETURN_MS = 700; // how long the faster "fly back" lasts after the hold
const STIFFNESS = 0.22; // normal follow speed
const RETURN_STIFFNESS = 0.3; // follow speed while flying back to the cursor
const WAIT_MS = 90000; // how long to wait for you to click a multi-step target
const THINK_MS = 10000; // how long to show "thinking…" after you click


export default function App() {
  const buddy = useRef<HTMLDivElement>(null);
  const label = useRef<HTMLDivElement>(null);
  const target = useRef({ x: 0, y: 0 });
  const holdUntil = useRef(0); // while now < this, a pointer target overrides the cursor
  const returnUntil = useRef(0); // while now < this, fly back to the cursor faster
  const labelTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {



        // follow the accent color picked in the desktop window
    const applyAccent = () => {
      try {
        const s = JSON.parse(localStorage.getItem("iris.settings") || "{}");
        if (s.accent) document.documentElement.style.setProperty("--accent", s.accent);
      } catch {
        /* ignore */
      }
    };
    applyAccent();
    window.addEventListener("storage", applyAccent);
    const unlisten = listen<{ x: number; y: number }>("cursor", (e) => {
      if (Date.now() < holdUntil.current) return;
      target.current = { x: e.payload.x + OFFSET.x, y: e.payload.y + OFFSET.y };
    });

  
  
   



    const clearHold = () => {
      holdUntil.current = 0;
      if (labelTimer.current) clearTimeout(labelTimer.current);
      buddy.current?.classList.remove("pointing", "waiting");
    };

    const release = (ms: number) => {
      if (labelTimer.current) clearTimeout(labelTimer.current);
      labelTimer.current = setTimeout(() => {
        buddy.current?.classList.remove("pointing", "waiting");
        returnUntil.current = Date.now() + RETURN_MS;
      }, ms);
    };


    const u1 = listen("talk-start", () => {
      buddy.current?.classList.add("listening");
      buddy.current?.classList.remove("thinking");
      clearHold(); // a new question cancels any step we were waiting on
    });

      const u2 = listen("talk-stop", () => {
  buddy.current?.classList.remove("listening");
  buddy.current?.classList.add("thinking"); // waiting for the answer
});

    const u3 = listen<{ x: number; y: number; label: string; wait?: boolean }>("point", (e) => {
      const wait = e.payload.wait === true;
      const ms = wait ? WAIT_MS : HOLD_MS;
      holdUntil.current = Date.now() + ms;
      target.current = { x: e.payload.x, y: e.payload.y };

      if (label.current) label.current.textContent = e.payload.label;
      buddy.current?.classList.toggle("flip", e.payload.x > window.innerWidth - 200);
      buddy.current?.classList.toggle("waiting", wait);
      buddy.current?.classList.add("pointing");
      release(ms);
    });

    const u4 = listen("step-clicked", () => {
      // you clicked the step: show "thinking…" until the next one arrives
      if (label.current) label.current.textContent = "thinking…";
      buddy.current?.classList.add("thinking");
      buddy.current?.classList.remove("waiting");
      holdUntil.current = Date.now() + THINK_MS;
      release(THINK_MS);
    });

    const u5 = listen("thinking-end", () => {
  buddy.current?.classList.remove("thinking");
});


    
    // Spring state
    const pos = { x: 0, y: 0 };
    const vel = { x: 0, y: 0 };
    let angle = REST_ANGLE;
    let raf = 0;

    const tick = () => {
      const stiffness = Date.now() < returnUntil.current ? RETURN_STIFFNESS : STIFFNESS;
      const damping = 0.68;
      vel.x = (vel.x + (target.current.x - pos.x) * stiffness) * damping;
      vel.y = (vel.y + (target.current.y - pos.y) * stiffness) * damping;
      pos.x += vel.x;
      pos.y += vel.y;

      let transform = `translate(${pos.x}px, ${pos.y}px)`;

      if (ROTATE) {
        const speed = Math.hypot(vel.x, vel.y);
        let goal = REST_ANGLE;
        if (speed > 1.2) {
          goal = (Math.atan2(vel.y, vel.x) * 180) / Math.PI + 90;
        }
        const diff = ((goal - angle + 540) % 360) - 180;
        angle += diff * 0.18;
        const stretch = 1 + Math.min(speed / 60, 0.25);
        transform += ` rotate(${angle}deg) scale(1, ${stretch})`;
      }

      const el = buddy.current;
      if (el) el.style.transform = transform;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf);
      if (labelTimer.current) clearTimeout(labelTimer.current);
      unlisten.then((f) => f());
      u1.then((f) => f());
      u2.then((f) => f());
      u3.then((f) => f());
      u4.then((f) => f());
      u5.then((f) => f());
    };
  }, []);

  return (
    <div ref={buddy} className="buddy">
      <svg width="18" height="18" viewBox="0 0 26 26">
        <path
          d="M13 2 L24 22 Q13 17 2 22 Z"
          fill="#3b82f6"
          stroke="#bfdbfe"
          strokeWidth="1.5"
          strokeLinejoin="round"
        />
      </svg>
      <div ref={label} className="label" />
    </div>
  );
}


