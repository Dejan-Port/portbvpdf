# PortBvPdf

Alat za pregled boardview fajlova (`.bvr`, GenCAD `.cad`, TeboView `.tvw`)
uz uporedni PDF prikaz šeme — klik na komponentu/pin na ploči nađe i
označi isti refdes u PDF šemi, i obrnuto (klik na refdes u šemi
fokusira ga na ploči).

## Podržani formati

| Format | Koordinate | Mreže po pinu | Napomena |
|---|---|---|---|
| `.bvr` (Boardview raw) | tačne (iz fajla) | da | otvoren, dokumentovan preko OpenBoardView projekta |
| `.cad` (GenCAD 1.4) | tačne (transformacija shape+placement) | da | otvoren, dokumentovan industrijski format |
| `.tvw` (TeboView) | tačne (čitaju se pravi PAD zapisi po sloju) | da | reverse-engineering — videti `tvw_parser.py` |

## Funkcionalnosti

- Prikaz ploče: pinovi/komponente, Top/Bottom filter, zum (skrol) i pan
  (klik-i-vuci) — isto za oba prikaza (ploča i PDF).
- Klik na pin/komponentu → highlight na ploči + automatski pronađe i
  centrira odgovarajući refdes u PDF šemi (i obrnuto: klik na refdes u
  šemi fokusira ploču, uključujući automatsko prebacivanje Top/Bottom
  ako je komponenta na drugoj strani).
- Highlight cele mreže (ne samo izabranog pina) direktno na ploči —
  korisno za mreže sa hiljadama veza (GND i sl.) gde je lista nepregledna.
- Pin/Net tabovi sa punim spiskom veza izabrane komponente.
- Automatsko otvaranje PDF šeme ako postoji fajl istog imena u istom
  direktorijumu kao boardview fajl.
- Pamti poslednji direktorijum otvaranja (i posle restarta).

## Pokretanje

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 python3-gi-cairo   # Debian/Ubuntu/Mint
pip install -r requirements.txt
python3 gui.py
```

## Build (samostalan .exe/binarni fajl)

Skripte u `build/` prave samostalan fajl preko PyInstaller-a:

- `build/linux/build.sh` — Linux (testirano)
- `build/windows/build.bat` — Windows (priprema/skripta, zahteva MSYS2
  GTK3 okruženje — videti `build/windows/README.md`, NIJE testirano na
  pravoj Windows mašini)

## Struktura koda

- `gui.py` — GTK3 GUI (ploča + PDF panel)
- `bvr_parser.py` — `.bvr` parser
- `gencad_parser.py` — GenCAD `.cad` parser
- `tvw_parser.py` — TeboView `.tvw` parser (reverse-engineering, videti
  docstring na vrhu fajla za detalje formata)
