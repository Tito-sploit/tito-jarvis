"""Offline intent engine.

No network, no cloud, no model download required for this part: the assistant
matches what it hears against a table of intents and answers from local
information (clock, files, system counters, notes it keeps itself).

The rule that shapes the whole file: when the assistant does not know
something, it says so. It never guesses at a fact, never invents a number and
never claims an action it did not take.
"""

from __future__ import annotations

import ast
import ctypes
import datetime as dt
import json
import math
import os
import platform
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from ..config import Config, data_dir, log_path

ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
DIACRITICS = re.compile(r"[\u064B-\u0652\u0670\u0640]")
PUNCT = re.compile(r"[^\w\s\u0600-\u06FF.+*/%^()-]")

CONFIRM_WORDS = {"confirm", "yes", "yes please", "do it", "go ahead", "أيوه", "ايوه", "نعم", "اكد", "أكد", "تمام"}
DENY_WORDS = {"cancel", "no", "stop", "never mind", "ألغ", "الغ", "لا", "بلاش"}


@dataclass
class Reply:
    """What the assistant says back, and what the app should do about it."""

    text: str
    action: str = "none"  # none | exit | stop_speaking | refresh
    speak: str = ""
    data: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.speak:
            self.speak = self.text


def normalize(text: str) -> str:
    text = DIACRITICS.sub("", text.strip().lower())
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه")
    text = PUNCT.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _fmt_duration(seconds: float) -> str:
    seconds = int(seconds)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    parts = []
    if days:
        parts.append(f"{days} day" + ("s" if days != 1 else ""))
    if hours:
        parts.append(f"{hours} hour" + ("s" if hours != 1 else ""))
    if minutes and not days:
        parts.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    if not parts:
        parts.append(f"{secs} second" + ("s" if secs != 1 else ""))
    return ", ".join(parts)


# --------------------------------------------------------------------------
# safe arithmetic
# --------------------------------------------------------------------------

_MATH_NAMES = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "floor": math.floor,
    "ceil": math.ceil,
    "pi": math.pi,
    "e": math.e,
}

_ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Constant,
    ast.Call,
    ast.Name,
    ast.Load,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Pow,
    ast.Mod,
    ast.FloorDiv,
    ast.USub,
    ast.UAdd,
)


def safe_eval(expression: str) -> Optional[float]:
    """Evaluate arithmetic without letting the string run code."""
    expression = expression.replace("^", "**").replace("x", "*") if re.fullmatch(r"[\d\s.+\-*/%^()x]+", expression) else expression
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            return None
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _MATH_NAMES:
                return None
        if isinstance(node, ast.Name) and node.id not in _MATH_NAMES:
            return None
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            exponent = node.right
            if isinstance(exponent, ast.Constant) and isinstance(exponent.value, (int, float)) and abs(exponent.value) > 64:
                return None
    try:
        value = eval(compile(tree, "<math>", "eval"), {"__builtins__": {}}, dict(_MATH_NAMES))  # noqa: S307
    except (ZeroDivisionError, ValueError, OverflowError, TypeError):
        return None
    return value


# --------------------------------------------------------------------------
# system probes (standard library only)
# --------------------------------------------------------------------------

def _linux_meminfo() -> dict:
    info = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, rest = line.partition(":")
            info[key] = int(rest.strip().split()[0]) * 1024
    except OSError:
        pass
    return info


def _windows_meminfo() -> dict:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    try:
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
    except Exception:
        return {}
    return {"MemTotal": status.ullTotalPhys, "MemAvailable": status.ullAvailPhys}


def memory_usage() -> Optional[tuple]:
    """Return (used_bytes, total_bytes) or None when the platform hides it."""
    info = _windows_meminfo() if os.name == "nt" else _linux_meminfo()
    total = info.get("MemTotal")
    available = info.get("MemAvailable") or info.get("MemFree")
    if not total or not available:
        return None
    return total - available, total


