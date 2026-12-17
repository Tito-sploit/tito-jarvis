#!/usr/bin/env python3
"""Download an offline speech model once, then never touch the network again.

Tito Jarvis ships without model files: they are 40 MB to 318 MB and belong to
the Vosk project, not to this repository. Run this once on a machine that has
internet, then the assistant works with the network off for good.

    python tools/fetch_models.py --list
    python tools/fetch_models.py --language en
    python tools/fetch_models.py --language ar
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://alphacephei.com/vosk/models"

MODELS = {
    "en": {
        "name": "vosk-model-small-en-us-0.15",
        "url": f"{BASE}/vosk-model-small-en-us-0.15.zip",
        "sha256": "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498",
        "label": "English (US), 40 MB, word error 9.9% on clean read speech",
    },
    "ar": {
        "name": "vosk-model-ar-mgb2-0.4",
        "url": f"{BASE}/vosk-model-ar-mgb2-0.4.zip",
        "sha256": "TBD",
        "label": "Arabic (MGB2 broadcast news), 318 MB, word error 16.4%",
    },
    "fr": {
        "name": "vosk-model-small-fr-0.22",
        "url": f"{BASE}/vosk-model-small-fr-0.22.zip",
        "sha256": "",
        "label": "French, 41 MB",
    },
}


def models_dir() -> Path:
    override = os.environ.get("TITO_JARVIS_HOME")
    root = Path(override).expanduser() if override else Path.home() / ".tito-jarvis"
    path = root / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _progress(done: int, total: int) -> None:
    if total <= 0:
        print(f"\r  {done / 1024 ** 2:6.1f} MB", end="", flush=True)
        return
    share = done / total
    bar = "#" * int(share * 32)
    print(f"\r  [{bar:<32}] {share * 100:5.1f}%  {done / 1024 ** 2:6.1f}/{total / 1024 ** 2:.1f} MB", end="", flush=True)


def download(entry: dict, destination: Path) -> Path:
    archive = destination / f"{entry['name']}.zip"
    if not archive.exists():
        print(f"downloading {entry['name']} ({entry['label']})")
        request = urllib.request.Request(entry["url"], headers={"User-Agent": "tito-jarvis-fetch"})
        with urllib.request.urlopen(request, timeout=60) as response, archive.open("wb") as handle:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                block = response.read(1024 * 64)
                if not block:
                    break
                handle.write(block)
                done += len(block)
                _progress(done, total)
        print()
    expected = entry.get("sha256") or ""
    if expected and expected != "TBD":
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if digest != expected:
            archive.unlink(missing_ok=True)
            raise SystemExit(f"checksum mismatch for {archive.name}: got {digest}, expected {expected}")
        print("  checksum verified")
    else:
        print("  no checksum published for this model, skipping verification")

    target = destination / entry["name"]
    if target.exists():
        print(f"  already extracted: {target}")
        return target
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(destination)
    print(f"  extracted to {target}")
    archive.unlink(missing_ok=True)
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fetch offline speech models for Tito Jarvis.")
    parser.add_argument("--language", "-l", action="append", default=[], help="en, ar, fr, or all")
    parser.add_argument("--list", action="store_true", help="show the models and stop")
    parser.add_argument("--dest", default="", help="where to put them (default: ~/.tito-jarvis/models)")
    args = parser.parse_args(argv)

    if args.list or not args.language:
        print("available offline models:")
        for key, entry in MODELS.items():
            print(f"  {key:<4} {entry['name']:<32} {entry['label']}")
        print("\nusage: python tools/fetch_models.py --language en")
        return 0

    wanted = []
    for item in args.language:
        if item == "all":
            wanted.extend(MODELS)
        elif item in MODELS:
            wanted.append(item)
        else:
            print(f"unknown language {item}, try --list", file=sys.stderr)
            return 2

    destination = Path(args.dest).expanduser() if args.dest else models_dir()
    destination.mkdir(parents=True, exist_ok=True)
    for key in dict.fromkeys(wanted):
        try:
            path = download(MODELS[key], destination)
        except Exception as exc:
            print(f"failed for {key}: {exc}", file=sys.stderr)
            return 1
        print(f"ready: {path}")
    print("\nDone. The assistant finds models in this folder automatically.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
