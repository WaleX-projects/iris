use std::{
    thread,
    time::{Duration, Instant},
};

fn grab() -> Result<image::RgbaImage, String> {
    let monitors = xcap::Monitor::all().map_err(|e| e.to_string())?;
    let m = monitors
        .iter()
        .find(|m| m.is_primary().unwrap_or(false))
        .or(monitors.first())
        .ok_or("no monitor found")?;
    let img = m.capture_image().map_err(|e| e.to_string())?;
    let (w, h) = (img.width(), img.height());
    image::RgbaImage::from_raw(w, h, img.into_raw()).ok_or_else(|| "bad image".to_string())
}

pub fn capture(path: &str) -> Result<(), String> {
    grab()?.save(path).map_err(|e| e.to_string())
}

/// Average difference between two screenshots, sampled (0 = identical, 255 = opposite).
fn mean_diff(a: &[u8], b: &[u8]) -> f64 {
    if a.len() != b.len() || a.is_empty() {
        return 255.0;
    }
    let step = (a.len() / 20000).max(4) & !3;
    let (mut sum, mut n, mut i) = (0u64, 0u64, 0usize);
    while i < a.len() {
        sum += a[i].abs_diff(b[i]) as u64;
        n += 1;
        i += step;
    }
    sum as f64 / n as f64
}

/// Wait min_ms, then keep checking until the screen stops changing (a menu opened,
/// a page loaded), for at most max_ms. Saves the final screenshot to `path`.
pub fn capture_settled(path: &str, min_ms: u64, max_ms: u64) -> Result<(), String> {
    let start = Instant::now();
    thread::sleep(Duration::from_millis(min_ms));
    let mut prev = grab()?;
    loop {
        thread::sleep(Duration::from_millis(250));
        let cur = grab()?;
        let settled = mean_diff(prev.as_raw(), cur.as_raw()) < 1.5;
        if settled || start.elapsed() > Duration::from_millis(max_ms) {
            return cur.save(path).map_err(|e| e.to_string());
        }
        prev = cur;
    }
}