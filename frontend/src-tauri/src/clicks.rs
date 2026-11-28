use device_query::{DeviceQuery, DeviceState};
use std::{thread, time::Duration};
use tauri::{AppHandle, Emitter};

use crate::{net, state};

const WAIT_LIMIT: Duration = Duration::from_secs(90);

pub fn start(app: AppHandle) {
    thread::spawn(move || {
        // created inside the thread because it can't be moved between threads
        let device = DeviceState::new();
        let mut was_down = false;
        loop {
            let m = device.get_mouse();
            let down = m.button_pressed.get(1).copied().unwrap_or(false); // index 1 = left button
            if down && !was_down {
                on_click(&app, m.coords.0, m.coords.1);
            }
            was_down = down;
            thread::sleep(Duration::from_millis(10));
        }
    });
}

fn on_click(app: &AppHandle, x: i32, y: i32) {
    let Some(w) = state::take_wait() else { return };
    if w.since.elapsed() > WAIT_LIMIT {
        return;
    }
    let fx = x as f64 / w.sw as f64;
    let fy = y as f64 / w.sh as f64;
    state::bump(); // the click supersedes whatever the old answer was still saying
    println!("step clicked: {} at ({fx:.2}, {fy:.2})", w.label);
    crate::player::clear(); // cut off Iris if she was still talking
    crate::player::blip();
    let _ = app.emit("step-clicked", ());
    net::send_followup(app.clone(), w.label, fx, fy);
}