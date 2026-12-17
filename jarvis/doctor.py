"""Health check: what works on this machine, and the exact fix for what does not."""

from __future__ import annotations

import os
import platform
import shutil
import sys
from pathlib import Path

from . import __version__
from .config import Config, data_dir, models_dir
from .voice import stt as stt_module
from .voice.audio import Microphone
from .voice.tts import Speaker

OK = "ok"
WARN = "warn"
FAIL = "fail"


def _line(status: str, label: str, detail: str) -> str:
    mark = {OK: "[ ok ]", WARN: "[warn]", FAIL: "[fail]"}[status]
    return f"{mark} {label:<24} {detail}"


def collect(config: Config) -> list:
    rows = []
    version_ok = sys.version_info >= (3, 9)
    rows.append((OK if version_ok else FAIL, "python",
                 f"{platform.python_version()} on {platform.system()} {platform.release()}"))

    try:
        import PySide6

        rows.append((OK, "graphical interface", f"PySide6 {PySide6.__version__}"))
    except Exception:
        rows.append((WARN, "graphical interface", "PySide6 missing: pip install PySide6 (terminal mode still works)"))

    vosk_ready, vosk_message = stt_module.vosk_status(config)
    rows.append((OK if vosk_ready else WARN, "offline speech model", vosk_message))

    if sys.platform == "win32":
        rows.append((OK if stt_module.SapiRecognizer.available() else WARN, "windows dictation",
                     "System.Speech available" if stt_module.SapiRecognizer.available()
                     else "PowerShell not found"))
    else:
        rows.append((WARN if not vosk_ready else OK, "windows dictation", "not applicable on this system"))

    speaker = Speaker(config)
    backends = speaker.list_backends()
    speaker.close()
    chosen = backends[0]
    for name, description, is_current in backends:
        status = OK if is_current and name != "console" else WARN
        if name == "console" and is_current:
            status = FAIL
        rows.append((status, f"voice output: {name}", description))

    for name, available, detail in Microphone.describe():
        rows.append((OK if available else WARN, f"microphone: {name}", detail))

    try:
        probe = data_dir() / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        rows.append((OK, "settings folder", str(data_dir())))
    except OSError as exc:
        rows.append((FAIL, "settings folder", f"{data_dir()} is not writable: {exc}"))

    rows.append((OK if models_dir().exists() else WARN, "models folder", str(models_dir())))
    return rows


def run(config: Config) -> int:
    print(f"Tito Jarvis {__version__} doctor\n")
    rows = collect(config)
    for status, label, detail in rows:
        print(_line(status, label, detail))

    failures = [row for row in rows if row[0] == FAIL]
    warnings = [row for row in rows if row[0] == WARN]
    print()
    if failures:
        print("Not usable yet. Fix the [fail] lines first.")
    elif warnings:
        print("Usable. The [warn] lines are optional pieces you can add.")
    else:
        print("Everything is in place: voice in, voice out, interface.")
    if any(label.startswith("voice output") and status == FAIL for status, label, _ in rows):
        print("\nNo voice engine found. Install one:")
        print("  Ubuntu/Debian:  sudo apt install espeak-ng")
        print("  Fedora:         sudo dnf install espeak-ng")
        print("  Arch:           sudo pacman -S espeak-ng")
        print("  Windows:        nothing to install, the built-in SAPI voice is used")
    if not stt_module.vosk_status(config)[0]:
        print("\nNo offline speech model yet. Download one once, then it works with the network off:")
        print("  python tools/fetch_models.py --language en")
        print("  python tools/fetch_models.py --language ar")
    print(f"\nSettings: {data_dir() / 'config.json'}")
    print(f"Model folders: {models_dir()}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run(Config.load()))
