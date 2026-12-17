"""Settings and on-disk locations.

Everything lives under one folder so a user can back it up or delete it in one
step: ~/.tito-jarvis on Linux, %USERPROFILE%\\.tito-jarvis on Windows.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_WAKE_WORDS = ("jarvis", "جارفيس", "جارفس", "جارفز")


def data_dir() -> Path:
    override = os.environ.get("TITO_JARVIS_HOME")
    if override:
        path = Path(override).expanduser()
    else:
        path = Path.home() / ".tito-jarvis"
    path.mkdir(parents=True, exist_ok=True)
    return path


def models_dir() -> Path:
    path = data_dir() / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_path() -> Path:
    return data_dir() / "history.jsonl"


@dataclass
class Config:
    """User settings, saved as JSON next to the notes."""

    language: str = "en"            # reply language: "en" or "ar"
    wake_word: bool = True          # listen for "jarvis" before answering
    wake_words: tuple = DEFAULT_WAKE_WORDS
    stt_backend: str = "auto"       # auto | vosk | sapi | none
    tts_backend: str = "auto"       # auto | sapi | espeak | piper | console
    vosk_model: str = ""            # absolute path, empty means "look in models dir"
    voice_rate: int = 175           # words per minute where the engine supports it
    voice_pitch: int = 50           # 0-99 where the engine supports it
    voice: str = ""                 # engine-specific voice name, empty is default
    confirm_destructive: bool = True
    listen_timeout_seconds: int = 8
    mic_device: str = ""            # sounddevice index or ALSA/ffmpeg device name
    history_limit: int = 200
    extras: dict = field(default_factory=dict)

    # -- persistence -----------------------------------------------------
    @classmethod
    def load(cls) -> "Config":
        path = data_dir() / "config.json"
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        clean = {k: v for k, v in raw.items() if k in known}
        if "wake_words" in clean:
            clean["wake_words"] = tuple(clean["wake_words"])
        return cls(**clean)

    def save(self) -> Path:
        path = data_dir() / "config.json"
        path.write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return path
