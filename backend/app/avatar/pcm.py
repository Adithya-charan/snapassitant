"""Speech audio -> what the Beyond Presence avatar worker consumes: mono, signed 16-bit little-endian PCM at 16 kHz.

(livekit-plugins-bey 1.9.6: "The avatar worker renders and publishes 16 kHz audio".) Sarvam is asked for 16 kHz directly; this module also
copes with any other PCM WAV rate/width/channel count so a provider change cannot break the avatar silently."""
from __future__ import annotations

import io
import wave

import numpy as np

TARGET_RATE = 16000
BYTES_PER_SECOND = TARGET_RATE * 2


class AudioFormatError(ValueError):
    """Message is safe to show to the student."""


def _lowpass(x: np.ndarray, cutoff_hz: float, rate: int, taps: int = 101) -> np.ndarray:
    n = np.arange(taps) - (taps - 1) / 2
    fc = cutoff_hz / rate
    h = np.sinc(2 * fc * n) * 2 * fc * np.hamming(taps)
    return np.convolve(x, h / h.sum(), mode="same")


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    """Band-limit (only when going down) then linear interpolation: plenty for speech."""
    if src == dst or x.size == 0:
        return x
    if dst < src:
        x = _lowpass(x, 0.45 * dst, src)
    n_out = int(round(x.size * dst / src))
    return np.interp(np.arange(n_out) * (src / dst), np.arange(x.size), x).astype(np.float32)


def wav_to_pcm16_mono(wav: bytes, target_rate: int = TARGET_RATE) -> tuple[bytes, int]:
    """Returns (PCM bytes at `target_rate`, the WAV's own sample rate)."""
    try:
        with wave.open(io.BytesIO(wav), "rb") as w:
            channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            raw = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as e:
        raise AudioFormatError("The speech audio was not a readable PCM WAV file.") from e
    if channels < 1 or rate < 4000:
        raise AudioFormatError("The speech audio had an unsupported format.")
    if width == 2:
        x = np.frombuffer(raw[: len(raw) - len(raw) % 2], dtype="<i2").astype(np.float32)
    elif width == 1:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) * 256.0
    elif width == 3:
        b = np.frombuffer(raw[: len(raw) - len(raw) % 3], dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(v & 0x800000, v - 0x1000000, v).astype(np.float32) / 256.0
    elif width == 4:
        x = np.frombuffer(raw[: len(raw) - len(raw) % 4], dtype="<i4").astype(np.float32) / 65536.0
    else:
        raise AudioFormatError("The speech audio had an unsupported sample width.")
    if channels > 1:
        x = x[: x.size - x.size % channels].reshape(-1, channels).mean(axis=1)
    x = resample(x, rate, target_rate)
    return np.clip(np.rint(x), -32768, 32767).astype("<i2").tobytes(), rate


def duration_s(pcm: bytes, rate: int = TARGET_RATE) -> float:
    return len(pcm) / 2 / rate
