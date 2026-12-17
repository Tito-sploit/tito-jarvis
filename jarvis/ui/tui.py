"""Terminal front end, for machines with no display or no Qt."""

from __future__ import annotations

import sys
import threading
import time

CYAN = "\033[38;5;45m"
AMBER = "\033[38;5;214m"
GREEN = "\033[38;5;48m"
DIM = "\033[38;5;240m"
BOLD = "\033[1m"
RESET = "\033[0m"

BANNER = r"""
   ___  _ __            _   _   _
  / _ \| '__|         | | | | | |
 | (_) | |     _   _  | | | | | |  TITO JARVIS
  \___/|_|    (_) (_) |_| |_| |_|  offline voice core

"""


def run(app) -> int:
    app.bridge.on_partial = lambda text: None
    app.bridge.on_heard = lambda text: print(f"{AMBER}YOU    >{RESET} {text}")
    app.bridge.on_reply = lambda text: print(f"{CYAN}JARVIS >{RESET} {text}")
    app.bridge.on_state = lambda state: None
    app.bridge.on_status = lambda text: None
    app.on_exit = lambda: sys.exit(0)

    print(BANNER)
    print(f"{DIM}{app.status_line()}{RESET}")
    print(f"{DIM}type a command and press Enter. :l to talk, :q to quit, help for the list.{RESET}\n")
    while True:
        try:
            line = input(f"{AMBER}>{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            app.close()
            return 0
        if not line:
            continue
        if line in (":q", ":quit", "exit", "quit"):
            app.close()
            return 0
        if line in (":l", ":listen"):
            app.start_listening()
            time.sleep(0.2)
            continue
        app.handle_text(line)
        while app._state in ("thinking", "speaking"):
            time.sleep(0.1)