def uptime_seconds() -> Optional[float]:
    if os.name == "nt":
        try:
            return ctypes.windll.kernel32.GetTickCount64() / 1000.0  # type: ignore[attr-defined]
        except Exception:
            return None
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError):
        return None


def battery_percent() -> Optional[int]:
    if os.name == "nt":
        class POWERSTATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("Reserved1", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]

        status = POWERSTATUS()
        try:
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):  # type: ignore[attr-defined]
                if status.BatteryLifePercent != 255:
                    return int(status.BatteryLifePercent)
        except Exception:
            return None
        return None
    for path in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        try:
            return int((path / "capacity").read_text().strip())
        except (OSError, ValueError):
            continue
    return None


def local_ip() -> str:
    # A UDP socket to a routable address sends no packets, it only asks the
    # kernel which interface it would use. Works with the network unplugged.
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


UNIT_TABLE = {
    "km": ("length", 1000.0),
    "kilometer": ("length", 1000.0),
    "kilometers": ("length", 1000.0),
    "m": ("length", 1.0),
    "meter": ("length", 1.0),
    "meters": ("length", 1.0),
    "cm": ("length", 0.01),
    "mm": ("length", 0.001),
    "mile": ("length", 1609.344),
    "miles": ("length", 1609.344),
    "ft": ("length", 0.3048),
    "foot": ("length", 0.3048),
    "feet": ("length", 0.3048),
    "inch": ("length", 0.0254),
    "inches": ("length", 0.0254),
    "kg": ("mass", 1.0),
    "kilo": ("mass", 1.0),
    "kilos": ("mass", 1.0),
    "g": ("mass", 0.001),
    "gram": ("mass", 0.001),
    "grams": ("mass", 0.001),
    "lb": ("mass", 0.45359237),
    "lbs": ("mass", 0.45359237),
    "pound": ("mass", 0.45359237),
    "pounds": ("mass", 0.45359237),
    "oz": ("mass", 0.028349523125),
    "kb": ("data", 1024.0),
    "mb": ("data", 1024.0 ** 2),
    "gb": ("data", 1024.0 ** 3),
    "tb": ("data", 1024.0 ** 4),
}


