#!/usr/bin/env bash
# Pravi samostalan Linux binarni fajl (PortBvPdf) preko PyInstaller-a.
# Pokrenuti iz KORENA repozitorijuma: ./build/linux/build.sh
#
# GTK3 (gi/PyGObject, cairo) MORA biti dostupan preko sistemskog Python-a
# (apt install python3-gi gir1.2-gtk-3.0 python3-gi-cairo) — zato se
# virtuelno okruženje ovde pravi sa --system-site-packages, da PyInstaller
# može da nađe i upakuje te module.
set -euo pipefail
cd "$(dirname "$0")/../.."

VENV_DIR=".build-venv-linux"
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv --system-site-packages "$VENV_DIR"
fi
source "$VENV_DIR/bin/activate"
pip install --upgrade pip >/dev/null
pip install -r requirements.txt pyinstaller

pyinstaller --noconfirm --onefile --windowed --name PortBvPdf \
    --distpath build/linux/dist \
    --workpath build/linux/work \
    --specpath build/linux \
    gui.py

echo
echo "Gotovo: build/linux/dist/PortBvPdf"
