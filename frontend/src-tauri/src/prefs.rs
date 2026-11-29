use serde_json::Value;
use std::sync::Mutex;
use tauri::AppHandle;

static PREFS: Mutex<String> = Mutex::new(String::new());

/// The desktop window hands over the saved preferences (as JSON text) when it loads or changes them.
#[tauri::command]
pub fn set_prefs(json: String) {
    *PREFS.lock().unwrap() = json;
}

#[tauri::command]
pub fn quit_app(app: AppHandle) {
    app.exit(0);
}

/// The user's profile (what they do, level, preferences), or null if they haven't set one up.
pub fn profile() -> Value {
    let raw = PREFS.lock().unwrap().clone();
    serde_json::from_str::<Value>(&raw)
        .ok()
        .and_then(|v| v.get("profile").cloned())
        .unwrap_or(Value::Null)
}