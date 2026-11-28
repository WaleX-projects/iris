mod audio;
mod net;
mod player;

use std::{thread, time::Duration};
use tauri::{Emitter, Manager};

use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};

static HELD: AtomicBool = AtomicBool::new(false);
static GEN: AtomicU64 = AtomicU64::new(0);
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
            player::init();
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
                    //println!("cursor {x} {y}");
                    let _ = window.emit("cursor", CursorPos { x, y });
                }
                thread::sleep(Duration::from_millis(16));
            });
            let shortcut = Shortcut::new(Some(Modifiers::ALT), Code::KeyZ);
            let check = shortcut.clone();

            app.handle().plugin(
                tauri_plugin_global_shortcut::Builder::new()
                    .with_handler(move |app, sc, event| {
                        if sc != &check {
                            return;
                        }
                        match event.state() {
                        ShortcutState::Pressed => {
                            GEN.fetch_add(1, Ordering::SeqCst); // cancels any pending "release"
                            if HELD.swap(true, Ordering::SeqCst) {
                                return; // already holding, this is just auto-repeat
                            }
                            let _ = app.emit("talk-start", ());
                            player::clear(); // pressing the key interrupts Iris
                            let app2 = app.clone();
                            audio::start("/tmp/iris-audio.wav", move || net::send_turn(app2));


                            std::thread::spawn(|| {
                                if let Ok(monitors) = xcap::Monitor::all() {
                                    let m = monitors
                                        .iter()
                                        .find(|m| m.is_primary().unwrap_or(false))
                                        .or(monitors.first());
                                    if let Some(m) = m {
                                        if let Ok(img) = m.capture_image() {
                                            let _ = img.save("/tmp/iris-shot.png");
                                            println!("screenshot saved");
                                        }
                                    }
                                }
                            });
                        }
                        ShortcutState::Released => {
                            let g = GEN.load(Ordering::SeqCst);
                            let app = app.clone();
                            std::thread::spawn(move || {
                                std::thread::sleep(std::time::Duration::from_millis(150));
                                // only a real release if no new press came in during the wait
                                if GEN.load(Ordering::SeqCst) == g {
                                    HELD.store(false, Ordering::SeqCst);
                                    audio::stop();
                                    let _ = app.emit("talk-stop", ());
                                }
                            });
                        }
                    }
                    })
                    .build(),
            )?;

            

            match app.global_shortcut().register(shortcut) {
    Ok(_) => println!("hotkey registered: Alt+Z"),
    Err(e) => println!("hotkey FAILED: {e}"),
}

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}