use base64::{engine::general_purpose::STANDARD as B64, Engine};
use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use std::time::{Duration, Instant};
use tauri::{AppHandle, Emitter, Manager};
use tokio_tungstenite::{connect_async, tungstenite::Message};

use crate::state::{self, Wait};
const SERVER: &str = "ws://127.0.0.1:8000/ws";
const AUDIO_PATH: &str = "/tmp/iris-audio.wav";
const SHOT_PATH: &str = "/tmp/iris-shot.png";

/// How long after a sentence starts the pointer or drawing appears (milliseconds).
const EVENT_OFFSET_MS: u64 = 250;

type Res<T> = Result<T, Box<dyn std::error::Error + Send + Sync>>;

/// A normal voice turn: called when the recording has been saved.
pub fn send_turn(app: AppHandle) {
    tauri::async_runtime::spawn(async move {
        if let Err(e) = voice_turn(&app).await {
            println!("net error: {e}");
            let ms = crate::player::say_error(e.to_string() == "offline");
            let _ = app.emit("speaking", ms);
            let _ = app.emit("turn-error", ());
        }
        let _ = app.emit("thinking-end", ());
    });
}

pub fn send_followup(app: AppHandle, label: String, fx: f64, fy: f64) {
    tauri::async_runtime::spawn(async move {
        if let Err(e) = followup_turn(&app, label, fx, fy).await {
            println!("net error: {e}");
            let ms = crate::player::say_error(e.to_string() == "offline");
            let _ = app.emit("speaking", ms);
            let _ = app.emit("turn-error", ());
        }
        let _ = app.emit("thinking-end", ());
    });
}
/// Shrink the screenshot to max 1280px and encode as JPEG.
/// Returns (jpeg bytes, original width, original height).
fn prepare_screenshot() -> Res<(Vec<u8>, u32, u32)> {
    let img = image::open(SHOT_PATH)?;
    let (w, h) = (img.width(), img.height());
    let small = img.resize(1280, 1280, image::imageops::FilterType::Triangle);
    let rgb = image::DynamicImage::ImageRgb8(small.to_rgb8());
    let mut bytes = Vec::new();
    let enc = image::codecs::jpeg::JpegEncoder::new_with_quality(&mut bytes, 70);
    rgb.write_with_encoder(enc)?;
    Ok((bytes, w, h))
}

async fn voice_turn(app: &AppHandle) -> Res<()> {
    let tid = state::task_id();
    let audio = std::fs::read(AUDIO_PATH)?;
    let (jpeg, sw, sh) = tauri::async_runtime::spawn_blocking(prepare_screenshot).await??;
    println!("uploading: audio {} B, screenshot {} B", audio.len(), jpeg.len());

    let turn = json!({
        "type": "turn",
        "task_id": tid,
        "session_id": state::session_id(),
        "audio": B64.encode(&audio),
        "screenshot": B64.encode(&jpeg),
        "screen": { "w": sw, "h": sh },
        "profile": crate::prefs::profile(),
    });
    stream(app, turn, sw, sh, tid).await
}

async fn followup_turn(app: &AppHandle, label: String, fx: f64, fy: f64) -> Res<()> {
    let tid = state::task_id();

    // wait until the screen stops changing (menu opened, page loaded), up to 4 seconds
    tauri::async_runtime::spawn_blocking(|| crate::screen::capture_settled(SHOT_PATH, 300, 4000)).await??;
    if state::task_id() != tid {
        return Ok(()); // the user started a new question in the meantime
    }
    let (jpeg, sw, sh) = tauri::async_runtime::spawn_blocking(prepare_screenshot).await??;
    println!("follow-up: screenshot {} B", jpeg.len());

    let turn = json!({
        "type": "turn",
        "task_id": tid,
        "session_id": state::session_id(),
        "audio": "",
        "screenshot": B64.encode(&jpeg),
        "screen": { "w": sw, "h": sh },
        "followup": { "label": label, "x": fx, "y": fy },
        "profile": crate::prefs::profile(),
    });
    stream(app, turn, sw, sh, tid).await
}

/// Turn screen fractions (0..1, as the model sends them) into overlay-window pixels.
/// x, x2 and y, y2 are positions; w, h and r are sizes (r is a share of the screen width).
fn to_window(app: &AppHandle, v: &Value, sw: u32, sh: u32) -> Res<Value> {
    let win = app.get_webview_window("main").ok_or("no main window")?;
    let pos = win.outer_position()?;
    let scale = win.scale_factor()?;
    let (sw, sh) = (sw as f64, sh as f64);
    let mut out = v.clone();
    for k in ["x", "x2"] {
        if let Some(f) = v[k].as_f64() {
            out[k] = json!((f * sw - pos.x as f64) / scale);
        }
    }
    for k in ["y", "y2"] {
        if let Some(f) = v[k].as_f64() {
            out[k] = json!((f * sh - pos.y as f64) / scale);
        }
    }
    for k in ["w", "r"] {
        if let Some(f) = v[k].as_f64() {
            out[k] = json!(f * sw / scale);
        }
    }
    if let Some(f) = v["h"].as_f64() {
        out["h"] = json!(f * sh / scale);
    }
    Ok(out)
}

