"""Microphone capture without a compiled dependency.

Three ways in, tried in order:

1. `sounddevice` (pip package, cross-platform, the best option when installed)
2. `arecord` on Linux (ships with alsa-utils)
3. `ffmpeg`, which exists on most desktops and is the Windows fallback

Every path yields the same thing: 16 kHz, 16-bit, mono PCM in quarter-second
chunks, which is what the offline recogniser wants.
"""

from __future__ import annotations

import array
import os
import shutil
import subprocess
import sys
from typing import Iterator, Optional

SAMPLE_RATE = 16000
CHUNK_FRAMES = 4000  # 0.25 s at 16 kHz


def _which(*names: str) -> Optional[str]:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def rms_level(chunk: bytes) -> float:
    """0.0 to 1.0 loudness of a 16-bit PCM chunk."""
    if not chunk:
        return 0.0
    samples = array.array("h")
    samples.frombytes(chunk[: len(chunk) - (len(chunk) % 2)])
    if not samples:
        return 0.0
    peak = max(abs(min(samples)), abs(max(samples)))
    return min(1.0, peak / 32768.0)


def _ffmpeg_input_args(device: str) -> list:
    if os.name == "nt":
        name = device or _first_windows_audio_device()
        if not name:
            return []
        return ["-f", "dshow", "-i", f"audio={name}"]
    if sys.platform == "darwin":
        return ["-f", "avfoundation", "-i", device or ":0"]
    return ["-f", "alsa", "-i", device or "default"]


def _first_windows_audio_device() -> str:
    ffmpeg = _which("ffmpeg")
    if not ffmpeg:
        return ""
    try:
        proc = subprocess.run(  # noqa: S603
            [ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in proc.stderr.splitlines():
        if "(audio)" in line and '"' in line:
            return line.split('"')[1]
    return ""


class Microphone:
    """Opens the default microphone and streams raw PCM chunks."""

    def __init__(self, device: str = "", samplerate: int = SAMPLE_RATE, chunk_frames: int = CHUNK_FRAMES):
        self.device = device
        self.samplerate = samplerate
        self.chunk_frames = chunk_frames
        self.backend = ""
        self.error = ""
        self._stream = None
        self._process = None

    # -- capability check -------------------------------------------------
    @staticmethod
    def describe() -> list:
        rows = []
        try:
            import sounddevice  # noqa: F401

            rows.append(("sounddevice", True, "pip package installed"))
        except Exception as exc:
            rows.append(("sounddevice", False, str(exc)))
        rows.append(("arecord", bool(_which("arecord")), _which("arecord") or "not found"))
        rows.append(("ffmpeg", bool(_which("ffmpeg")), _which("ffmpeg") or "not found"))
        return rows

    def _open(self) -> bool:
        try:
            import sounddevice as sd

            self._stream = sd.RawInputStream(
                samplerate=self.samplerate,
                blocksize=self.chunk_frames,
                device=self.device or None,
                dtype="int16",
                channels=1,
            )
            self._stream.start()
            self.backend = "sounddevice"
            return True
        except Exception as exc:
            self.error = f"sounddevice unavailable: {exc}"
        if sys.platform.startswith("linux"):
            arecord = _which("arecord")
            if arecord:
                argv = [arecord, "-q", "-f", "S16_LE", "-r", str(self.samplerate), "-c", "1", "-t", "raw"]
                if self.device:
                    argv += ["-D", self.device]
                try:
                    self._process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)  # noqa: S603
                    self.backend = "arecord"
                    return True
                except OSError as exc:
                    self.error = f"arecord failed: {exc}"
        ffmpeg = _which("ffmpeg")
        if ffmpeg:
            argv = [ffmpeg, "-hide_banner", "-loglevel", "quiet", "-nostdin"] + _ffmpeg_input_args(self.device) + [
                "-ac", "1", "-ar", str(self.samplerate), "-f", "s16le", "-"
            ]
            if not _ffmpeg_input_args(self.device):
                self.error = "no ffmpeg audio input device found"
                return False
            try:
                self._process = subprocess.Popen(  # noqa: S603
                    argv,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self.backend = "ffmpeg"
                return True
            except OSError as exc:
                self.error = f"ffmpeg failed: {exc}"
        return False

    def chunks(self, stop_event=None) -> Iterator[bytes]:
        if not self._open():
            raise RuntimeError(self.error or "no microphone backend available")
        block = self.chunk_frames * 2
        try:
            if self.backend == "sounddevice":
                while not (stop_event and stop_event.is_set()):
                    data, _overflow = self._stream.read(self.chunk_frames)
                    yield bytes(data)
            else:
                assert self._process and self._process.stdout
                while not (stop_event and stop_event.is_set()):
                    data = self._process.stdout.read(block)
                    if not data:
                        break
                    yield data
        finally:
            self.close()

    def close(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._process is not None:
            try:
                self._process.terminate()
            except OSError:
                pass
            self._process = None


def record_wav(path: str, seconds: float = 4.0, device: str = "") -> str:
    """Record a fixed-length WAV, used by `--record-sample` for testing."""
    import wave

    mic = Microphone(device)
    frames = bytearray()
    limit = int(seconds * SAMPLE_RATE) * 2
    for chunk in mic.chunks():
        frames.extend(chunk)
        if len(frames) >= limit:
            break
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(bytes(frames[:limit]))
    return path
