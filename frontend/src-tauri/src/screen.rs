pub fn capture(path: &str) -> Result<(), String> {
    let monitors = xcap::Monitor::all().map_err(|e| e.to_string())?;
    let m = monitors
        .iter()
        .find(|m| m.is_primary().unwrap_or(false))
        .or(monitors.first())
        .ok_or("no monitor found")?;
    let img = m.capture_image().map_err(|e| e.to_string())?;
    img.save(path).map_err(|e| e.to_string())?;
    Ok(())
}