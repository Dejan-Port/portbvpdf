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
             mingw-w64-x86_64-python-pillow
   ```
4. U tom istom MinGW64 terminalu:
   ```
   pip install pymupdf numpy pyinstaller
   ```

## Build

Iz korena repozitorijuma, u MSYS2 MinGW64 terminalu:
```
bash build/windows/build.sh
```
(isti pristup kao Linux build — PyInstaller `--onefile --windowed`, samo
pokrenut unutar MinGW64 Python-a koji već ima GTK3/PyGObject).

Rezultat: `build/windows/dist/PortBvPdf.exe`

## Poznati rizici (nije provereno)

- PyInstaller hook za PyGObject na MinGW64 Python-u ume da propusti neke
  GTK "typelib"/ikone/teme fajlove — ako se aplikacija pokrene ali GUI
  izgleda "golo" (bez teme/ikonica) ili baci grešku o `Gtk` tipelib-u,
  verovatno treba ručno dodati `--add-data` za
  `C:/msys64/mingw64/lib/girepository-1.0` i
  `C:/msys64/mingw64/share/icons` u PyInstaller komandu.
- Antivirusi ponekad lažno prijave PyInstaller `--onefile` exe kao
  sumnjiv (poznat problem sa PyInstaller-om uopšte, ne specifično za
  ovu aplikaciju).
