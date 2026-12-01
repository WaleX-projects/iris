import { lazy, Suspense } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import "@fontsource-variable/inter";
import "./tokens.css";
import { watchTheme } from "./theme";

watchTheme();

// loaded lazily so each window only gets its own CSS
const Overlay = lazy(() => import("./Overlay"));
const Desktop = lazy(() => import("./desktop/Desktop"));

const label = getCurrentWindow().label;

export default function App() {
  return <Suspense fallback={null}>{label === "app" ? <Desktop /> : <Overlay />}</Suspense>;
}