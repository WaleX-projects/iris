use base64::{engine::general_purpose, Engine as _};
use image::ImageFormat;
use std::io::Cursor;
use std::time::{SystemTime, UNIX_EPOCH};
use xcap::Monitor;
use tauri::{LogicalPosition, LogicalSize, Manager, PhysicalPosition, PhysicalSize};


#[derive(serde::Serialize)]
struct CaptureResult {
    file_path: String,
    data_url: String,
    x: i32,
    y: i32,
    width: u32,
    height: u32,
}

#[tauri::command]
async fn capture_rect(
    x: f64,
    y: f64,
    width: f64,
    height: f64,
    scale_factor: f64,
) -> Result<CaptureResult, String> {
    let phys_x = (x * scale_factor).round() as i32;
    let phys_y = (y * scale_factor).round() as i32;
    let phys_w = (width * scale_factor).round() as u32;
    let phys_h = (height * scale_factor).round() as u32;

    let center_x = phys_x + (phys_w as i32 / 2);
    let center_y = phys_y + (phys_h as i32 / 2);

    let monitors = Monitor::all().map_err(|e| e.to_string())?;
    let mut selected_monitor = None;

    for m in monitors {
        let mx = m.x().map_err(|e| e.to_string())?;
        let my = m.y().map_err(|e| e.to_string())?;
        let mw = m.width().map_err(|e| e.to_string())? as i32;
        let mh = m.height().map_err(|e| e.to_string())? as i32;

        if center_x >= mx && center_x < mx + mw && center_y >= my && center_y < my + mh {
            selected_monitor = Some((m, mx, my));
            break;
        }
    }

    let (monitor, mx, my) = selected_monitor.ok_or("No monitor found at cursor coordinates")?;

    let full_img = monitor.capture_image().map_err(|e| e.to_string())?;

    let rel_x = (phys_x - mx).max(0) as u32;
    let rel_y = (phys_y - my).max(0) as u32;
    let crop_w = phys_w.min(full_img.width().saturating_sub(rel_x));
    let crop_h = phys_h.min(full_img.height().saturating_sub(rel_y));

    if crop_w == 0 || crop_h == 0 {
        return Err("Capture area is out of bounds".into());
    }

    let cropped =
        image::imageops::crop_imm(&full_img, rel_x, rel_y, crop_w, crop_h).to_image();

    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_millis();
    let filename = format!("clicky_{}.png", timestamp);
    let save_path = std::env::temp_dir().join(&filename);
    cropped.save(&save_path).map_err(|e| e.to_string())?;

    let mut buf = Cursor::new(Vec::new());
    cropped
        .write_to(&mut buf, ImageFormat::Png)
        .map_err(|e| e.to_string())?;
    let b64 = general_purpose::STANDARD.encode(buf.into_inner());

    Ok(CaptureResult {
        file_path: save_path.to_string_lossy().to_string(),
        data_url: format!("data:image/png;base64,{}", b64),
        x: phys_x,
        y: phys_y,
        width: crop_w,
        height: crop_h,
    })
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![capture_rect])
        .setup(|app| {
            if let Some(win) = app.get_webview_window("overlay") {
                if let Some(monitor) = win.current_monitor()? {
                    let pos = monitor.position();
                    let size = monitor.size();
                    let scale = monitor.scale_factor();

                    // Adjust bottom reserve (in logical pixels) to match your bottom app bar
                    let bottom_bar_logical = 48.0_f64;
                    let bottom_bar_px = (bottom_bar_logical * scale).round() as u32;

                    let target_w = size.width;
                    let target_h = size.height.saturating_sub(bottom_bar_px);

                    let _ = win.set_position(PhysicalPosition::new(pos.x, pos.y));
                    let _ = win.set_size(PhysicalSize::new(target_w, target_h));
                } else {
                    // Fallback logical size if monitor info is unavailable
                    let _ = win.set_position(LogicalPosition::new(0.0, 0.0));
                    let _ = win.set_size(LogicalSize::new(1280.0, 720.0));
                }
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}



