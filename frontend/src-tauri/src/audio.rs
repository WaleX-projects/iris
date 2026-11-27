use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{FromSample, Sample, SampleFormat, SizedSample, Stream, StreamConfig};

use std::sync::atomic::{AtomicBool, Ordering};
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

pub fn stop() {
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
            for frame in data.chunks(channels) {
                let sum: f32 = frame.iter().map(|s| f32::from_sample(*s)).sum();
                b.push(sum / channels as f32); // mix down to mono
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