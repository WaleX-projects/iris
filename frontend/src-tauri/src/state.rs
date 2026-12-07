use std::sync::Mutex;
use std::time::{Instant, SystemTime, UNIX_EPOCH};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::OnceLock;
static GEN: AtomicU64 = AtomicU64::new(0);

/// Every new question, click and request bumps this number. A request whose number is out of date is stale.
pub fn bump() -> u64 {
    GEN.fetch_add(1, Ordering::SeqCst) + 1
}

pub fn generation() -> u64 {
    GEN.load(Ordering::SeqCst)
}
/// A pointed step we're waiting for the user to click.
pub struct Wait {
    pub label: String,
    pub sw: u32,
    pub sh: u32,
    pub since: Instant,
}

static TASK_ID: Mutex<String> = Mutex::new(String::new());
static WAITING: Mutex<Option<Wait>> = Mutex::new(None);

/// Start a new task (called whenever you press the hotkey). Drops any step we were waiting on.
pub fn new_task() -> String {
    let id = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis().to_string())
        .unwrap_or_default();
    *TASK_ID.lock().unwrap() = id.clone();
    *WAITING.lock().unwrap() = None;
    id
}

pub fn task_id() -> String {
    TASK_ID.lock().unwrap().clone()
}

pub fn set_wait(w: Wait) {
    *WAITING.lock().unwrap() = Some(w);
}

pub fn take_wait() -> Option<Wait> {
    WAITING.lock().unwrap().take()
}


static SESSION: OnceLock<String> = OnceLock::new();

/// One id per app launch, so the backend can keep the conversation's memory together.
pub fn session_id() -> String {
    SESSION
        .get_or_init(|| {
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|d| d.as_millis().to_string())
                .unwrap_or_default()
        })
        .clone()
}