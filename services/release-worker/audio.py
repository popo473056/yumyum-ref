import hashlib
import io
import math
import os
import subprocess
import tempfile
import unicodedata
import wave
from array import array

SAMPLE_WIDTH_BYTES = 2
TYPECODE = "h"
MAX_AMPLITUDE = float(2 ** (8 * SAMPLE_WIDTH_BYTES - 1) - 1)


def normalize_speech_text(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def cache_key(voice_version, model_revision, normalized_speech_text):
    raw = "\x1f".join([voice_version, model_revision, normalized_speech_text])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def probe_wav(data):
    with wave.open(io.BytesIO(data), "rb") as fh:
        frames = fh.getnframes()
        rate = fh.getframerate()
        channels = fh.getnchannels()
        width = fh.getsampwidth()
    duration = frames / float(rate) if rate else 0.0
    return {
        "sample_rate": rate,
        "channels": channels,
        "sample_width": width,
        "frame_count": frames,
        "duration_seconds": duration,
    }


def _read_wav(data):
    with wave.open(io.BytesIO(data), "rb") as fh:
        params = fh.getparams()
        frames = fh.readframes(params.nframes)
    if params.sampwidth != SAMPLE_WIDTH_BYTES:
        raise ValueError(f"unsupported sample width: {params.sampwidth}, only 16-bit PCM is supported")
    return params, frames


def _write_wav(params, frames):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as fh:
        fh.setnchannels(params.nchannels)
        fh.setsampwidth(params.sampwidth)
        fh.setframerate(params.framerate)
        fh.writeframes(frames)
    return buf.getvalue()


def _to_samples(frames):
    samples = array(TYPECODE)
    samples.frombytes(frames)
    return samples


def _to_frames(samples):
    return samples.tobytes()


def wav_rms(data):
    params, frames = _read_wav(data)
    samples = _to_samples(frames)
    if len(samples) == 0:
        return 0
    total = sum(s * s for s in samples)
    return int(math.sqrt(total / len(samples)))


def _peak(samples):
    if len(samples) == 0:
        return 0
    return max(abs(s) for s in samples)


def _scale(samples, factor):
    scaled = array(TYPECODE)
    for s in samples:
        v = int(round(s * factor))
        v = max(-32768, min(32767, v))
        scaled.append(v)
    return scaled


def trim_silence(data, threshold=200, chunk_ms=20):
    params, frames = _read_wav(data)
    samples = _to_samples(frames)
    channels = params.nchannels
    rate = params.framerate
    chunk_frames = max(1, int(rate * chunk_ms / 1000))
    chunk_samples = chunk_frames * channels
    if chunk_samples <= 0 or len(samples) == 0:
        return data
    chunks = [samples[i:i + chunk_samples] for i in range(0, len(samples), chunk_samples)]
    is_loud = []
    for chunk in chunks:
        total = sum(s * s for s in chunk)
        rms = math.sqrt(total / len(chunk)) if len(chunk) else 0
        is_loud.append(rms >= threshold)
    if not any(is_loud):
        return _write_wav(params, b"")
    first = is_loud.index(True)
    last = len(is_loud) - 1 - is_loud[::-1].index(True)
    trimmed = array(TYPECODE)
    for chunk in chunks[first:last + 1]:
        trimmed.extend(chunk)
    return _write_wav(params, _to_frames(trimmed))


def resample(data, target_rate):
    params, frames = _read_wav(data)
    if params.framerate == target_rate or len(frames) == 0:
        return data
    if params.nchannels != 1:
        raise ValueError("resample only supports mono audio")
    samples = _to_samples(frames)
    ratio = target_rate / params.framerate
    out_len = max(0, int(round(len(samples) * ratio)))
    resampled = array(TYPECODE)
    last_index = len(samples) - 1
    for i in range(out_len):
        src_pos = i / ratio
        idx = int(src_pos)
        frac = src_pos - idx
        if idx >= last_index:
            value = samples[last_index]
        else:
            value = samples[idx] * (1 - frac) + samples[idx + 1] * frac
        resampled.append(max(-32768, min(32767, int(round(value)))))
    new_params = params._replace(framerate=target_rate, nframes=len(resampled))
    return _write_wav(new_params, _to_frames(resampled))


def normalize_loudness(data, target_dbfs=-16.0):
    params, frames = _read_wav(data)
    samples = _to_samples(frames)
    if len(samples) == 0:
        return data
    total = sum(s * s for s in samples)
    rms = math.sqrt(total / len(samples))
    if rms <= 0:
        return data
    current_dbfs = 20 * math.log10(rms / MAX_AMPLITUDE)
    factor = 10 ** ((target_dbfs - current_dbfs) / 20)
    return _write_wav(params, _to_frames(_scale(samples, factor)))


def apply_peak_ceiling(data, ceiling_dbfs=-1.0):
    params, frames = _read_wav(data)
    samples = _to_samples(frames)
    peak = _peak(samples)
    if peak <= 0:
        return data
    peak_dbfs = 20 * math.log10(peak / MAX_AMPLITUDE)
    if peak_dbfs <= ceiling_dbfs:
        return data
    factor = 10 ** ((ceiling_dbfs - peak_dbfs) / 20)
    return _write_wav(params, _to_frames(_scale(samples, factor)))


def process(data, *, target_rate=24000, loudness_target_dbfs=-16.0, peak_ceiling_dbfs=-1.0, silence_threshold=200):
    trimmed = trim_silence(data, threshold=silence_threshold)
    resampled = resample(trimmed, target_rate)
    normalized = normalize_loudness(resampled, target_dbfs=loudness_target_dbfs)
    return apply_peak_ceiling(normalized, ceiling_dbfs=peak_ceiling_dbfs)


def verify(data, *, min_seconds=0.1, max_seconds=120):
    try:
        info = probe_wav(data)
    except (wave.Error, EOFError):
        return ["오디오 파일을 읽을 수 없음 (WAV 형식 아님)"]
    errors = []
    duration = info["duration_seconds"]
    if duration < min_seconds:
        errors.append(f"오디오 길이가 너무 짧음 ({duration:.2f}초)")
    if duration > max_seconds:
        errors.append(f"오디오 길이가 너무 김 ({duration:.2f}초)")
    if wav_rms(data) <= 0:
        errors.append("오디오가 무음임")
    return errors


def encode_to_mp4(wav_bytes):
    with tempfile.TemporaryDirectory() as tmp:
        in_path = os.path.join(tmp, "in.wav")
        out_path = os.path.join(tmp, "out.m4a")
        with open(in_path, "wb") as fh:
            fh.write(wav_bytes)
        result = subprocess.run(
            ["ffmpeg", "-y", "-i", in_path, "-c:a", "aac", "-b:a", "96k", out_path],
            capture_output=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg encode failed: {result.stderr.decode('utf-8', 'replace')}")
        with open(out_path, "rb") as fh:
            return fh.read()
