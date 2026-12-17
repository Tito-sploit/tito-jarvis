# Tito Jarvis 1.0.0

An offline voice assistant for Windows and Linux: you talk, it answers out loud,
and it never touches the network.

## Downloads

| Platform | File | How to run |
| --- | --- | --- |
| Windows 10/11 x64 | `TitoJarvis-windows-x64.zip` | unpack, run `TitoJarvis.exe` |
| Linux x86_64 | `TitoJarvis-linux-x86_64.tar.gz` | unpack, run `./TitoJarvis/TitoJarvis` |

## Before the first voice command

Speech output works out of the box on Windows. Everywhere else, one setup step:

- **Linux voice output:** `sudo apt install espeak-ng`
- **Voice input on either platform:** `python tools/fetch_models.py --language en`
  downloads the 40 MB offline recogniser model once. Windows can skip this and
  use the built-in dictation instead, if a speech language pack is installed.

Check the machine with `TitoJarvis --doctor`. It names the missing piece and the
command that fixes it.

## What it does

Time, date, arithmetic, timers, notes, system status, unit conversion, opening
apps and files, searching your home folder, and locking, restarting or shutting
down the machine after you confirm. English and Arabic commands are understood.

## What it does not do

No general knowledge, no web, no music, no email. Ask something outside its
tables and it says it does not know rather than guessing. The voice is the
operating system's voice.

## Notes

- Settings and history live in `~/.tito-jarvis/`. Delete that folder to forget
  everything.
- The Windows build is produced by GitHub Actions from this repository's
  `build/pyinstaller.spec`, so it matches the source exactly.
- MIT licensed.
