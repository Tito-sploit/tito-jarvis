# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller recipe for Tito Jarvis, shared by the Linux and Windows builds.

    python -m PyInstaller --noconfirm build/pyinstaller.spec

Output lands in dist/TitoJarvis/ on both platforms. One folder, not one file:
a single-file build unpacks 200 MB of Qt to a temp folder on every start, which
turns a one-second launch into a ten-second one.
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - injected by PyInstaller
ENTRY = ROOT / "build" / "entry.py"

binaries = collect_dynamic_libs("vosk")
datas = collect_data_files("vosk")

hiddenimports = [
    "jarvis",
    "jarvis.cli",
    "jarvis.app",
    "jarvis.brain",
    "jarvis.brain.engine",
    "jarvis.brain.llm",
    "jarvis.voice",
    "jarvis.voice.audio",
    "jarvis.voice.stt",
    "jarvis.voice.tts",
    "jarvis.ui",
    "jarvis.ui.gui",
    "jarvis.ui.tui",
    "jarvis.doctor",
]

excludes = [
    "tkinter",
    "unittest",
    "pydoc_data",
    "test",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSvgWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PIL",
    "botocore",
    "boto3",
    "IPython",
    "matplotlib",
    "pandas",
    "numpy",
    "gi",
    "dbus",
    "apt_pkg",
    "cv2",
    "pytest",
]

a = Analysis(
    [str(ENTRY)],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

# Qt ships more than a voice assistant needs. Dropping QML, Quick, the virtual
# keyboard, PDF support, translations and unused plugins takes the bundle from
# about 150 MB to about 70 MB, which also makes the copy step at the end of the
# build several times faster on slow disks.
DROP_PARTS = (
    "PySide6/Qt/translations",
    "PySide6/Qt/qml",
    "PySide6/Qt/plugins/imageformats",
    "PySide6/Qt/plugins/iconengines",
    "PySide6/Qt/plugins/generic",
    "libQt6Qml",
    "libQt6Quick",
    "libQt6VirtualKeyboard",
    "libQt6Pdf",
    "libQt6EglFS",
    "libQt6EglFsKms",
    "libQt6Svg",
    "libQt6Designer",
    "libQt6Charts",
    "libQt6WebEngine",
)


def _keep(entry) -> bool:
    name = entry[0].replace("\\", "/")
    return not any(part in name for part in DROP_PARTS)


a.binaries = [entry for entry in a.binaries if _keep(entry)]
a.datas = [entry for entry in a.datas if _keep(entry)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TitoJarvis",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "build" / "icon.ico") if (ROOT / "build" / "icon.ico").exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="TitoJarvis",
)
