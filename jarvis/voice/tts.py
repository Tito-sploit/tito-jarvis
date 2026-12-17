"""Speech output.

Every backend here runs on the machine itself. There is no cloud voice, no
API key and no upload. Backends are tried in the order they are listed, and
`tools`-free platforms still get the console backend so the assistant never
goes silent without saying why.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


def which(*names: str) -> Optional[str]:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


@dataclass
class Backend:
    name: str
    description: str
    build: Callable[[str, "Speaker"], list]
    kind: str = "process"          # process | pyttsx3 | console
    available: Callable[[], bool] = lambda: True


class Speaker:
    """Speaks text in a background thread so the UI never blocks."""

    def __init__(self, config=None, on_state: Optional[Callable[[str], None]] = None):
        self.config = config
        self.on_state = on_state or (lambda state: None)
        self._queue: "queue.Queue[Optional[str]]" = queue.Queue()
        self._process: Optional[subprocess.Popen] = None
        self._engine = None
        self._lock = threading.Lock()
        self._stop_flag = threading.Event()
        self.backend = self._pick_backend()
        self._worker = threading.Thread(target=self._run, name="tts", daemon=True)
        self._worker.start()

    # -- backend discovery ------------------------------------------------
    def _candidates(self) -> list:
        items = []
        if sys.platform == "win32":
            if which("powershell", "pwsh"):
                items.append(Backend("sapi", "Windows SAPI voice via PowerShell", _build_powershell))
        elif sys.platform == "darwin":
            if which("say"):
                items.append(Backend("say", "macOS say", _build_say))
        else:
            for name in ("espeak-ng", "espeak"):
                if which(name):
                    items.append(Backend(name, f"{name} (offline, small and robotic)", _build_espeak(name)))
                    break
            if which("spd-say"):
                items.append(Backend("spd-say", "speech-dispatcher", _build_spd_say))
            if which("pico2wave"):
                items.append(Backend("pico2wave", "SVOX Pico", _build_pico))
        if _pyttsx3_available():
            items.append(Backend("pyttsx3", "pyttsx3 engine", lambda text, spk: [], kind="pyttsx3"))
        items.append(Backend("console", "no voice engine found, prints only", lambda text, spk: [], kind="console"))
        return items

    def _pick_backend(self) -> Backend:
        wanted = (getattr(self.config, "tts_backend", "auto") or "auto").lower()
        candidates = self._candidates()
        if wanted != "auto":
            for item in candidates:
                if item.name == wanted:
                    return item
        return candidates[0]

    def list_backends(self) -> list:
        return [(b.name, b.description, b.name == self.backend.name) for b in self._candidates()]

    # -- public API -------------------------------------------------------
    def say(self, text: str) -> None:
        text = (text or "").strip()
        if text:
            self._queue.put(text)

    def wait_until_done(self, timeout: float = 120.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline and (not self._queue.empty() or self._process):
            time.sleep(0.05)

    def stop(self) -> None:
        """Cut off whatever is being said right now."""
        self._stop_flag.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        with self._lock:
            if self._process and self._process.poll() is None:
                try:
                    self._process.terminate()
                except OSError:
                    pass
            if self._engine is not None:
                try:
                    self._engine.stop()
                except Exception:
                    pass
        self.on_state("idle")

    def close(self) -> None:
        self.stop()
        self._queue.put(None)

    # -- worker ------------------------------------------------------------
    def _run(self) -> None:
        while True:
            text = self._queue.get()
            if text is None:
                return
            if self._stop_flag.is_set():
                self._stop_flag.clear()
                continue
            try:
                self._speak_once(text)
            except Exception as exc:  # a voice engine failure must not kill the app
                print(f"[tts] {self.backend.name} failed: {exc}", file=sys.stderr)
            finally:
                self.on_state("idle")

    def _speak_once(self, text: str) -> None:
        self.on_state("speaking")
        if self.backend.kind == "console":
            print(f"JARVIS: {text}")
            time.sleep(min(6.0, max(0.6, len(text) / 18.0)))
            return
        if self.backend.kind == "pyttsx3":
            self._speak_pyttsx3(text)
            return
        argv = self.backend.build(text, self)
        if not argv:
            return
        with self._lock:
            self._process = subprocess.Popen(  # noqa: S603 - argv built here, no shell
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_no_window_flag(),
            )
        try:
            self._process.wait(timeout=180)
        except subprocess.TimeoutExpired:
            self._process.kill()
        finally:
            with self._lock:
                self._process = None

    def _speak_pyttsx3(self, text: str) -> None:
        import pyttsx3

        if self._engine is None:
            self._engine = pyttsx3.init()
            rate = getattr(self.config, "voice_rate", 175)
            if rate:
                self._engine.setProperty("rate", rate)
            voice = getattr(self.config, "voice", "")
            if voice:
                for candidate in self._engine.getProperty("voices"):
                    if voice.lower() in (candidate.name or "").lower():
                        self._engine.setProperty("voice", candidate.id)
                        break
        self._engine.say(text)
        self._engine.runAndWait()


# -- argv builders ---------------------------------------------------------

def _no_window_flag() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _build_espeak(name: str):
    def build(text: str, speaker: Speaker) -> list:
        rate = int(getattr(speaker.config, "voice_rate", 175) or 175)
        return [name, "-s", str(rate), "-p", "45", "-a", "170", text]
    return build


def _build_spd_say(text: str, speaker: Speaker) -> list:
    return ["spd-say", "--wait", text]


def _build_say(text: str, speaker: Speaker) -> list:
    rate = int(getattr(speaker.config, "voice_rate", 175) or 175)
    return ["say", "-r", str(rate), text]


def _build_pico(text: str, speaker: Speaker) -> list:
    wav = Path(tempfile.gettempdir()) / f"tito-jarvis-{os.getpid()}.wav"
    player = which("aplay", "paplay", "ffplay")
    if not player:
        return []
    if player.endswith("ffplay"):
        return ["sh", "-c", f'pico2wave -w "{wav}" "$0" && ffplay -nodisp -autoexit -loglevel quiet "{wav}"', text]
    return ["sh", "-c", f'pico2wave -w "{wav}" "$0" && {Path(player).name} "{wav}"', text]


def _build_powershell(text: str, speaker: Speaker) -> list:
    """Speak through Windows SAPI with no extra Python package.

    The text goes through a temporary UTF-8 file rather than the command line,
    so quotes, newlines and Arabic survive intact.
    """
    handle, path = tempfile.mkstemp(prefix="tito-jarvis-", suffix=".txt")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    voice = getattr(speaker.config, "voice", "")
    rate = int(getattr(speaker.config, "voice_rate", 175) or 175)
    sapi_rate = max(-10, min(10, round((rate - 175) / 20)))
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Rate = {sapi_rate}; "
        + (f"try {{ $s.SelectVoice('{voice}') }} catch {{}}; " if voice else "")
        + f"$t = Get-Content -Raw -Encoding UTF8 '{path}'; "
        "$s.Speak($t); "
        f"Remove-Item -Force '{path}'"
    )
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


def _pyttsx3_available() -> bool:
    try:
        import pyttsx3  # noqa: F401
        import pyttsx3.drivers  # noqa: F401
    except Exception:
        return False
    if sys.platform.startswith("linux"):
        return bool(which("espeak", "espeak-ng"))
    return True


def describe_backends() -> list:
    """Used by the doctor command: what can speak on this machine."""
    speaker = Speaker(config=None)
    rows = speaker.list_backends()
    speaker.close()
    return rows
