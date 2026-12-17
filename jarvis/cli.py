"""Command line entry point."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import APP_NAME, __version__
from .config import Config, data_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tito-jarvis",
        description="Offline voice assistant for Windows and Linux.",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--doctor", action="store_true", help="check what works on this machine")
    parser.add_argument("--no-gui", action="store_true", help="run in the terminal instead of a window")
    parser.add_argument("--simulate", metavar="TEXT", help="answer one command, print it, exit (no audio)")
    parser.add_argument("--say", metavar="TEXT", help="speak one sentence and exit")
    parser.add_argument("--transcribe", metavar="WAV", help="transcribe a 16 kHz mono wav file offline")
    parser.add_argument("--record-sample", metavar="WAV", help="record a short wav from the microphone")
    parser.add_argument("--seconds", type=float, default=4.0, help="length for --record-sample")
    parser.add_argument("--self-test", metavar="PNG", help="render the window offscreen to a png and exit")
    parser.add_argument("--show-config", action="store_true", help="print the settings file")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="change a setting")
    parser.add_argument("--hands-free", action="store_true", help="keep listening for the wake word")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    config = Config.load()

    if args.set:
        for item in args.set:
            key, _, value = item.partition("=")
            key = key.strip()
            if not hasattr(config, key):
                print(f"unknown setting: {key}", file=sys.stderr)
                return 2
            current = getattr(config, key)
            if isinstance(current, bool):
                value = value.strip().lower() in ("1", "true", "yes", "on")
            elif isinstance(current, int):
                value = int(value)
            setattr(config, key, value)
        path = config.save()
        print(f"saved {path}")
        return 0

    if args.show_config:
        path = data_dir() / "config.json"
        print(path)
        if path.exists():
            print(path.read_text(encoding="utf-8"))
        else:
            print("(defaults, nothing saved yet)")
        return 0

    if args.doctor:
        from . import doctor

        return doctor.run(config)

    if args.transcribe:
        from .voice.stt import VoskRecognizer

        recognizer = VoskRecognizer(config)
        try:
            print(recognizer.transcribe(args.transcribe))
        except Exception as exc:
            print(f"transcription failed: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.record_sample:
        from .voice.audio import record_wav

        try:
            path = record_wav(args.record_sample, args.seconds, config.mic_device)
        except Exception as exc:
            print(f"recording failed: {exc}", file=sys.stderr)
            return 1
        print(f"wrote {path}")
        return 0

    if args.say:
        from .voice.tts import Speaker

        speaker = Speaker(config)
        print(f"voice engine: {speaker.backend.name}")
        speaker.say(args.say)
        speaker.wait_until_done(60)
        speaker.close()
        return 0

    if args.simulate:
        from .brain import Brain

        reply = Brain(config).handle(args.simulate)
        print(reply.text)
        return 0

    if args.self_test:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from .app import AssistantApp
        from .ui import gui

        app = AssistantApp(config)
        try:
            code = gui.run(app, self_test_path=args.self_test)
        finally:
            app.close()
        print(f"self test wrote {args.self_test}")
        return code

    from .app import AssistantApp

    app = AssistantApp(config)
    try:
        if args.no_gui:
            from .ui import tui

            return tui.run(app)
        try:
            from .ui import gui
        except Exception as exc:
            print(f"graphical interface unavailable ({exc}), using the terminal", file=sys.stderr)
            from .ui import tui

            return tui.run(app)
        if args.hands_free:
            app.start_hands_free()
        return gui.run(app)
    finally:
        app.close()


if __name__ == "__main__":
    sys.exit(main())
