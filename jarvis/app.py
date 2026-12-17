"""Wiring: brain, ears, mouth and the window that shows them working."""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from .brain import Brain
from .config import Config
from .voice import build_recognizer, heard_wake_word, strip_wake_word
from .voice.tts import Speaker


class Bridge:
    """Plain callbacks so the same controller drives a GUI or a terminal."""

    def __init__(self) -> None:
        self.on_partial: Callable[[str], None] = lambda text: None
        self.on_heard: Callable[[str], None] = lambda text: None
        self.on_reply: Callable[[str], None] = lambda text: None
        self.on_state: Callable[[str], None] = lambda state: None
        self.on_level: Callable[[float], None] = lambda level: None
        self.on_status: Callable[[str], None] = lambda text: None

    def state(self, value: str) -> None:
        self.on_state(value)

    def heard(self, text: str) -> None:
        self.on_heard(text)

    def reply(self, text: str) -> None:
        self.on_reply(text)

    def partial(self, text: str) -> None:
        self.on_partial(text)

    def level(self, value: float) -> None:
        self.on_level(value)


class AssistantApp:
    """Owns the state machine. UI layers only draw and forward input."""

    def __init__(self, config: Optional[Config] = None):
        self.config = config or Config.load()
        self.bridge = Bridge()
        self.brain = Brain(self.config, on_event=self._on_brain_event)
        self.speaker = Speaker(self.config, on_state=self._on_speaker_state)
        self.recognizer = build_recognizer(self.config)
        self.window = None
        self.on_exit: Callable[[], None] = lambda: None
        self._listening = False
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._state = "idle"
        self._hands_free = False
        self._hands_free_thread: Optional[threading.Thread] = None

    # -- status ------------------------------------------------------------
    def status_line(self) -> str:
        tts = self.speaker.backend.name
        stt = self.recognizer.name
        if stt == "vosk" and getattr(self.recognizer, "model_path", None):
            stt = f"vosk ({self.recognizer.model_path.name})"
        wake = "on" if self.config.wake_word else "off"
        return f"stt: {stt}   |   tts: {tts}   |   wake word: {wake}   |   language: {self.config.language}"

    def attach_window(self, window) -> None:
        self.window = window
        self.bridge.on_partial = window.set_partial
        self.bridge.on_heard = lambda text: window.show_message("YOU", text)
        self.bridge.on_reply = lambda text: window.show_message("JARVIS", text)
        self.bridge.on_state = window.set_state
        self.bridge.on_level = window.reactor.set_level
        self.bridge.on_status = window.set_status
        self.on_exit = window.close

    # -- speaking ----------------------------------------------------------
    def _on_speaker_state(self, state: str) -> None:
        if state == "speaking":
            self._state = "speaking"
            self.bridge.state("speaking")
        elif self._state == "speaking":
            self._state = "idle"
            self.bridge.state("idle")

    # -- listening ---------------------------------------------------------
    def start_listening(self) -> None:
        if self._listening:
            return
        if self.recognizer.name == "none":
            message = (
                "No offline speech engine is set up, so I cannot hear you yet. "
                "Run the doctor for the exact step, or type your command instead."
            )
            self.bridge.reply(message)
            self.speaker.say(message)
            return
        threading.Thread(target=self._listen_once, name="listen", daemon=True).start()

    def _listen_once(self) -> None:
        with self._lock:
            if self._listening:
                return
            self._listening = True
        self._stop_event.clear()
        self._state = "listening"
        self.bridge.state("listening")
        try:
            text = self.recognizer.listen(
                on_partial=self.bridge.partial,
                on_final=lambda value: None,
                stop_event=self._stop_event,
                silence_timeout=self.config.listen_timeout_seconds,
                device=self.config.mic_device,
                on_level=self.bridge.level,
            )
        except Exception as exc:
            self.bridge.reply(f"Microphone problem: {exc}")
            self._state = "error"
            self.bridge.state("error")
            self._listening = False
            return
        finally:
            self.bridge.partial("")
        self._listening = False
        if not text:
            self._state = "idle"
            self.bridge.state("idle")
            return
        self.handle_text(text, from_voice=True)

    def start_hands_free(self) -> None:
        if self._hands_free:
            return
        self._hands_free = True
        self._hands_free_thread = threading.Thread(target=self._hands_free_loop, name="hands-free", daemon=True)
        self._hands_free_thread.start()

    def stop_hands_free(self) -> None:
        self._hands_free = False
        self._stop_event.set()

    def _hands_free_loop(self) -> None:
        while self._hands_free:
            if self.recognizer.name == "none":
                return
            try:
                text = self.recognizer.listen(
                    on_partial=self.bridge.partial,
                    on_final=lambda value: None,
                    stop_event=self._stop_event,
                    silence_timeout=self.config.listen_timeout_seconds,
                    device=self.config.mic_device,
                    on_level=self.bridge.level,
                )
            except Exception:
                time.sleep(2)
                continue
            self.bridge.partial("")
            if not text:
                continue
            if self.config.wake_word and not heard_wake_word(text, self.config.wake_words):
                continue
            command = strip_wake_word(text, self.config.wake_words) if self.config.wake_word else text
            if not command:
                self.bridge.state("listening")
                continue
            self.handle_text(command, from_voice=True)
            while self._state == "speaking" and self._hands_free:
                time.sleep(0.1)

    # -- thinking ----------------------------------------------------------
    def handle_text(self, text: str, from_voice: bool = False) -> None:
        threading.Thread(target=self._handle, args=(text,), name="think", daemon=True).start()

    def _handle(self, text: str) -> None:
        self._state = "thinking"
        self.bridge.state("thinking")
        self.bridge.heard(text)
        try:
            reply = self.brain.handle(text)
        except Exception as exc:  # a bug in one skill must not take the app down
            reply_text = f"I hit an internal error: {exc}"
            self.bridge.reply(reply_text)
            self.speaker.say(reply_text)
            self._state = "idle"
            self.bridge.state("idle")
            return
        self.bridge.reply(reply.text)
        if reply.action == "exit":
            self.speaker.say(reply.speak)
            self.speaker.wait_until_done(5)
            self.on_exit()
            return
        if reply.action == "stop_speaking":
            self.speaker.stop()
            self._state = "idle"
            self.bridge.state("idle")
            return
        if reply.speak:
            self.speaker.say(reply.speak)
        if self._state == "thinking":
            self._state = "idle"
            self.bridge.state("idle")
        self.bridge.on_status(self.status_line())

    # -- misc --------------------------------------------------------------
    def _on_brain_event(self, kind: str, message: str) -> None:
        if kind == "timer":
            self.bridge.reply(message)
            self.speaker.say(message)

    def stop_all(self) -> None:
        self.speaker.stop()
        self._stop_event.set()
        self._state = "idle"
        self.bridge.state("idle")

    def close(self) -> None:
        self._hands_free = False
        self.stop_all()
        self.speaker.close()
        self.brain.shutdown()
