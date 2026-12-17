#!/usr/bin/env bash
# Build the Linux app folder and tarball.
#   bash build/build_linux.sh
set -euo pipefail

cd "$(dirname "$0")/.."
python3 -m pip install --quiet --upgrade pyinstaller
python3 -m PyInstaller --noconfirm --clean build/pyinstaller.spec
tar -czf dist/TitoJarvis-linux-x86_64.tar.gz -C dist TitoJarvis
echo
echo "built:"
ls -lh dist/TitoJarvis-linux-x86_64.tar.gz
echo "run it with: ./dist/TitoJarvis/TitoJarvis"
