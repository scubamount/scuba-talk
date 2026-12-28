"""Turn samples into the audio format that somebody asked for."""

import io
import shutil
import subprocess
import wave

from .engine import SAMPLE_RATE

# OpenAI's response_format: the Content-Type, and what ffmpeg needs to know.
FORMATS = {
    "wav": ("audio/wav", None),
    "pcm": (f"audio/pcm; rate={SAMPLE_RATE}", None),
    "mp3": ("audio/mpeg", ["-f", "mp3", "-c:a", "libmp3lame", "-b:a", "128k"]),
    "opus": ("audio/ogg", ["-f", "ogg", "-c:a", "libopus", "-b:a", "48k"]),
    "aac": ("audio/aac", ["-f", "adts", "-c:a", "aac", "-b:a", "128k"]),
    "flac": ("audio/flac", ["-f", "flac"]),
}


class EncodeError(Exception):
    """ffmpeg did not do its work."""


def has_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg"))


def pcm16(samples) -> bytes:
    return (samples.clip(-1, 1) * 32767).astype("<i2").tobytes()


def trim_start(sound):
    """Skip quiet padding before speech, never a pause between words."""
    # Keep 10 ms before the first peak above -60 dBFS to protect soft consonants.
    lead = SAMPLE_RATE // 100
    remaining = SAMPLE_RATE // 4
    sound = iter(sound)
    quiet = []
    for samples in sound:
        if not len(samples):
            continue
        active = abs(samples[:remaining]) > 0.001
        peak = int(active.argmax())
        if active[peak]:
            start = peak - lead
            if start < 0 and quiet:
                tail = []
                for previous in reversed(quiet):
                    tail.append(previous[start:])
                    start += len(previous)
                    if start >= 0:
                        break
                yield from reversed(tail)
                start = 0
            yield samples[max(start, 0) :]
            break
        quiet.append(samples)
        remaining -= len(samples)
        if remaining <= 0:
            yield from quiet
            break
    else:
        yield from quiet
    yield from sound


def wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)
    return buf.getvalue()


def _tempo(speed: float) -> str:
    """One atempo stage of ffmpeg goes from 0.5 to 2, so 0.25 to 4 can need two."""
    first = min(2.0, max(0.5, speed))
    return f"atempo={first:.6g},atempo={speed / first:.6g}"


def _ffmpeg(pcm: bytes, out_args: list) -> bytes:
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "s16le",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        "1",
        "-i",
        "pipe:0",
        *out_args,
        "pipe:1",
    ]
    try:
        p = subprocess.run(cmd, input=pcm, capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise EncodeError(f"ffmpeg did not run: {e}") from e
    if p.returncode or not p.stdout:
        raise EncodeError(
            f"ffmpeg stopped with {p.returncode}: {p.stderr.decode(errors='replace')[-300:]}"
        )
    return p.stdout


def encode(pcm: bytes, fmt: str, speed: float = 1) -> tuple:
    """The Content-Type, the sound in this format, and a note on what could not be done.

    Without ffmpeg a compressed format becomes WAV, labelled as WAV, and `speed` has no effect.
    """
    notes = []
    if speed != 1 and has_ffmpeg():
        pcm = _ffmpeg(pcm, ["-filter:a", _tempo(speed), "-f", "s16le"])
    elif speed != 1:
        notes.append("speed has no effect without ffmpeg")
    if fmt not in ("wav", "pcm") and has_ffmpeg():
        return FORMATS[fmt][0], _ffmpeg(pcm, FORMATS[fmt][1]), ""
    if fmt not in ("wav", "pcm"):
        notes.append(f"{fmt} needs ffmpeg, this is wav")
        fmt = "wav"
    return FORMATS[fmt][0], pcm if fmt == "pcm" else wav(pcm), "; ".join(notes)
