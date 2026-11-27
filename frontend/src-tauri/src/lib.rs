use std::{thread, time::Duration};
use tauri::{Emitter, Manager};

#[derive(Clone, serde::Serialize)]
struct CursorPos {
    x: f64,
    y: f64,
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let window = app.get_webview_window("main").unwrap();

            // Mouse clicks pass straight through to the apps underneath
            window.set_ignore_cursor_events(true)?;

            // Background thread: read the global cursor ~60 times/sec
            thread::spawn(move || loop {
                if let (Ok(cursor), Ok(origin), Ok(scale)) = (
                    window.cursor_position(),
                    window.outer_position(),
                    window.scale_factor(),
                ) {
                    let x = (cursor.x - origin.x as f64) / scale;
                    let y = (cursor.y - origin.y as f64) / scale;
                    println!("cursor {x} {y}");
                    let _ = window.emit("cursor", CursorPos { x, y });
                }
                thread::sleep(Duration::from_millis(16));
            });

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}