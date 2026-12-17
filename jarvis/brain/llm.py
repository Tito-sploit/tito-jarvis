"""Optional hook to a local Tito AI checkpoint.

Tito Jarvis works without this file doing anything. If the user has trained the
Tito AI model from the sibling repository (https://github.com/Tito-sploit/tito-ai)
and pointed TITO_AI_MODEL at it, questions outside the intent table are handed
to that model instead of being answered with "I do not know".

The model is loaded from disk and sampled on this machine. Nothing here touches
the network.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path
from typing import Optional


class LocalModel:
    def __init__(self, generator, label: str):
        self._generate = generator
        self.label = label

    @classmethod
    def from_environment(cls) -> Optional["LocalModel"]:
        target = os.environ.get("TITO_AI_MODEL", "").strip()
        if not target:
            return None
        path = Path(target).expanduser()
        if not path.exists():
            return None
        try:
            module = importlib.import_module("tito_ai")
        except ImportError:
            return None
        loader = getattr(module, "load_checkpoint", None)
        generate = getattr(module, "generate", None)
        if not callable(loader) or not callable(generate):
            return None
        model = loader(str(path))
        return cls(lambda prompt: generate(model, prompt, max_tokens=80), f"tito-ai:{path.name}")

    def complete(self, prompt: str) -> str:
        text = (self._generate(prompt) or "").strip()
        return text.split("\n")[0][:400]
