#!/usr/bin/env python3
"""Brain tests. No framework, no network: python tests/test_brain.py"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="tito-jarvis-tests-"))
os.environ["TITO_JARVIS_HOME"] = str(TMP)

from jarvis.brain.engine import Brain, normalize, safe_eval  # noqa: E402
from jarvis.config import Config  # noqa: E402
from jarvis.voice.stt import heard_wake_word, strip_wake_word  # noqa: E402

PASSED = 0


def check(label: str, condition: bool, extra: str = "") -> None:
    global PASSED
    if condition:
        PASSED += 1
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {extra}")
        raise SystemExit(1)


def fresh() -> Brain:
    config = Config()
    config.confirm_destructive = True
    return Brain(config)


def main() -> int:
    print("normalisation")
    check("lowercases and strips punctuation", normalize("  What TIME is it?  ") == "what time is it")
    check("folds arabic alef", normalize("ألساعة كام") == "الساعه كام")

    print("arithmetic")
    check("simple sum", safe_eval("2+2") == 4)
    check("power", safe_eval("2^10") == 1024)
    check("sqrt", abs(safe_eval("sqrt(9)") - 3.0) < 1e-9)
    check("rejects imports", safe_eval("__import__('os').system('echo hi')") is None)
    check("rejects names", safe_eval("open('/etc/passwd')") is None)

    brain = fresh()
    print("clock and identity")
    reply = brain.handle("what time is it")
    check("time answer mentions a clock time", ":" in reply.text, reply.text)
    check("date answer names a month", any(m in brain.handle("what is the date").text for m in ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")))
    check("identity is honest", "not that character" in brain.handle("who are you").text)
    check("help lists abilities", "timers" in brain.handle("help").text)

    print("system probes")
    check("status answers", "System status" in brain.handle("system status").text)
    check("hostname answers", "called" in brain.handle("hostname").text)

    print("conversion and chance")
    check("km to miles", "0.6214" in brain.handle("convert 1 km to miles").text)
    check("coin", brain.handle("flip a coin").text in ("Heads.", "Tails."))
    check("dice range", 1 <= int(brain.handle("roll a dice").text.split()[2]) <= 6)

    print("notes")
    check("adds a note", "Noted" in brain.handle("note that buy printer paper").text)
    check("lists the note", "printer paper" in brain.handle("list my notes").text)
    reply = brain.handle("clear notes")
    check("asks before clearing", "confirm" in reply.text.lower())
    check("cancel is honoured", "Cancelled" in brain.handle("cancel").text)
    check("note survived the cancel", "printer paper" in brain.handle("list my notes").text)
    brain.handle("clear notes")
    check("clears after confirm", "Deleted" in brain.handle("confirm").text)
    check("empty after clearing", "no notes" in brain.handle("list notes").text.lower())

    print("destructive actions need confirmation")
    brain = fresh()
    reply = brain.handle("shut down the computer")
    check("asks for confirmation", "confirm" in reply.text.lower(), reply.text)
    check("cancel is honoured", "Cancelled" in brain.handle("cancel").text)

    print("language switch")
    brain = fresh()
    check("switches to arabic", "عربي" in brain.handle("speak arabic").text)
    check("arabic reply", "الساعه" in brain.handle("الساعة كام").text)
    check("back to english", "English" in brain.handle("speak english").text)

    print("fallback honesty")
    brain = fresh()
    reply = brain.handle("what is the capital of peru")
    check("says it does not know", "do not know" in reply.text, reply.text)
    check("does not invent an answer", "Lima" not in reply.text)

    print("wake word")
    check("detects wake word", heard_wake_word("jarvis what time is it"))
    check("strips wake word", strip_wake_word("jarvis what time is it") == "what time is it")
    check("ignores other speech", not heard_wake_word("what time is it"))

    print(f"\n{PASSED} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
