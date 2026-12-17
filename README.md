# Tito Jarvis

A voice assistant that runs on your own computer, with the network cable pulled
out. You talk, it answers out loud, and nothing leaves the machine.

Desktop builds for **Windows** and **Linux**, one codebase, no cloud service, no
API key, no account.

![Tito Jarvis answering a question](docs/screenshot.png)

## What it actually is

A small, honest assistant with an interface styled after the JARVIS of the
films:

- a reactor-style visualiser that reacts while it listens and while it speaks
- speech in through an offline recogniser (Vosk, or Windows' own dictation)
- speech out through the system voice (SAPI on Windows, eSpeak NG on Linux)
- an intent engine written for this app: clock, arithmetic, timers, notes,
  system status, unit conversion, opening apps, finding files, locking or
  shutting the machine down after you confirm
- everything logged locally, in `~/.tito-jarvis/`

## What it is not

It is not the JARVIS from the films, and it is not a ChatGPT you can unplug.

- It has **no general knowledge** offline. Ask it the capital of Peru and it
  says it does not know. That is deliberate: it would rather say nothing than
  invent an answer.
- It does **not** browse, send email, play music, or control your smart home.
- Its voice is the operating system's voice. On Windows that is decent. On
  Linux, eSpeak NG sounds robotic by design.
- Speech recognition quality depends entirely on the model you download. The
  small English model mishears names and accents; a bigger model does better
  and needs more memory.

If you want a language model brain instead of the intent table, there is a hook
for the [Tito AI](https://github.com/Tito-sploit/tito-ai) checkpoint you train
yourself. It is optional and off by default.

## Requirements

| | Windows | Linux |
| --- | --- | --- |
| Python (source install) | 3.9 or newer | 3.9 or newer |
| Voice output | built in (SAPI) | `espeak-ng` package |
| Speech input | Windows speech language pack, or Vosk | Vosk model |
| Microphone | any | any (ALSA or PulseAudio) |

Nothing above needs internet at run time. Two things need one download, once:
the Python packages, and the speech model.

## Quick start

### Linux

```bash
git clone https://github.com/Tito-sploit/tito-jarvis.git
cd tito-jarvis
python3 -m pip install -r requirements.txt
sudo apt install espeak-ng                 # voice output
python3 tools/fetch_models.py --language en # 40 MB, once
python3 -m jarvis
```

Or unpack the prebuilt bundle from the release page and run `./TitoJarvis`.

### Windows

Download `TitoJarvis-windows-x64.zip` from the release page, unpack it, run
`TitoJarvis.exe`. Windows speech output works immediately.

For voice input, either:

- install a speech language pack (Settings, Time and language, Speech, Add
  voices) and let the app use Windows dictation, or
- run `python tools\fetch_models.py --language en` once and let the app use Vosk.

From source: `python -m pip install -r requirements.txt` then
`python -m jarvis`.

### Check what works on your machine

```bash
python -m jarvis --doctor
```

It prints one line per capability with the exact command to fix anything
missing, for example `sudo apt install espeak-ng` or
`python tools/fetch_models.py --language en`. No silent failures: if the
assistant cannot hear you, it says which piece is absent instead of pretending.

## Using it

Type in the box at the bottom, or press **F2** (or the LISTEN button) and talk.
**Esc** stops it mid-sentence.

With the wake word on (the default) you can say *"Jarvis, what time is it"* in
one breath, or say *"Jarvis"* and then your command.

Things it understands:

| Say | It does |
| --- | --- |
| `what time is it` / `الساعة كام` | local time |
| `what is the date` | today's date |
| `system status` | memory, disk, uptime, battery, host name |
| `memory`, `disk`, `cpu`, `uptime`, `battery`, `my ip` | one counter each |
| `set a timer for 10 minutes` | speaks up when it ends |
| `note that the printer needs paper`, `list my notes`, `clear notes` | local notes file |
| `convert 12 km to miles` | length, mass, data, Celsius and Fahrenheit |
| `open firefox`, `open /home/you/report.pdf` | launches an app or a file |
| `find file budget` | bounded search of your home folder |
| `flip a coin`, `roll a dice`, `random number between 1 and 50` | chance |
| `lock the screen`, `restart`, `shut down` | asks you to confirm first |
| `speak Arabic`, `speak English` | switches reply language |
| `stop` | stops speaking |
| `help` | the list above |

## Building the installers

Both builds come from the same recipe, `build/pyinstaller.spec`:

```bash
# Linux
bash build/build_linux.sh
# produces dist/TitoJarvis/ and dist/TitoJarvis-linux-x86_64.tar.gz

# Windows
build\build_windows.bat
# produces dist\TitoJarvis\TitoJarvis.exe and dist\TitoJarvis-windows-x64.zip
```

A single-folder build is used on purpose. A one-file executable unpacks about
200 MB of Qt to a temporary folder on every launch, which turns a one-second
start into a ten-second one.

The Windows zip published on the release page is built by GitHub Actions on
`windows-latest` from this same spec, so it is reproducible from the repository
without a Windows machine.

## How it is put together

```
jarvis/
  cli.py           command line entry: run, --doctor, --simulate, --transcribe
  app.py           state machine: idle, listening, thinking, speaking
  config.py        settings in ~/.tito-jarvis/config.json
  doctor.py        capability report with exact fixes
  brain/engine.py  intent table, safe arithmetic, system probes, notes, timers
  brain/llm.py     optional hook to a local Tito AI checkpoint
  voice/audio.py   microphone capture: sounddevice, arecord, or ffmpeg
  voice/stt.py     Vosk streaming recogniser, Windows SAPI dictation
  voice/tts.py     SAPI, eSpeak NG, speech-dispatcher, Pico, pyttsx3, console
  ui/gui.py        Qt window, arc reactor painter, transcript
  ui/tui.py        terminal front end for machines without a display
tools/fetch_models.py   one-time model download with checksum verification
tools/make_icon.py      renders the icon from the reactor itself
tests/test_brain.py     the intent engine, without a microphone or a screen
```

Design rules worth knowing:

- **No shell with user text.** Apps and files are opened with argument lists,
  never by pasting your sentence into a shell.
- **Arithmetic is parsed, not evaluated blindly.** `safe_eval` walks the syntax
  tree and refuses anything that is not a number or a whitelisted function.
- **Destructive actions ask first.** Shutdown, restart, lock and clearing notes
  wait for you to say "confirm".
- **Threads, not blocking calls.** Recognition, thinking and speaking each run
  in the background so the window never freezes.

## Testing it yourself

```bash
python tests/test_brain.py                      # 33 checks, no hardware needed
python -m jarvis --simulate "what time is it"   # one answer, printed
python -m jarvis --record-sample speech.wav     # 4 seconds from the microphone
python -m jarvis --transcribe speech.wav        # what the recogniser heard
python -m jarvis --say "systems online"         # the voice engine alone
```

## Privacy

- No network calls at run time. The only download is `fetch_models.py`, which
  you run yourself.
- Everything the assistant hears and answers is written to
  `~/.tito-jarvis/history.jsonl` on your disk, and nowhere else. Delete the file
  or the whole folder to forget it.
- The microphone is opened only while the LISTEN button, F2, or the hands-free
  loop is active.

## Known limits

- English and Arabic intents are understood; the Arabic recogniser model is
  318 MB and less accurate than the English one.
- Vosk models are downloaded, not bundled. Without one, the app still runs but
  you type instead of talking, and the doctor says so.
- On Linux the assistant needs `espeak-ng`; without it there is no voice, only
  text.
- The visualiser is honest about what it measures: the bars follow the real
  microphone level while listening, and a synthetic envelope while speaking,
  because there is no cheap way to read back what the sound card is playing.

## License

MIT, see [LICENSE](LICENSE). Built by [Titosploit](https://github.com/Tito-sploit).
