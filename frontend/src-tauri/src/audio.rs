use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{FromSample, Sample, SampleFormat, SizedSample, Stream, StreamConfig};

use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::{Arc, Mutex};
use std::{thread, time::Duration};

static RECORDING: AtomicBool = AtomicBool::new(false);

pub fn start<F>(path: &'static str, on_done: F)
where
    F: FnOnce() + Send + 'static,
{
    RECORDING.store(true, Ordering::SeqCst);
    thread::spawn(move || match record(path) {
        Ok(_) => on_done(),
        Err(e) => println!("audio error: {e}"),
    });
}


static LEVEL: AtomicU32 = AtomicU32::new(0);

pub fn is_recording() -> bool {
    RECORDING.load(Ordering::SeqCst)
}

/// Current microphone loudness, roughly 0.0 to 0.3 for normal speech.
pub fn level() -> f32 {
    f32::from_bits(LEVEL.load(Ordering::Relaxed))
}
pub fn stop() {
    LEVEL.store(0, Ordering::Relaxed);
    RECORDING.store(false, Ordering::SeqCst);
}

fn build<T>(
    device: &cpal::Device,
    config: &StreamConfig,
    buf: Arc<Mutex<Vec<f32>>>,
    channels: usize,
) -> Result<Stream, cpal::BuildStreamError>
where
    T: SizedSample,
    f32: FromSample<T>,
{
    device.build_input_stream(
        config,



        move |data: &[T], _| {
            let mut b = buf.lock().unwrap();
            let (mut sq, mut n) = (0.0f32, 0u32);
            for frame in data.chunks(channels) {
                let sum: f32 = frame.iter().map(|s| f32::from_sample(*s)).sum();
                let m = sum / channels as f32; // mix down to mono
                b.push(m);
                sq += m * m;
                n += 1;
            }
            if n > 0 {
                LEVEL.store((sq / n as f32).sqrt().to_bits(), Ordering::Relaxed);
            }
        },
       
        |e| println!("stream error: {e}"),
        None,
    )
}

fn record(path: &str) -> Result<(), Box<dyn std::error::Error>> {
    let host = cpal::default_host();
    let device = host.default_input_device().ok_or("no microphone found")?;
    let supported = device.default_input_config()?;
    let channels = supported.channels() as usize;
    let sample_rate = supported.sample_rate().0;
    let format = supported.sample_format();
    let config: StreamConfig = supported.into();

    let buf = Arc::new(Mutex::new(Vec::<f32>::new()));
    let stream = match format {
        SampleFormat::F32 => build::<f32>(&device, &config, buf.clone(), channels)?,
        SampleFormat::I16 => build::<i16>(&device, &config, buf.clone(), channels)?,
        SampleFormat::U16 => build::<u16>(&device, &config, buf.clone(), channels)?,
        other => return Err(format!("unsupported sample format: {other:?}").into()),
    };
    stream.play()?;

    while RECORDING.load(Ordering::SeqCst) {
        thread::sleep(Duration::from_millis(20));
    }
    drop(stream);

    let samples = buf.lock().unwrap();
    let spec = hound::WavSpec {
        channels: 1,
        sample_rate,
        bits_per_sample: 16,
        sample_format: hound::SampleFormat::Int,
    };
    let mut writer = hound::WavWriter::create(path, spec)?;
    for s in samples.iter() {
        writer.write_sample((s.clamp(-1.0, 1.0) * i16::MAX as f32) as i16)?;
    }
    writer.finalize()?;
    println!(
        "audio saved: {:.1}s -> {path}",
        samples.len() as f32 / sample_rate as f32
    );
    Ok(())
}