class Brain:
    """Turns a sentence into a reply. Pure local logic."""

    def __init__(self, config: Optional[Config] = None, on_event: Optional[Callable[[str, str], None]] = None):
        self.config = config or Config.load()
        self.on_event = on_event or (lambda kind, message: None)
        self.notes_path = data_dir() / "notes.json"
        self._pending: Optional[dict] = None
        self._timers: list = []
        self._llm = None

    # -- public ---------------------------------------------------------
    def handle(self, text: str) -> Reply:
        raw = text.strip()
        if not raw:
            return Reply("I did not catch that. Say it again?")
        norm = normalize(raw)
        reply = self._dispatch(norm, raw)
        self._log(raw, reply.text)
        return reply

    def shutdown(self) -> None:
        for timer in self._timers:
            timer.cancel()
        self._timers.clear()

    # -- routing --------------------------------------------------------
    def _dispatch(self, norm: str, raw: str) -> Reply:
        if self._pending:
            if norm in CONFIRM_WORDS or norm.startswith(("yes ", "confirm ")):
                pending, self._pending = self._pending, None
                return pending["run"]()
            if norm in DENY_WORDS or norm.startswith(("no ", "cancel ")):
                self._pending = None
                return Reply("Cancelled. Nothing was changed.")

        for pattern, handler in self._intents():
            if pattern.search(norm):
                reply = handler(norm, raw)
                if reply is not None:
                    return reply
        return self._fallback(raw)

    def _intents(self):
        return [
            (re.compile(r"\b(help|what can you do|what do you do|capabilities|commands)\b|بتعرف تعمل ايه|المساعده|الاوامر"), self._help),
            (re.compile(r"^(hi|hello|hey|yo|good morning|good evening|good afternoon)\b|^(اهلا|هاي|السلام عليكم|صباح الخير|مساء الخير)"), self._greeting),
            (re.compile(r"\b(who are you|what are you|your name)\b|انت مين|اسمك ايه"), self._identity),
            (re.compile(r"\b(who made you|who built you|who wrote you)\b|مين عملك|مين بنى|مين عمله"), self._creator),
            (re.compile(r"\b(what time|the time|time is it|current time)\b|الساعه كام|الوقت كام|كام الساعه"), self._time),
            (re.compile(r"\b(what.*(date|day)|today.?s date|what day is)\b|تاريخ النهارده|النهارده كام|اليوم كام|تاريخ اليوم"), self._date),
            (re.compile(r"\b(set|start|make)\b.{0,16}\btimer\b|\btimer\b.{0,16}\b(second|sec|minute|min|hour)|\bremind me in\b|ذكرني بعد|نبهني بعد|فكرني بعد"), self._timer),
            (re.compile(r"\b(add|write|take) (a )?note\b|\bnote that\b|^remember\b|سجل|اكتب ملاحظه|افتكر"), self._note_add),
            (re.compile(r"\b(list|show|read|what are)\b.{0,14}\bnotes\b|اقرا الملاحظات|اعرض الملاحظات|الملاحظات"), self._note_list),
            (re.compile(r"\b(clear|delete|erase|remove)\b.{0,14}\bnotes\b|امسح الملاحظات|احذف الملاحظات"), self._note_clear),
            (re.compile(r"\b(battery|power level)\b|البطاريه|الشحن"), self._battery),
            (re.compile(r"\b(memory|ram)\b|الرام|الذاكره"), self._memory),
            (re.compile(r"\b(disk|storage|free space|hard drive)\b|المساحه|الهارد|التخزين"), self._disk),
            (re.compile(r"\b(cpu|processor|cores?|load average)\b|المعالج"), self._cpu),
            (re.compile(r"\b(uptime|how long.*(up|running)|since when)\b|من امتى شغال|مده التشغيل"), self._uptime),
            (re.compile(r"\b(system status|status report|system check|how is the (system|machine|computer))\b|حاله الجهاز|حالة النظام"), self._status),
            (re.compile(r"\b(hostname|computer name|machine name)\b|اسم الجهاز"), self._hostname),
            (re.compile(r"\b(which os|operating system|what version of)\b|نظام التشغيل"), self._osinfo),
            (re.compile(r"\b(ip address|my ip|network address)\b|الاي بي|عنوان الشبكه"), self._ip),
            (re.compile(r"\b(convert|how many)\b.{0,40}\b(to|in)\b|حول"), self._convert),
            (re.compile(r"\b(flip a coin|toss a coin|heads or tails)\b|اقلب عمله"), self._coin),
            (re.compile(r"\b(roll|throw)\b.{0,10}\b(dice|die|d6|d20)\b|ارمي زهر"), self._dice),
            (re.compile(r"\brandom number\b|رقم عشوائي"), self._random_number),
            (re.compile(r"\b(open|launch|start|run)\b\s+\w|^(افتح|شغل)\b"), self._open),
            (re.compile(r"\b(find|search for|locate|where is)\b.{0,20}\b(file|folder|directory)?|دور على|فين ملف"), self._find_file),
            (re.compile(r"\b(shut ?down|power off|turn off the (pc|computer|machine))\b|اقفل الجهاز|اطفي الجهاز"), self._shutdown),
            (re.compile(r"\b(restart|reboot)\b.{0,14}\b(pc|computer|machine|system)?|اعمل ريستارت|اعد تشغيل"), self._restart),
            (re.compile(r"\b(lock)\b.{0,14}\b(screen|pc|computer|session)?|اقفل الشاشه"), self._lock),
            (re.compile(r"\b(speak|talk|reply|answer)\b.{0,12}\barabic\b|^(اتكلم|كلمني) عربي"), self._lang_ar),
            (re.compile(r"\b(speak|talk|reply|answer)\b.{0,12}\benglish\b|^(اتكلم|كلمني) انجليزي"), self._lang_en),
            (re.compile(r"\b(stop|quiet|silence|shut up|be quiet)\b|اسكت|بس كفايه|اهدى"), self._stop),
            (re.compile(r"\b(exit|quit|goodbye|bye|close|power down)\b|^سلام|مع السلامه|اقفل نفسك|خروج"), self._exit),
        ]

    # -- intents --------------------------------------------------------
    def _t(self, english: str, arabic: str) -> str:
        return arabic if self.config.language == "ar" else english

    def _help(self, norm: str, raw: str) -> Reply:
        lines = [
            "I run entirely on this machine, with the network off. Here is what I can do:",
            "clock and date, arithmetic, timers and reminders, notes, system status "
            "(battery, memory, disk, CPU, uptime, host name, local IP), unit conversion, "
            "opening apps and files, searching your home folder for a file, and locking, "
            "restarting or shutting down this computer after you confirm.",
            "I cannot answer general knowledge questions offline, look anything up on the "
            "internet, or play music and video for you. Say \"stop\" to cut me off, "
            "\"speak Arabic\" to switch language, or \"exit\" to close.",
        ]
        if self.config.language == "ar":
            lines = [
                "انا شغال على الجهاز ده بس، من غير نت. اقدر اعمل:",
                "الساعه والتاريخ، الحساب، مؤقتات وتنبيهات، ملاحظات، حاله الجهاز (البطاريه، "
                "الرام، الهارد، المعالج، مده التشغيل، اسم الجهاز، الاي بي المحلي)، تحويل وحدات، "
                "فتح برامج وملفات، البحث عن ملف في فولدر المستخدم، وقفل او ريستارت او اطفاء "
                "الجهاز بعد ما تأكد.",
                "مش اقدر اجاوب على اسئله عامه من غير نت، ولا ادور على حاجه على الانترنت، ولا "
                "اشغل موسيقى او فيديو. قول \"اسكت\" عشان اوقف، و\"اتكلم انجليزي\" عشان اغير اللغة.",
            ]
        return Reply(" ".join(lines))

    def _greeting(self, norm: str, raw: str) -> Reply:
        hour = dt.datetime.now().hour
        part = "morning" if hour < 12 else ("afternoon" if hour < 18 else "evening")
        if self.config.language == "ar":
            return Reply("تحت امرك. اقولي عايز ايه.")
        return Reply(f"Good {part}. Systems are local and online. What do you need?")

    def _identity(self, norm: str, raw: str) -> Reply:
        return Reply(
            self._t(
                "I am Tito Jarvis, a voice assistant that runs on your machine with no "
                "network connection. I am named after the assistant in the films, but I am "
                "not that character: I answer from local information only, and I tell you "
                "when I do not know something.",
                "انا تيتو جارفيس، مساعد صوتي بيشتغل على جهازك من غير انترنت. الاسم من الفيلم، "
                "بس انا مش الشخصيه دي: بجاوب من معلومات محليه بس، وبقولك لو مش عارف.",
            )
        )

    def _creator(self, norm: str, raw: str) -> Reply:
        return Reply(
            self._t(
                "I was built by Titosploit as an offline desktop assistant: Python, a local "
                "intent engine, an offline speech recogniser and the system's own voice.",
                "عملني Titosploit كمساعد مكتبي اوفلاين: بايثون، محرك اوامر محلي، تعرف صوت "
                "اوفلاين، وصوت النظام نفسه.",
            )
        )

    def _time(self, norm: str, raw: str) -> Reply:
        now = dt.datetime.now().astimezone()
        spoken = now.strftime("%I:%M %p").lstrip("0")
        if self.config.language == "ar":
            return Reply(f"الساعه دلوقتي {now.strftime('%H:%M')} بالتوقيت المحلي.", f"الساعه دلوقتي {now.strftime('%H:%M')}")
        return Reply(f"It is {spoken}, local time ({now.tzname() or 'system time zone'}).")

    def _date(self, norm: str, raw: str) -> Reply:
        now = dt.datetime.now()
        if self.config.language == "ar":
            return Reply(f"النهارده {now.strftime('%A %d %B %Y')}.")
        return Reply(f"Today is {now.strftime('%A, %d %B %Y')}.")

    def _timer(self, norm: str, raw: str) -> Reply:
        amount, unit = None, None
        match = re.search(r"(\d+(?:\.\d+)?)\s*(second|sec|s|minute|min|m|hour|h|دقيقه|دقايق|ثانيه|ثواني|ساعه|ساعات)\b", norm)
        if match:
            amount = float(match.group(1))
            unit = match.group(2)
        if amount is None:
            return Reply("How long should the timer run? Say something like \"timer 5 minutes\".")
        factors = {
            "second": 1, "sec": 1, "s": 1, "ثانيه": 1, "ثواني": 1,
            "minute": 60, "min": 60, "m": 60, "دقيقه": 60, "دقايق": 60,
            "hour": 3600, "h": 3600, "ساعه": 3600, "ساعات": 3600,
        }
        seconds = amount * factors.get(unit, 60)
        if seconds <= 0 or seconds > 86400:
            return Reply("That length is outside what I will run. Keep timers under 24 hours.")

        def fire() -> None:
            self.on_event("timer", f"Timer finished. {_fmt_duration(seconds)} are up.")

        timer = threading.Timer(seconds, fire)
        timer.daemon = True
        timer.start()
        self._timers.append(timer)
        return Reply(f"Timer set for {_fmt_duration(seconds)}. I will speak up when it ends.")

    def _note_add(self, norm: str, raw: str) -> Reply:
        body = re.sub(
            r"^(please\s+)?(add|write|take)\s+(a\s+)?note\s*(that\s+)?|^(note that|remember)\s+|^(سجل|اكتب ملاحظه|افتكر)\s*",
            "",
            raw,
            flags=re.I,
        ).strip(" :.-")
        if not body:
            return Reply("What should the note say?")
        notes = self._load_notes()
        notes.append({"text": body, "at": dt.datetime.now().isoformat(timespec="seconds")})
        self._save_notes(notes)
        return Reply(f"Noted: {body}. That is {len(notes)} note{'s' if len(notes) != 1 else ''} saved.")

    def _note_list(self, norm: str, raw: str) -> Reply:
        notes = self._load_notes()
        if not notes:
            return Reply("You have no notes yet. Say \"note that ...\" and I will keep it.")
        recent = notes[-5:]
        listed = "; ".join(f"{i + 1}. {n['text']}" for i, n in enumerate(recent))
        prefix = f"You have {len(notes)} notes." if len(notes) <= 5 else f"You have {len(notes)} notes. The last five:"
        return Reply(f"{prefix} {listed}", data={"notes": notes})

    def _note_clear(self, norm: str, raw: str) -> Reply:
        notes = self._load_notes()
        if not notes:
            return Reply("There are no notes to clear.")

        def run() -> Reply:
            self._save_notes([])
            return Reply(f"Deleted all {len(notes)} notes.")

        if not self.config.confirm_destructive:
            return run()
        self._pending = {"run": run}
        return Reply(f"This deletes all {len(notes)} notes. Say confirm to go ahead, or cancel.")

    def _battery(self, norm: str, raw: str) -> Reply:
        level = battery_percent()
        if level is None:
            return Reply("This machine does not report a battery, so there is nothing to read.")
        return Reply(f"Battery is at {level} percent.")

    def _memory(self, norm: str, raw: str) -> Reply:
        usage = memory_usage()
        if not usage:
            return Reply("This system does not expose memory counters in a way I can read.")
        used, total = usage
        pct = used / total * 100
        return Reply(f"Memory: {used / 1024 ** 3:.1f} of {total / 1024 ** 3:.1f} GB in use, {pct:.0f} percent.")

    def _disk(self, norm: str, raw: str) -> Reply:
        try:
            usage = shutil.disk_usage(Path.home())
        except OSError:
            return Reply("I could not read the disk counters.")
        free, total = usage.free, usage.total
        return Reply(f"Home disk: {free / 1024 ** 3:.1f} GB free of {total / 1024 ** 3:.1f} GB.")

    def _cpu(self, norm: str, raw: str) -> Reply:
        cores = os.cpu_count() or 1
        try:
            load = os.getloadavg()[0]
            return Reply(f"{cores} logical cores, load average {load:.2f} over the last minute.")
        except (AttributeError, OSError):
            return Reply(f"{cores} logical cores. This platform does not report a load average.")

    def _uptime(self, norm: str, raw: str) -> Reply:
        seconds = uptime_seconds()
        if seconds is None:
            return Reply("I cannot read the uptime on this platform.")
        return Reply(f"This machine has been up for {_fmt_duration(seconds)}.")

    def _status(self, norm: str, raw: str) -> Reply:
        parts = []
        usage = memory_usage()
        if usage:
            used, total = usage
            parts.append(f"memory {used / 1024 ** 3:.1f} of {total / 1024 ** 3:.1f} GB")
        try:
            disk = shutil.disk_usage(Path.home())
            parts.append(f"disk {disk.free / 1024 ** 3:.1f} GB free")
        except OSError:
            pass
        seconds = uptime_seconds()
        if seconds is not None:
            parts.append(f"up {_fmt_duration(seconds)}")
        level = battery_percent()
        if level is not None:
            parts.append(f"battery {level} percent")
        parts.append(f"host {socket.gethostname()}")
        return Reply("System status: " + ", ".join(parts) + ".")

    def _hostname(self, norm: str, raw: str) -> Reply:
        return Reply(f"This machine is called {socket.gethostname()}.")

    def _osinfo(self, norm: str, raw: str) -> Reply:
        return Reply(
            f"{platform.system()} {platform.release()}, {platform.machine()}, "
            f"Python {platform.python_version()}."
        )

    def _ip(self, norm: str, raw: str) -> Reply:
        return Reply(f"The local network address of this machine is {local_ip()}. I cannot see the public address without the internet.")

    def _convert(self, norm: str, raw: str) -> Reply:
        match = re.search(r"(-?\d+(?:\.\d+)?)\s*([a-z]+)\s*(?:to|in|->)\s*([a-z]+)", norm)
        if not match:
            return Reply("Say it as a conversion, for example \"convert 10 km to miles\".")
        value, src, dst = float(match.group(1)), match.group(2), match.group(3)
        if src in ("c", "celsius") and dst in ("f", "fahrenheit"):
            return Reply(f"{value:g} Celsius is {value * 9 / 5 + 32:.1f} Fahrenheit.")
        if src in ("f", "fahrenheit") and dst in ("c", "celsius"):
            return Reply(f"{value:g} Fahrenheit is {(value - 32) * 5 / 9:.1f} Celsius.")
        if src in UNIT_TABLE and dst in UNIT_TABLE:
            src_family, src_factor = UNIT_TABLE[src]
            dst_family, dst_factor = UNIT_TABLE[dst]
            if src_family != dst_family:
                return Reply(f"{src} measures {src_family} and {dst} measures {dst_family}, so they do not convert.")
            return Reply(f"{value:g} {src} is {value * src_factor / dst_factor:.4g} {dst}.")
        return Reply(f"I do not have a conversion for {src} to {dst}.")

    def _coin(self, norm: str, raw: str) -> Reply:
        return Reply(f"{random.choice(['Heads', 'Tails'])}.")

    def _dice(self, norm: str, raw: str) -> Reply:
        sides = 20 if "d20" in norm else 6
        return Reply(f"You rolled {random.randint(1, sides)} on a {sides}-sided die.")

    def _random_number(self, norm: str, raw: str) -> Reply:
        match = re.search(r"between\s+(-?\d+)\s+and\s+(-?\d+)", norm)
        low, high = (int(match.group(1)), int(match.group(2))) if match else (1, 100)
        if low > high:
            low, high = high, low
        return Reply(f"{random.randint(low, high)}.")

    def _open(self, norm: str, raw: str) -> Reply:
        target = re.sub(r"^(please\s+)?(open|launch|start|run)\s+|^(افتح|شغل)\s+", "", raw, flags=re.I).strip(" .")
        if not target:
            return Reply("Open what?")
        path = Path(target).expanduser()
        if path.exists():
            try:
                _open_path(path)
                return Reply(f"Opening {path.name}.")
            except OSError as exc:
                return Reply(f"I could not open that: {exc}")
        executable = shutil.which(target.split()[0])
        if executable:
            try:
                subprocess.Popen([executable], close_fds=True)  # noqa: S603 - explicit user request, no shell
                return Reply(f"Started {Path(executable).name}.")
            except OSError as exc:
                return Reply(f"I found {target} but could not start it: {exc}")
        alias = _app_alias(target)
        if alias:
            try:
                subprocess.Popen(alias, close_fds=True)  # noqa: S603
                return Reply(f"Started {target}.")
            except OSError as exc:
                return Reply(f"I could not start {target}: {exc}")
        return Reply(f"I could not find an app or file called {target} on this machine.")

    def _find_file(self, norm: str, raw: str) -> Reply:
        query = re.sub(
            r"^(please\s+)?(find|search for|locate|where is)\s+(the\s+)?(file|folder|directory)?\s*|^(دور على|فين ملف)\s*",
            "",
            raw,
            flags=re.I,
        ).strip(" ?.")
        if len(query) < 2:
            return Reply("What name should I look for?")
        matches, scanned = search_home(query)
        if not matches:
            return Reply(f"No file or folder matching {query} in your home folder. I scanned {scanned} entries.")
        listing = "; ".join(str(p) for p in matches[:5])
        more = "" if len(matches) <= 5 else f" and {len(matches) - 5} more"
        return Reply(f"Found {len(matches)} match{'es' if len(matches) != 1 else ''}: {listing}{more}.",
                     data={"paths": [str(p) for p in matches]})

    def _shutdown(self, norm: str, raw: str) -> Reply:
        return self._destructive("shut this computer down", _shutdown_command)

    def _restart(self, norm: str, raw: str) -> Reply:
        return self._destructive("restart this computer", _restart_command)

    def _lock(self, norm: str, raw: str) -> Reply:
        return self._destructive("lock the screen", _lock_command)

    def _destructive(self, description: str, command: Callable[[], list]) -> Reply:
        def run() -> Reply:
            try:
                subprocess.Popen(command(), close_fds=True)  # noqa: S603
            except OSError as exc:
                return Reply(f"I could not {description}: {exc}")
            return Reply(f"On it: I will {description} now.")

        if not self.config.confirm_destructive:
            return run()
        self._pending = {"run": run}
        return Reply(f"That will {description}. Say confirm to go ahead, or cancel.")

    def _lang_ar(self, norm: str, raw: str) -> Reply:
        self.config.language = "ar"
        self.config.save()
        return Reply("تمام، هكلمك عربي من دلوقتي.", "تمام، هكلمك عربي من دلوقتي.")

    def _lang_en(self, norm: str, raw: str) -> Reply:
        self.config.language = "en"
        self.config.save()
        return Reply("Switching to English.")

    def _stop(self, norm: str, raw: str) -> Reply:
        return Reply("Stopping.", action="stop_speaking", speak="")

    def _exit(self, norm: str, raw: str) -> Reply:
        return Reply(self._t("Shutting down. Goodbye.", "تمام، بقفل. سلام."), action="exit")

    def _fallback(self, raw: str) -> Reply:
        llm_reply = self._ask_local_model(raw)
        if llm_reply:
            return Reply(llm_reply, data={"source": "local-model"})
        if ARABIC_RE.search(raw):
            return Reply(
                "مش عارف اجاوب على ده من غير نت. اقدر اساعدك في الوقت والتاريخ والحساب "
                "والمؤقتات والملاحظات وحاله الجهاز والملفات. قول \"مساعده\" للقايمه."
            )
        return Reply(
            "I do not know that offline. I can handle time, date, arithmetic, timers, "
            "notes, system status, files and apps. Say \"help\" for the full list."
        )

    # -- optional local language model ----------------------------------
    def _ask_local_model(self, raw: str) -> Optional[str]:
        """Use a local Tito AI checkpoint if the user installed one.

        This is a hook, not a dependency: with no model installed the assistant
        answers from its intent table and says when it does not know.
        """
        if self._llm is None:
            try:
                from .llm import LocalModel

                self._llm = LocalModel.from_environment()
            except Exception:
                self._llm = False
        if not self._llm:
            return None
        try:
            return self._llm.complete(raw)  # type: ignore[union-attr]
        except Exception:
            return None

    # -- notes -----------------------------------------------------------
    def _load_notes(self) -> list:
        try:
            return json.loads(self.notes_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _save_notes(self, notes: list) -> None:
        self.notes_path.write_text(json.dumps(notes, indent=2, ensure_ascii=False), encoding="utf-8")

    def _log(self, heard: str, said: str) -> None:
        try:
            with log_path().open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "at": dt.datetime.now().isoformat(timespec="seconds"),
                    "heard": heard,
                    "said": said,
                }, ensure_ascii=False) + "\n")
        except OSError:
            pass


