mod audio;
mod net;
mod player;
mod state;
mod screen;
mod clicks;
mod prefs;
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
            .invoke_handler(tauri::generate_handler![prefs::set_prefs, prefs::quit_app, net::calibrate])
            .setup(|app| {
                if let Some(w) = app.get_webview_window("app") {
                    let w2 = w.clone();
                    w.on_window_event(move |e| {
                        if let tauri::WindowEvent::CloseRequested { api, .. } = e {
                            api.prevent_close();
                            let _ = w2.hide();
                        }
                    });
                }

            let window = app.get_webview_window("main").unwrap();
            player::init();
            clicks::start(app.handle().clone());
            // Mouse clicks pass straight through to the apps underneath
            window.set_ignore_cursor_events(true)?;
            let _ = window.set_visible_on_all_workspaces(true);

            // Background thread: read the global cursor ~60 times/sec
            thread::spawn(move || {
                let mut tick: u32 = 0;
                loop {
                    if let (Ok(cursor), Ok(origin), Ok(scale)) = (
                        window.cursor_position(),
                        window.outer_position(),
                        window.scale_factor(),
                    ) {
                        let x = (cursor.x - origin.x as f64) / scale;
                        let y = (cursor.y - origin.y as f64) / scale;
                        
                        let _ = window.emit("cursor", CursorPos { x, y });

                        if audio::is_recording() {
                            let _ = window.emit("mic-level", audio::level());
                        }
                    }

                    tick += 1;
                    if tick % 60 == 0 {
                        let _ = window.set_always_on_top(true); // keep the overlay above other windows
                    }
                    thread::sleep(Duration::from_millis(16));
                }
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
                            state::new_task(); // a new question starts a new task
                            let _ = app.emit("talk-start", ());
                            player::clear(); // pressing the key interrupts Iris
                            let app2 = app.clone();
                            audio::start("/tmp/iris-audio.wav", move || net::send_turn(app2));
                            std::thread::spawn(|| match screen::capture("/tmp/iris-shot.png") {
                                Ok(_) => println!("screenshot saved"),
                                Err(e) => println!("screenshot error: {e}"),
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