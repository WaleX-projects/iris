import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";

const clickyBox = document.getElementById("clicky-box") as HTMLDivElement;
const coordsHud = document.getElementById("coords-hud") as HTMLDivElement;

let cursorX = window.innerWidth / 2;
let cursorY = window.innerHeight / 2;
let boxWidth = 280;
let boxHeight = 180;
let isCapturing = false;

function updateClickyPosition() {
  // Center Clicky around the cursor
  const left = Math.round(cursorX - boxWidth / 2);
  const top = Math.round(cursorY - boxHeight / 2);

  clickyBox.style.width = `${boxWidth}px`;
  clickyBox.style.height = `${boxHeight}px`;
  clickyBox.style.transform = `translate3d(${left}px, ${top}px, 0)`;

  coordsHud.textContent = `X: ${left} | Y: ${top} (${boxWidth}×${boxHeight})`;
}

// 1. Track cursor movement smoothly
window.addEventListener("mousemove", (e) => {
  cursorX = e.clientX;
  cursorY = e.clientY;
  updateClickyPosition();
});

// 2. Resize Clicky rectangle with mouse wheel (Shift + Wheel for width)
window.addEventListener("wheel", (e) => {
  const delta = e.deltaY < 0 ? 16 : -16;
  if (e.shiftKey) {
    boxWidth = Math.max(40, boxWidth + delta);
  } else {
    boxWidth = Math.max(40, boxWidth + delta);
    boxHeight = Math.max(40, boxHeight + delta);
  }
  updateClickyPosition();
});

// 3. Keyboard precision movement (Arrow keys) & Escape to close
window.addEventListener("keydown", async (e) => {
  const step = e.shiftKey ? 10 : 1;

  if (e.key === "ArrowUp") cursorY -= step;
  if (e.key === "ArrowDown") cursorY += step;
  if (e.key === "ArrowLeft") cursorX -= step;
  if (e.key === "ArrowRight") cursorX += step;

  if (e.key === "Escape") {
    await getCurrentWindow().close();
    return;
  }

  updateClickyPosition();
});

// 4. Left-click to capture the area inside Clicky
window.addEventListener("mousedown", async (e) => {
  if (e.button !== 0 || isCapturing) return;
  isCapturing = true;

  const left = Math.round(cursorX - boxWidth / 2);
  const top = Math.round(cursorY - boxHeight / 2);

  // Hide the Clicky border for 1 frame so it doesn't appear in the screenshot
  document.body.classList.add("capturing");
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));

  try {
    const result = await invoke<{
      file_path: string;
      data_url: string;
      x: number;
      y: number;
      width: number;
      height: number;
    }>("capture_rect", {
      x: left,
      y: top,
      width: boxWidth,
      height: boxHeight,
      scaleFactor: window.devicePixelRatio || 1,
    });

    console.log("Captured screenshot:", result.file_path, result);
  } catch (err) {
    console.error("Capture failed:", err);
  } finally {
    document.body.classList.remove("capturing");
    isCapturing = false;
  }
});

// Initial render
updateClickyPosition();