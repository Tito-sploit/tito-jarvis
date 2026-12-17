"""Speech input, offline.

Two real engines:

* Vosk (Windows, Linux, macOS): a small offline recogniser that needs a model
  folder downloaded once. `tools/fetch_models.py` does that and says so.
* Windows SAPI dictation: built into Windows, nothing to download, but it needs
  a speech language pack installed in Windows settings.

If neither is present the assistant still runs: you type instead of talking,
and it tells you exactly what is missing rather than failing silently.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Callable, Optional

from ..config import Config, models_dir
from .audio import SAMPLE_RATE, Microphone, rms_level

WAKE_WORDS = ("jarvis", "جارفيس", "جارفس", "جارفز", "جارفيس")


def find_vosk_model(config: Optional[Config] = None) -> Optional[Path]:
    configured = (getattr(config, "vosk_model", "") or "").strip()
    if configured:
        path = Path(configured).expanduser()
        if path.exists():
            return path
    for candidate in sorted(models_dir().glob("vosk-model*")):
        if candidate.is_dir():
            return candidate
    return None


def _import_vosk():
    try:
        import vosk  # noqa: F401

        return vosk
    except Exception:
        return None


def vosk_status(config: Optional[Config] = None) -> tuple:
    """(ready, message) for the doctor and the UI status line."""
    module = _import_vosk()
    if module is None:
        return False, "vosk package not installed (pip install vosk)"
    model = find_vosk_model(config)
    if model is None:
        return False, "no offline model found, run: python tools/fetch_models.py --language en"
    return True, f"vosk model: {model.name}"


class Recognizer:
    """Common interface: stream from a microphone, or transcribe a file."""

    name = "none"

    def listen(
        self,
        on_partial: Callable[[str], None],
        on_final: Callable[[str], None],
        stop_event: threading.Event,
        silence_timeout: float = 8.0,
        device: str = "",
        wake_words: Optional[tuple] = None,
        on_level: Optional[Callable[[float], None]] = None,
    ) -> str:
        raise NotImplementedError

    def transcribe(self, wav_path: str) -> str:
        raise NotImplementedError


class VoskRecognizer(Recognizer):
    name = "vosk"

    def __init__(self, config: Config):
        self.config = config
        self._model = None
        self.model_path = find_vosk_model(config)

    def _load(self):
        if self._model is None:
            vosk = _import_vosk()
            if vosk is None:
                raise RuntimeError("vosk package not installed")
            if self.model_path is None:
                raise RuntimeError("no vosk model folder found")
            vosk.SetLogLevel(-1)
            self._model = vosk.Model(str(self.model_path))
        return self._model

    def listen(self, on_partial, on_final, stop_event, silence_timeout=8.0, device="", wake_words=None, on_level=None) -> str:
        vosk = _import_vosk()
        if vosk is None:
            raise RuntimeError("vosk package not installed")
        model = self._load()
        rec = vosk.KaldiRecognizer(model, SAMPLE_RATE)
        rec.SetWords(False)
        mic = Microphone(device)
        heard_anything = False
        last_voice = time.time()
        started = time.time()
        final_text = ""
        for chunk in mic.chunks(stop_event):
            if stop_event.is_set():
                break
            if on_level:
                on_level(rms_level(chunk))
            if rec.AcceptWaveform(chunk):
                text = json.loads(rec.Result()).get("text", "").strip()
                if text:
                    final_text = text
                    on_final(text)
                    return text
            else:
                partial = json.loads(rec.PartialResult()).get("partial", "").strip()
                if partial:
                    on_partial(partial)
                    heard_anything = True
                    last_voice = time.time()
            if heard_anything and (time.time() - last_voice) > silence_timeout:
                break
            if not heard_anything and (time.time() - started) > max(silence_timeout * 2, 12):
                break
        mic.close()
        tail = json.loads(rec.FinalResult()).get("text", "").strip()
        if tail:
            on_final(tail)
            return tail
        return final_text

    def transcribe(self, wav_path: str) -> str:
        vosk = _import_vosk()
        if vosk is None:
            raise RuntimeError("vosk package not installed")
        model = self._load()
        rec = vosk.KaldiRecognizer(model, SAMPLE_RATE)
        with wave.open(wav_path, "rb") as handle:
            if handle.getframerate() != SAMPLE_RATE or handle.getnchannels() != 1:
                raise RuntimeError(
                    f"wav must be {SAMPLE_RATE} Hz mono, got {handle.getframerate()} Hz / {handle.getnchannels()} ch"
                )
            while True:
                data = handle.readframes(4000)
                if not data:
                    break
                rec.AcceptWaveform(data)
        return json.loads(rec.FinalResult()).get("text", "").strip()


SAPI_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine
$rec.SetInputToDefaultAudioDevice()
$grammar = New-Object System.Speech.Recognition.DictationGrammar
$rec.LoadGrammar($grammar)
while ($true) {
  try { $r = $rec.Recognize([TimeSpan]::FromSeconds(10)) } catch { break }
  if ($r -ne $null) { [Console]::Out.WriteLine($r.Text); [Console]::Out.Flush() }
}
"""