/// Send one turn and handle everything the server sends back.
async fn stream(app: &AppHandle, turn: Value, sw: u32, sh: u32, tid: String) -> Res<()> {
    let turn_gen = state::bump();
    
    let (ws, _) = connect_async(SERVER).await.map_err(|_| "offline")?;
    let (mut tx, mut rx) = ws.split();
    tx.send(Message::Text(turn.to_string().into())).await?;

    let mut first = true;
    let mut sent_ms: u64 = 0; // how much audio the current sentence has added so far
    while let Some(msg) = rx.next().await {
        let Message::Text(text) = msg? else { continue };
        if state::generation() != turn_gen {
            println!("dropping an outdated answer");
            break; // the user clicked or asked again: stop playing the old turn
        }
        let v: Value = serde_json::from_str(text.as_str())?;

        if first && matches!(v["type"].as_str(), Some("say") | Some("point")) {
            first = false;
            let _ = app.emit("thinking-end", ()); // Kimi produced something: stop the spinner
        }

        match v["type"].as_str() {
            Some("point") => {
                let w = to_window(app, &v, sw, sh)?;
                let label = v["label"].as_str().unwrap_or("").to_string();
                let wait = v["wait"].as_bool().unwrap_or(false);
                let payload = json!({ "x": w["x"], "y": w["y"], "label": label, "wait": wait });

                // hold the pointer back until the audio queued before it has been spoken
                let delay = crate::player::queued_ms().saturating_sub(sent_ms) + EVENT_OFFSET_MS;
                let (app2, tid2) = (app.clone(), tid.clone());
                tauri::async_runtime::spawn(async move {
                    tokio::time::sleep(Duration::from_millis(delay)).await;
                    if state::generation() != turn_gen {
                        return;
                    }
                    if wait && state::task_id() == tid2 {
                        state::set_wait(Wait { label, sw, sh, since: Instant::now() });
                    }
                    let _ = app2.emit("point", payload);
                });
            }
            Some("draw") => {
                let payload = to_window(app, &v, sw, sh)?;
                let delay = crate::player::queued_ms().saturating_sub(sent_ms) + EVENT_OFFSET_MS;
                let app2 = app.clone();
                tauri::async_runtime::spawn(async move {
                    tokio::time::sleep(Duration::from_millis(delay)).await;
                    if state::generation() != turn_gen {
                        return;
                    }
                    let _ = app2.emit("draw", payload);
                });
            }
            Some("transcript") => println!("transcript: {}", v["text"]),
            Some("say") => println!("say: {}", v["text"]),
            Some("audio_chunk") => {
                let rate = v["rate"].as_u64().unwrap_or(24000) as u32;
                if let Some(b64) = v["pcm"].as_str() {
                    if let Ok(bytes) = B64.decode(b64) {
                        let ms = (bytes.len() as f64 / 2.0 / rate as f64 * 1000.0) as u64;
                        if v["new"].as_bool().unwrap_or(false) {
                            sent_ms = 0; // a new sentence starts here
                        }
                        sent_ms += ms;
                        let _ = app.emit("speaking", ms); // drives the dot's speaking pulse
                        crate::player::push(&bytes, rate);
                    }
                }
            }
            Some("done") => {
                // show "completed" only after the voice and drawings have finished
                let delay = crate::player::queued_ms() + 400;
                let app2 = app.clone();
                tauri::async_runtime::spawn(async move {
                    tokio::time::sleep(Duration::from_millis(delay)).await;
                    if state::generation() != turn_gen {
                        return;
                    }
                    let _ = app2.emit("turn-done", ());
                });
                break;
            }
            Some("error") => {
                println!("server error: {}", v["message"]);
                let _ = app.emit("turn-error", ());
            }
            _ => {}
        }
    }
    Ok(())
}


/// Draws a test pattern (circles at known screen fractions) so you can check the alignment by eye.
#[tauri::command]
pub fn calibrate(app: AppHandle) -> Result<(), String> {
    crate::screen::capture(SHOT_PATH)?; // the same capture path a real question uses
    let (sw, sh) = image::image_dimensions(SHOT_PATH).map_err(|e| e.to_string())?;
    for fy in [0.1_f64, 0.5, 0.9] {
        for fx in [0.1_f64, 0.5, 0.9] {
            let circle = json!({ "op": "circle", "x": fx, "y": fy, "r": 0.012 });
            let note = json!({ "op": "text", "x": fx + 0.014, "y": fy - 0.035, "text": format!("{fx:.1}, {fy:.1}") });
            for shape in [circle, note] {
                let p = to_window(&app, &shape, sw, sh).map_err(|e| e.to_string())?;
                let _ = app.emit("draw", p);
            }
        }
    }
    Ok(())
}