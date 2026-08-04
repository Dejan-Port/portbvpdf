# Windows build (priprema — NIJE testirano na pravoj Windows mašini)

GTK3 + PyGObject na Windows-u se ne instalira preko običnog pip-a (nema
sistemski GTK kao na Linux-u) — standardan način je preko **MSYS2**
(mingw64 okruženje), koje nosi sopstveni Python + GTK3 + PyGObject paket.

## Priprema (jednom)

1. Instalirati [MSYS2](https://www.msys2.org/).
2. Otvoriti **MSYS2 MinGW64** terminal (NE običan MSYS2 terminal — mora
   mingw64 varijanta zbog 64-bit GTK paketa).
3. Instalirati zavisnosti:
   ```
   pacman -S mingw-w64-x86_64-python \
             mingw-w64-x86_64-python-pip \
             mingw-w64-x86_64-python-gobject \
             mingw-w64-x86_64-gtk3 \
             mingw-w64-x86_64-python-pillow \
             mingw-w64-x86_64-python-numpy
   ```
   (`numpy` se instalira preko pacman-a, ne preko pip-a — MSYS2 Python nema
   isti "platform tag" kao standardni Windows Python pa pip ume da pokuša
   da ga kompajlira iz izvora umesto da uzme gotov wheel; pacman paket to
   zaobilazi.)

Ne treba ništa dalje instalirati preko pip-a ručno — build skripta (dole)
sama pravi venv, uzima PyMuPDF preko trika opisanog ispod, i instalira
pyinstaller.

## Build

Iz korena repozitorijuma, u MSYS2 MinGW64 terminalu:
```
bash build/windows/build.sh
```
Skripta pravi Python venv (`.build-venv-windows`) sa
`--system-site-packages` (da vidi pacman-instalirani GTK3/PyGObject) i u
njemu instalira pymupdf/numpy/pyinstaller preko pip-a, pa pokreće
PyInstaller `--onefile --windowed`.

Rezultat: `build/windows/dist/PortBvPdf.exe`

## Poznati rizici (nije provereno)

- **PyMuPDF nema mingw64 pacman paket**, a MSYS2 Python prijavljuje drugačiji
  "platform tag" (mingw) od standardnog win_amd64 CPython-a, pa običan
  `pip install pymupdf` na ovom Python-u ne nalazi gotov wheel i pokušava
  da ga kompajlira iz izvora — što upada u beskonačnu petlju (cmake/ninja/
  swig pokušavaju da izgrade jedni druge) jer ni njima nema gotovih
  wheel-ova za ovaj tag. Build skripta zato ručno preuzima zvanični
  win_amd64 wheel (cp310-abi3, forward-kompatibilan i sa novijim Python
  verzijama) i instalira ga direktno, zaobilazeći proveru tag-a. Ovo je
  eksperimentalno — ako pri pokretanju aplikacije `import fitz`
  (PyMuPDF) baci grešku o nedostajućem DLL-u, verovatno treba instalirati
  [Microsoft Visual C++ Redistributable (x64)](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist),
  pošto je taj wheel kompajliran sa MSVC, ne MinGW toolchain-om.
- MinGW64 Python je "externally managed" (PEP 668) — direktan
  `pip install` van venv-a baca grešku `externally-managed-environment`.
  Zato build skripta koristi venv (videti gore) — ako se i dalje javi ova
  greška, proveriti da li je `python -m venv` uspeo da napravi
  `.build-venv-windows` (obrisati direktorijum i pokušati ponovo ako je
  ostao nepotpun iz prekinutog prethodnog pokušaja).
- PyInstaller hook za PyGObject na MinGW64 Python-u ume da propusti neke
  GTK "typelib"/ikone/teme fajlove — ako se aplikacija pokrene ali GUI
  izgleda "golo" (bez teme/ikonica) ili baci grešku o `Gtk` tipelib-u,
  verovatno treba ručno dodati `--add-data` za
  `C:/msys64/mingw64/lib/girepository-1.0` i
  `C:/msys64/mingw64/share/icons` u PyInstaller komandu.
- Antivirusi ponekad lažno prijave PyInstaller `--onefile` exe kao
  sumnjiv (poznat problem sa PyInstaller-om uopšte, ne specifično za
  ovu aplikaciju).