class SapiRecognizer(Recognizer):
    """Windows dictation through System.Speech, no download needed."""

    name = "sapi"

    def __init__(self, config: Config):
        self.config = config
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._process: Optional[subprocess.Popen] = None

    @staticmethod
    def available() -> bool:
        if sys.platform != "win32":
            return False
        import shutil

        return bool(shutil.which("powershell") or shutil.which("pwsh"))

    def _start(self) -> None:
        if self._process and self._process.poll() is None:
            return
        shell = "powershell" if os.name == "nt" else "pwsh"
        self._process = subprocess.Popen(  # noqa: S603
            [shell, "-NoProfile", "-NonInteractive", "-Command", SAPI_SCRIPT],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        def pump() -> None:
            assert self._process and self._process.stdout
            for line in self._process.stdout:
                line = line.strip()
                if line:
                    self._queue.put(line)

        threading.Thread(target=pump, name="sapi", daemon=True).start()

    def listen(self, on_partial, on_final, stop_event, silence_timeout=8.0, device="", wake_words=None, on_level=None) -> str:
        self._start()
        deadline = time.time() + silence_timeout * 2
        while time.time() < deadline and not stop_event.is_set():
            try:
                text = self._queue.get(timeout=0.25)
            except queue.Empty:
                continue
            on_partial(text)
            on_final(text)
            return text
        return ""

    def transcribe(self, wav_path: str) -> str:
        raise RuntimeError("the SAPI backend listens live only, use vosk to transcribe a file")

    def close(self) -> None:
        if self._process and self._process.poll() is None:
            self._process.terminate()


class NullRecognizer(Recognizer):
    """Typing only. Keeps the app usable when no engine is installed."""

    name = "none"
    reason = "no offline speech engine available"

    def listen(self, on_partial, on_final, stop_event, silence_timeout=8.0, device="", wake_words=None, on_level=None) -> str:
        return ""

    def transcribe(self, wav_path: str) -> str:
        return ""


def build_recognizer(config: Config) -> Recognizer:
    wanted = (config.stt_backend or "auto").lower()
    if wanted == "none":
        return NullRecognizer()
    vosk_ready, _ = vosk_status(config)
    if wanted in ("auto", "vosk") and vosk_ready:
        return VoskRecognizer(config)
    if wanted in ("auto", "sapi") and SapiRecognizer.available():
        return SapiRecognizer(config)
    if wanted == "vosk":
        return NullRecognizer()
    return NullRecognizer()


def heard_wake_word(text: str, wake_words=WAKE_WORDS) -> bool:
    low = text.lower()
    return any(word.lower() in low for word in wake_words)


def strip_wake_word(text: str, wake_words=WAKE_WORDS) -> str:
    cleaned = text
    for word in wake_words:
        cleaned = cleaned.replace(word, " ")
        cleaned = cleaned.replace(word.capitalize(), " ")
    return " ".join(cleaned.split()).strip(" ,.")
