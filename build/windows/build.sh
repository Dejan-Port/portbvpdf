#!/usr/bin/env bash
# Pravi samostalan Windows .exe preko PyInstaller-a.
# Pokrenuti iz KORENA repozitorijuma, UNUTAR MSYS2 MinGW64 terminala
# (videti build/windows/README.md za pripremu okruženja):
#   bash build/windows/build.sh
#
# Za razliku od Linux build.sh, ovde se NE pravi python venv — MSYS2
# MinGW64 Python VEĆ dolazi sa GTK3/PyGObject instaliranim preko pacman-a
# (videti README.md), pa je dovoljno instalirati preostale pip pakete
# direktno u taj Python.
set -euo pipefail
cd "$(dirname "$0")/../.."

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
