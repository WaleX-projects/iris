import { useEffect, useRef } from "react";
import { listen } from "@tauri-apps/api/event";
import "./App.css";

const REST_ANGLE = -35; // degrees, the tilt when the buddy is idle
const OFFSET = { x: 22, y: 22 }; // how far it sits from your real cursor
const ROTATE = false; // set to true to turn the rotate/stretch effect back on

export default function App() {
  const buddy = useRef<HTMLDivElement>(null);
  const target = useRef({ x: 0, y: 0 });
  const holdUntil = useRef(0); // while now < this, a pointer target overrides the cursor
  useEffect(() => {
    const unlisten = listen<{ x: number; y: number }>("cursor", (e) => {
  if (Date.now() < holdUntil.current) return;
  target.current = { x: e.payload.x + OFFSET.x, y: e.payload.y + OFFSET.y };
});
    const u1 = listen("talk-start", () => {
      console.log("talk-start");
      buddy.current?.classList.add("listening");
    });
    const u2 = listen("talk-stop", () => {
      console.log("talk-stop");
      buddy.current?.classList.remove("listening");
    });
const u3 = listen<{ x: number; y: number; label: string }>("point", (e) => {
  holdUntil.current = Date.now() + 4000; // stay on the target for 4s
  target.current = { x: e.payload.x, y: e.payload.y };
});
    // Spring state
    const pos = { x: 0, y: 0 };
    const vel = { x: 0, y: 0 };
    let angle = REST_ANGLE;
    let raf = 0;

    const tick = () => {
      const stiffness = 0.22;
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
      unlisten.then((f) => f());
      u1.then((f) => f());
      u2.then((f) => f());
      u3.then((f) => f());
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
    </div>
  );
}