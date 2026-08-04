#!/usr/bin/env bash
# Pravi samostalan Windows .exe preko PyInstaller-a.
# Pokrenuti iz KORENA repozitorijuma, UNUTAR MSYS2 MinGW64 terminala
# (videti build/windows/README.md za pripremu okruženja):
#   bash build/windows/build.sh
#
# MSYS2 MinGW64 Python je (kao i sistemski Python na Linux-u) "externally
# managed" (PEP 668) — direktan `pip install` odbija sa greškom. Zato se
# ovde, isto kao u Linux build.sh, pravi venv sa --system-site-packages,
# da PyInstaller i dalje vidi pacman-instalirani GTK3/PyGObject, a pip
# može da instalira pymupdf/pyinstaller bez greške.
set -euo pipefail
cd "$(dirname "$0")/../.."

VENV_DIR=".build-venv-windows"
if [ ! -d "$VENV_DIR" ]; then
    python -m venv --system-site-packages "$VENV_DIR"
fi
if [ -f "$VENV_DIR/Scripts/activate" ]; then
    source "$VENV_DIR/Scripts/activate"
else
    source "$VENV_DIR/bin/activate"
fi
pip install --upgrade pip
pip install -r requirements.txt pyinstaller

pyinstaller --noconfirm --onefile --windowed --name PortBvPdf \
    --distpath build/windows/dist \
    --workpath build/windows/work \
    --specpath build/windows \
    gui.py

echo
echo "Gotovo: build/windows/dist/PortBvPdf.exe"
echo "Ako GUI izgleda 'golo' (bez teme/ikonica) — videti napomenu o"
echo "--add-data u build/windows/README.md."