# --------------------------------------------------------------------------
# platform helpers
# --------------------------------------------------------------------------

def _open_path(path: Path) -> None:
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)], close_fds=True)  # noqa: S603,S607
    else:
        subprocess.Popen(["xdg-open", str(path)], close_fds=True)  # noqa: S603,S607


def _app_alias(name: str) -> Optional[list]:
    name = name.lower().strip()
    table = {
        "terminal": {"linux": ["x-terminal-emulator"], "win": ["cmd", "/c", "start", "cmd"]},
        "browser": {"linux": ["xdg-open", "https://"], "win": ["cmd", "/c", "start", ""]},
        "files": {"linux": ["xdg-open", str(Path.home())], "win": ["explorer", str(Path.home())]},
        "file manager": {"linux": ["xdg-open", str(Path.home())], "win": ["explorer", str(Path.home())]},
        "calculator": {"linux": ["gnome-calculator"], "win": ["calc"]},
        "settings": {"linux": ["gnome-control-center"], "win": ["cmd", "/c", "start", "ms-settings:"]},
    }
    entry = table.get(name)
    if not entry:
        return None
    if name == "browser":
        return None
    return entry["win"] if os.name == "nt" else entry["linux"]


def _shutdown_command() -> list:
    if os.name == "nt":
        return ["shutdown", "/s", "/t", "5"]
    return ["systemctl", "poweroff"]


def _restart_command() -> list:
    if os.name == "nt":
        return ["shutdown", "/r", "/t", "5"]
    return ["systemctl", "reboot"]


def _lock_command() -> list:
    if os.name == "nt":
        return ["rundll32.exe", "user32.dll,LockWorkStation"]
    return ["loginctl", "lock-session"]


SKIP_DIRS = {".git", "node_modules", "__pycache__", ".cache", ".venv", "venv", ".mozilla", ".config"}


def search_home(query: str, limit: int = 5, max_entries: int = 30000) -> tuple:
    """Bounded substring search under the home folder. Never raises."""
    needle = query.lower()
    matches: list = []
    scanned = 0
    home = Path.home()
    try:
        for root, dirs, files in os.walk(home):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for name in dirs + files:
                scanned += 1
                if scanned > max_entries:
                    return matches, scanned
                if needle in name.lower():
                    matches.append(Path(root) / name)
                    if len(matches) >= limit:
                        return matches, scanned
    except OSError:
        pass
    return matches, scanned
