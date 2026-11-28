use base64::{engine::general_purpose::STANDARD as B64, Engine};
use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager};
use tokio_tungstenite::{connect_async, tungstenite::Message};

const SERVER: &str = "ws://127.0.0.1:8000/ws";
const AUDIO_PATH: &str = "/tmp/iris-audio.wav";
const SHOT_PATH: &str = "/tmp/iris-shot.png";

type Res<T> = Result<T, Box<dyn std::error::Error + Send + Sync>>;

pub fn send_turn(app: AppHandle) {
    tauri::async_runtime::spawn(async move {
        if let Err(e) = run(&app).await {
            println!("net error: {e}");
        }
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

async fn run(app: &AppHandle) -> Res<()> {
    let audio = std::fs::read(AUDIO_PATH)?;
    let (jpeg, sw, sh) = tauri::async_runtime::spawn_blocking(prepare_screenshot).await??;
    println!("uploading: audio {} B, screenshot {} B", audio.len(), jpeg.len());

    let (ws, _) = connect_async(SERVER).await?;
    let (mut tx, mut rx) = ws.split();

    let turn = json!({
        "type": "turn",
        "audio": B64.encode(&audio),
        "screenshot": B64.encode(&jpeg),
        "screen": { "w": sw, "h": sh },
    });
    tx.send(Message::Text(turn.to_string().into())).await?;

    while let Some(msg) = rx.next().await {
        let Message::Text(text) = msg? else { continue };
        let v: Value = serde_json::from_str(text.as_str())?;

        match v["type"].as_str() {

            Some("audio_chunk") => {
                let rate = v["rate"].as_u64().unwrap_or(24000) as u32;
                if let Some(b64) = v["pcm"].as_str() {
                    if let Ok(bytes) = B64.decode(b64) {
                        crate::player::push(&bytes, rate);
                    }
                }
            }
            Some("point") => {
                let fx = v["x"].as_f64().unwrap_or(0.5);
                let fy = v["y"].as_f64().unwrap_or(0.5);
                let label = v["label"].as_str().unwrap_or("");

                // fraction of screen -> physical screen px -> overlay window px
                let win = app.get_webview_window("main").ok_or("no main window")?;
                let pos = win.outer_position()?;
                let scale = win.scale_factor()?;
                let x = (fx * sw as f64 - pos.x as f64) / scale;
                let y = (fy * sh as f64 - pos.y as f64) / scale;

                let _ = app.emit("point", json!({ "x": x, "y": y, "label": label }));
            }


            
            Some("transcript") => println!("transcript: {}", v["text"]),
            Some("audio_chunk") => {
                let rate = v["rate"].as_u64().unwrap_or(24000) as u32;
                if let Some(b64) = v["pcm"].as_str() {
                    if let Ok(bytes) = B64.decode(b64) {
                        crate::player::push(&bytes, rate);
                    }
                }
            }
            Some("done") => break,
            Some("error") => println!("server error: {}", v["message"]),
            _ => {}
        }
    }
    Ok(())
}