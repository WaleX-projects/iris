use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};

use std::collections::VecDeque;
use std::sync::{mpsc, Arc, Mutex, OnceLock};
use cpal::{FromSample, SampleFormat, SizedSample, Stream, StreamConfig};
type Queue = Arc<Mutex<VecDeque<f32>>>;
struct Resampler {
    phase: f64, // where the next chunk starts, in source samples
    last: f32,  // the final sample of the previous chunk
}
static RS: Mutex<Resampler> = Mutex::new(Resampler { phase: 0.0, last: 0.0 });

struct Player {
    queue: Queue,
    device_rate: u32,
}

static PLAYER: OnceLock<Option<Player>> = OnceLock::new();

fn player() -> Option<&'static Player> {
    PLAYER.get_or_init(start).as_ref()
}

/// Open the speakers once, at startup.
pub fn init() {
    let _ = player();
}
/// A short soft "tick" so the user knows their click was noticed (no network needed).
pub fn blip() {
    let rate = 24000u32;
    let n = (rate as f32 * 0.09) as usize;
    let mut pcm = Vec::with_capacity(n * 2);
    for i in 0..n {
        let t = i as f32 / rate as f32;
        let env = (1.0 - i as f32 / n as f32).powi(2); // fade out
        let s = (t * 880.0 * std::f32::consts::TAU).sin() * env * 0.25;
        pcm.extend_from_slice(&((s * 32767.0) as i16).to_le_bytes());
    }
    push(&pcm, rate);
}


fn start() -> Option<Player> {
    let queue: Queue = Arc::new(Mutex::new(VecDeque::new()));
    let q = queue.clone();
    let (tx, rx) = mpsc::channel::<Option<u32>>();

    // The audio stream can't move between threads, so it lives in its own thread forever.
    std::thread::spawn(move || match open(q) {
        Ok((stream, rate)) => {
            let _ = tx.send(Some(rate));
            let _keep_alive = stream;
            loop {
                std::thread::park();
            }
        }
        Err(e) => {
            println!("audio output error: {e}");
            let _ = tx.send(None);
        }
    });

    let rate = rx.recv().ok()??;
    Some(Player { queue, device_rate: rate })
}

fn open(queue: Queue) -> Result<(Stream, u32), Box<dyn std::error::Error>> {
    let device = cpal::default_host()
        .default_output_device()
        .ok_or("no audio output device")?;
    let supported = device.default_output_config()?;
    let channels = supported.channels() as usize;
    let rate = supported.sample_rate().0;
    let format = supported.sample_format();
    let config: StreamConfig = supported.into();

    let stream = match format {
        SampleFormat::F32 => build::<f32>(&device, &config, queue, channels)?,
        SampleFormat::I16 => build::<i16>(&device, &config, queue, channels)?,
        SampleFormat::U16 => build::<u16>(&device, &config, queue, channels)?,
        other => return Err(format!("unsupported sample format: {other:?}").into()),
    };
    stream.play()?;
    Ok((stream, rate))
}

fn build<T>(
    device: &cpal::Device,
    config: &StreamConfig,
    queue: Queue,
    channels: usize,
) -> Result<Stream, cpal::BuildStreamError>
where
    T: SizedSample + FromSample<f32>,
{
    device.build_output_stream(
        config,
        move |data: &mut [T], _| {
            let mut q = queue.lock().unwrap();
            for frame in data.chunks_mut(channels) {
                let s = q.pop_front().unwrap_or(0.0); // silence when nothing is queued
                let v = T::from_sample(s);
                for out in frame.iter_mut() {
                    *out = v;
                }
            }
        },
        |e| println!("output stream error: {e}"),
        None,
    )
}

/// Queue 16-bit mono PCM (any sample rate) for playback.
/// Queue 16-bit mono PCM (any sample rate) for playback. Chunks join up with no gaps or clicks.
pub fn push(pcm: &[u8], src_rate: u32) {
    let Some(p) = player() else { return };

    let samples: Vec<f32> = pcm
        .chunks_exact(2)
        .map(|b| i16::from_le_bytes([b[0], b[1]]) as f32 / 32768.0)
        .collect();
    if samples.is_empty() {
        return;
    }

    let ratio = src_rate as f64 / p.device_rate as f64;
    let n = samples.len() as f64;
    let mut rs = RS.lock().unwrap();
    let mut pos = rs.phase;
    let mut out = Vec::with_capacity((n / ratio) as usize + 2);
    while pos < n - 1.0 {
        let i = pos.floor() as i64;
        let frac = (pos - i as f64) as f32;
        let a = if i < 0 { rs.last } else { samples[i as usize] };
        let b = samples[(i + 1) as usize];
        out.push(a + (b - a) * frac);
        pos += ratio;
    }
    rs.phase = pos - n;
    rs.last = samples[samples.len() - 1];
    drop(rs);

    p.queue.lock().unwrap().extend(out);
}
/// Stop speaking right now.
pub fn clear() {
    if let Some(Some(p)) = PLAYER.get() {
        p.queue.lock().unwrap().clear();
        
    }
    *RS.lock().unwrap() = Resampler { phase: 0.0, last: 0.0 };
}


/// How many milliseconds of audio are still waiting to be played.
pub fn queued_ms() -> u64 {
    match PLAYER.get() {
        Some(Some(p)) => (p.queue.lock().unwrap().len() as u64 * 1000) / p.device_rate as u64,
        _ => 0,
    }
}


static OFFLINE_WAV: &[u8] = include_bytes!("../assets/offline.wav");
static ERROR_WAV: &[u8] = include_bytes!("../assets/error.wav");

/// Speak a pre-recorded error message (works with no network). Returns its length in milliseconds.
pub fn say_error(offline: bool) -> u64 {
    let wav = if offline { OFFLINE_WAV } else { ERROR_WAV };
    if wav.len() <= 44 {
        return 0;
    }
    let rate = u32::from_le_bytes([wav[24], wav[25], wav[26], wav[27]]);
    let pcm = &wav[44..];
    push(pcm, rate);
    (pcm.len() as u64 / 2) * 1000 / rate as u64
}