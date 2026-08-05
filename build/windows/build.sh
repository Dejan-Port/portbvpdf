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
# PyMuPDF nema mingw64 pacman paket, a pokušaj da ga pip sam kompajlira iz
# izvora upada u beskonačnu petlju (cmake/ninja/swig pokušavaju da izgrade
# jedni druge) — jer MSYS2-ov Python prijavljuje drugačiji "platform tag"
# (mingw) od standardnog win_amd64 CPython-a za koji PyMuPDF objavljuje
# gotove wheel-ove. Zato se ovde ručno preuzima zvanični win_amd64 wheel
# (cp310-abi3, forward-kompatibilan i sa novijim Python verzijama) i
# instalira direktno, zaobilazeći proveru tag-a.
# `pip install` ne prihvata ovaj wheel jer proverava da li se "tag" u
# imenu fajla poklapa sa trenutnim interpreterom (mingw != win_amd64), i
# to odbijanje nema pip flag da se zaobiđe za install (samo za download).
# Zato se wheel (koji je samo zip arhiva) ručno raspakuje direktno u
# site-packages, potpuno mimo pip-ove provere.
PYMUPDF_WHEEL_DIR="$(mktemp -d)"
pip download --no-deps --only-binary=:all: \
    --python-version 310 --implementation cp --abi cp310 --platform win_amd64 \
    -d "$PYMUPDF_WHEEL_DIR" "pymupdf>=1.24"
SITE_PACKAGES="$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
python -c "
import glob, sys, zipfile
wheel = glob.glob(sys.argv[1] + '/pymupdf-*.whl')[0]
zipfile.ZipFile(wheel).extractall(sys.argv[2])
" "$PYMUPDF_WHEEL_DIR" "$SITE_PACKAGES"
rm -rf "$PYMUPDF_WHEEL_DIR"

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
