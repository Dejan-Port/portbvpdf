#!/usr/bin/env python3
"""
Parser za .tvw (TeboView) boardview format.

PRAVA SPECIFIKACIJA NAĐENA (2026-08-05): forum thread
https://www.eevblog.com/forum/eda/wanted-teboview-tvw-file-format-specification-to-write-openboardview-decoder/
upućuje na https://github.com/mrehkopf/tvwread (TEBOVIEW.txt + tvw.c/tvw.h,
GPL) — nezavisan reverse-engineering rad drugog autora. Ovaj parser je
NAŠA REIMPLEMENTACIJA u Python-u na osnovu te javno objavljene
specifikacije (ne kopira C kod), potvrđena unakrsno na dva uzorka
("Gigabyte GV-N1650GAMING" i "Lenovo Legion 5 NM-D562") — POTPUNO je
zamenila naš raniji, nepouzdan reverse-engineering (heuristike za razmak
između pinova, nagađanje granica sekcija za Top/Bottom) jer je
deterministička (nema pogađanja).

STRUKTURA FAJLA (redosled):
  1. Header (obfuskovan/scrambled string + licenca/datum) — preskačemo.
  2. Slojevi (layers) — DCODE definicije + PADOVI (sa apsolutnim X,Y i
     referencom na mrežu) + linije/lukovi/poligoni/labele, po sloju.
     NISMO ih parsirali (videti "NIJE IMPLEMENTIRANO" ispod) — bez njih
     nemamo apsolutne pin-koordinate iz fajla direktno, pa i dalje
     APROKSIMIRAMO poziciju pina iz bounding box-a komponente (videti
     _component_to_part), umesto da je pročitamo iz stvarnog pada.
  3. Mrežna tabela (nets): [u32 count][u32 count ponovljen][pstr8 ime]*count.
  4. ProbeDB (test-probe/DFT fixture podaci) — preskačemo.
  5. KOMPONENTE (parts) — vidi tvw_read_part strukturu ispod. POTPUNO
     deterministički parsirano, POTVRĐENO tačno na oba uzorka (ukupan
     broj pinova po komponenti se sada TAČNO poklapa sa brojem u imenu
     paketa, npr. UC1 BGA1140 → tačno 1140 pinova).
  6. Paketi (packages) — nismo parsirali.

ZAPIS JEDNE KOMPONENTE (tvw_read_part, deterministički, BEZ nagađanja):
    pstr8 refdes                    npr. "C841", "UC1"
    int32 corner1_x, corner1_y      bounding box, ugao 1
    int32 corner2_x, corner2_y      bounding box, ugao 2
    int32 pos_x, pos_y              PLACEMENT ORIGIN — NIJE nužno centar
                                     bounding box-a (potvrđeno: NE poklapa
                                     se sa (corner1+corner2)/2 za veće
                                     komponente — različito polje, verovatno
                                     stvarna referentna tačka transformacije)
    int32 rotation                  stepeni (0/90/180/270 viđeno)
    int32 unknown1, type, unknown2, unknown3   (značenje nepotvrđeno)
    uint8 has_strings               ako je nenula, slede 4 dodatna stringa:
        pstr8 value                 npr. "22uf/x", "AMD-RENOIR-FP6_BGA1140"
        pstr8 string3                (uvek prazan u uzorcima)
        pstr8 string4                (uvek prazan u uzorcima)
        pstr8 package                npr. "0603", "AMD-RENOIR-FP6_BGA_1140P-T"
        pstr8 serial                 (uvek prazan u uzorcima)
    uint32 unknown4
    uint32 numpins                  TAČAN broj pinova (potvrđeno)
    uint32 layer                    2 = TOP (potvrđeno na oba uzorka);
                                     SVAKA druga vrednost (5, 13, ...) =
                                     BOTTOM. Konstanta za BOTTOM NIJE ista
                                     u različitim fajlovima (5 u jednom
                                     uzorku, 13 u drugom) — ali "2 = Top"
                                     je dosledno u oba, pa se koristi
                                     jednostavno pravilo layer==2 → Top.
    uint32 unknown5
    numpins puta {
        uint32 pad_id_shifted        stvarni pad-indeks je >>3 (donja 3
                                     bita su nepotvrđene zastavice) —
                                     referenca na PAD zapis unutar sloja
                                     komponente (mi ovo NE koristimo, videti
                                     "NIJE IMPLEMENTIRANO")
        uint32 unknown1
        uint32 pin_number
        pstr8 name
        uint32 unknown2
    }

PADOVI (stvarne pin pozicije + mreža) — IMPLEMENTIRANO (2026-08-05):
  Svaki od dva bakarna sloja (goli marker "TOP" odn. "BOTTOM", NE
  SILKSCREEN_TOP/SOLDERMASK_TOP/itd. — to su samo obrisi) sadrži listu
  PADOVA (jedan po loptici/nožici na tom sloju):
      uint32 net_id                  indeks u mreznu tabelu (parse_nets)
      uint32 dcode_id                oblik/veličina pada (nismo koristili)
      int32  pos_x, pos_y            APSOLUTNA pozicija (potvrđeno tačno
                                       unakrsnom proverom protiv screenshot-a
                                       stvarne aplikacije — mreže po pinu
                                       se poklapaju do u detalj)
      uint8  flag1
      uint8  has_dimensions           ako je nenula, slede: 2 bajta
                                       nepoznato + bounding box (4 int32)
                                       + has_extdata1 (+ 16 bajtova ako je
                                       nenula)
      uint8  has_extdata2

  Deo komponente (tvw_read_part) svaki PIN referencira preko
  pad_id_shifted>>3 — taj indeks je pozicija UNUTAR liste padova
  ODGOVARAJUĆEG SLOJA (part.layer==2 → TOP pad-lista, sve ostalo →
  BOTTOM pad-lista — isto pravilo kao za Top/Bottom stranu).

  Kako nalazimo početak pad-liste: DCODE definicije (oblici/veličine)
  prethode padovima unutar sloja i imaju promenljivu dužinu (posebno
  CUSTOM tip sa listom tačaka) — NISMO ih parsirali eksplicitno, već
  skeniramo unapred od "TOP"/"BOTTOM" markera dok ne nađemo dovoljno dug
  lanac uzastopno validnih pad-zapisa (vidi find_pad_chain_start).

  Ovo POTPUNO zamenjuje raniju aproksimaciju (bounding box + BGA-grid
  raspored) — sada su pozicije pinova I mreže po pinu STVARNI podaci iz
  fajla, ne procena.

NIJE IMPLEMENTIRANO (ostaje za dalji rad ako ikad zatreba):
  - Čitanje DCODE/linija/lukova/poligona/labela slojeva (bakarni tragovi,
    kontura ploče) — board.outline ostaje prazan za .tvw.
"""
import re
import struct

from bvr_parser import Board, Part, Pin, build_net_index  # noqa: F401  (re-export)


class TvwParseError(Exception):
    pass


def _read_pstr8(data: bytes, pos: int):
    n = data[pos]
    s = data[pos + 1:pos + 1 + n].decode("ascii", errors="replace")
    return s, pos + 1 + n


def find_net_table(data: bytes):
    """Mrežna tabela počinje sa dva identična u32 count polja odmah pre
    prve mrežne pstr8 stringa. Heuristika: nađi 'GND' pstr8-uokviren sa
    identičnim parom u32 count neposredno pre njega."""
    idx = 0
    while True:
        idx = data.find(b"GND", idx)
        if idx == -1:
            raise TvwParseError("nije nadjen 'GND' marker za pocetak mrezne tabele")
        if idx >= 1 and data[idx - 1] == 3:
            for back in range(4, 200):
                pos = idx - 1 - back
                if pos < 8:
                    break
                c1 = struct.unpack_from("<I", data, pos)[0]
                c2 = struct.unpack_from("<I", data, pos + 4)[0]
                if c1 == c2 and 10 < c1 < 100000:
                    return pos, c1
        idx += 1


def parse_nets(data: bytes):
    pos, count = find_net_table(data)
    pos += 8
    nets = []
    for _ in range(count):
        s, pos = _read_pstr8(data, pos)
        nets.append(s)
    return nets, pos


class TvwPart:
    __slots__ = ("refdes", "bbox", "pos", "rotation", "value", "package",
                 "layer", "pins", "offset", "end_offset")

    def __init__(self, refdes, bbox, pos, rotation, value, package, layer, pins, offset, end_offset):
        self.refdes = refdes
        self.bbox = bbox          # (x0, y0, x1, y1)
        self.pos = pos            # (pos_x, pos_y) — placement origin, NE bbox centar
        self.rotation = rotation
        self.value = value
        self.package = package
        self.layer = layer
        self.pins = pins          # [(pad_id, pin_number, name), ...]
        self.offset = offset
        self.end_offset = end_offset


def _read_part(data: bytes, pos: int):
    """pos MORA biti tačno na pstr8-dužina bajtu refdes-a. Vraća TvwPart
    ili None ako zapis na ovoj poziciji nije validan (deterministički —
    ne nagađa, samo validira da su polja u razumnom opsegu)."""
    if pos >= len(data):
        return None
    n = data[pos]
    if not (1 <= n <= 12):
        return None
    name_bytes = data[pos + 1:pos + 1 + n]
    if len(name_bytes) < n or not all(32 <= b < 127 for b in name_bytes) or not chr(name_bytes[0]).isalpha():
        return None
    refdes = name_bytes.decode()
    p = pos + 1 + n

    if p + 44 > len(data):
        return None
    ints = struct.unpack_from("<11i", data, p)
    x0, y0, x1, y1, posx, posy, rotation = ints[:7]
    p += 44

    # TVW X-osa je ogledalski obrnuta u odnosu na konvenciju koju koriste
    # bvr/gencad parseri i gui.py renderer (potvrđeno vizuelno — levo/desno
    # bilo obrnuto i na Top i na Bottom prikazu). Negiramo ovde, na izvoru,
    # da sve nizvodno (bbox poredjenja, pin pozicije) radi bez daljih izmena.
    x0, x1 = -x1, -x0
    posx = -posx

    if p >= len(data):
        return None
    has_strings = data[p]
    p += 1
    strs = []
    if has_strings:
        for _ in range(5):
            if p >= len(data):
                return None
            slen = data[p]
            if slen > 80:
                return None
            s = data[p + 1:p + 1 + slen]
            if len(s) < slen or not all(9 <= b < 127 for b in s):
                return None
            strs.append(s.decode("ascii", errors="replace"))
            p += 1 + slen
    value = strs[0] if len(strs) > 0 else ""
    package = strs[3] if len(strs) > 3 else ""

    if p + 16 > len(data):
        return None
    _unknown4, numpins, layer, _unknown5 = struct.unpack_from("<4I", data, p)
    p += 16
    if not (0 <= numpins <= 6000):
        return None

    pins = []
    for _ in range(numpins):
        if p + 12 > len(data):
            return None
        pad_id_shifted, _pin_unknown1, pin_number = struct.unpack_from("<3I", data, p)
        p += 12
        if p >= len(data):
            return None
        nlen = data[p]
        if not (0 <= nlen <= 20):
            return None
        pname = data[p + 1:p + 1 + nlen]
        if len(pname) < nlen or not all(33 <= b < 127 for b in pname):
            return None
        p += 1 + nlen
        if p + 4 > len(data):
            return None
        p += 4  # pin unknown2
        pins.append((pad_id_shifted >> 3, pin_number, pname.decode()))

    return TvwPart(refdes=refdes, bbox=(x0, y0, x1, y1), pos=(posx, posy),
                   rotation=rotation, value=value, package=package, layer=layer,
                   pins=pins, offset=pos, end_offset=p)


def find_parts_offset(data: bytes, search_from: int, min_chain: int = 5):
    """Traži prvu poziciju posle koje sledi lanac od bar min_chain
    uzastopno uspešno parsiranih komponenti (koristeći _read_part —
    deterministički, ne heuristički). Specifikacija (TEBOVIEW.txt)
    pominje da parts sekcija počinje sa [u32 count][u32 count ponovljen]
    kao i mrežna tabela, ali se taj par NE nalazi uvek neposredno tik
    pre PRVE komponente na uzorcima koje smo testirali (moguće postoji
    dodatni razmak/sekcija između) — zato tražimo direktno lanac
    komponenti, bez oslanjanja na tačnu poziciju tog para."""
    for pos in range(search_from, len(data) - 60):
        chain_pos = pos
        chain_len = 0
        while chain_len < min_chain:
            part = _read_part(data, chain_pos)
            if part is None:
                break
            chain_pos = part.end_offset
            chain_len += 1
        if chain_len >= min_chain:
            return pos, None
    return None, None


def parse_parts(data: bytes, start_pos: int, max_parts: int = 200000):
    pos = start_pos
    parts = []
    for _ in range(max_parts):
        part = _read_part(data, pos)
        if part is None:
            break
        parts.append(part)
        pos = part.end_offset
    return parts


_BGA_PIN_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def _bga_grid_positions(pin_names, x0, y0, x1, y1):
    """Ako SVI pinovi prate BGA/QFN-grid obrazac imena (slovo(a)-red +
    broj-kolona, npr. 'A1','V14' — standardan JEDEC BGA raspored, po
    RANGU reda/kolone ne po bukvalnoj vrednosti jer JEDEC namerno
    preskače slova I,O,Q,S i kolone znaju da imaju rupe u sredini za
    depopulated BGA) — vrati {pin_name: (x,y)}, inače None."""
    parsed = []
    for name in pin_names:
        m = _BGA_PIN_RE.match(name)
        if not m:
            return None
        parsed.append((name, m.group(1).upper(), int(m.group(2))))
    rows = sorted({r for _, r, _ in parsed})
    cols = sorted({col for _, _, col in parsed})
    row_rank = {r: i for i, r in enumerate(rows)}
    col_rank = {c: i for i, c in enumerate(cols)}
    nrows, ncols = max(len(rows), 1), max(len(cols), 1)
    positions = {}
    for name, r, col in parsed:
        fx = (col_rank[col] + 0.5) / ncols
        fy = (row_rank[r] + 0.5) / nrows
        positions[name] = (x0 + fx * (x1 - x0), y0 + fy * (y1 - y0))
    return positions


def _perimeter_point(x0, y0, x1, y1, t):
    """Tačka na obimu pravougaonika za t u [0,1), počev od (x0,y0) u
    smeru kazaljke na satu — rezervna raspodela pinova kad imena ne
    prate BGA red/kolona obrazac (npr. čisto brojčana "1","2",...)."""
    w, h = x1 - x0, y1 - y0
    perim = 2 * (w + h)
    if perim <= 0:
        return x0, y0
    d = t * perim
    if d < w:
        return x0 + d, y0
    d -= w
    if d < h:
        return x1, y0 + d
    d -= h
    if d < w:
        return x1 - d, y1
    d -= w
    return x0, y1 - d


def _find_bare_layer_marker(data: bytes, label: bytes, search_end: int):
    """Nađe GOLI marker "TOP" ili "BOTTOM" (tačno taj string, bez prefiksa
    poput SILKSCREEN_/SOLDERMASK_/ASSEMBLY_/PLACE_BOUND_ — to su samo
    obrisi/keepout, ne bakarni sloj sa stvarnim padovima)."""
    idx = 0
    n = len(label)
    while True:
        idx = data.find(label, idx, search_end)
        if idx == -1:
            return None
        if idx >= 1 and data[idx - 1] == n:
            return idx
        idx += 1


def _try_pad(data: bytes, pos: int, num_nets: int):
    """Vraća (net_id, dcode_id, pos_x, pos_y, pozicija_kraja) ili None."""
    if pos + 18 > len(data):
        return None
    net_id, dcode_id, posx, posy = struct.unpack_from("<IIii", data, pos)
    if not (0 <= net_id < num_nets):
        return None
    if not (0 <= dcode_id < 2000):
        return None
    if not (-3000000 < posx < 3000000 and -3000000 < posy < 3000000):
        return None
    posx = -posx  # ista X-osa korekcija kao u _read_part (vidi napomenu tamo)
    flag1 = data[pos + 16]
    has_dim = data[pos + 17]
    if flag1 not in (0, 1) or has_dim not in (0, 1):
        return None
    p = pos + 18
    if has_dim:
        p += 2  # nepotvrdjene zastavice
        if p + 16 > len(data):
            return None
        p += 16  # corner1_x,y / corner2_x,y
        if p >= len(data):
            return None
        has_ext1 = data[p]
        p += 1
        if has_ext1 not in (0, 1):
            return None
        if has_ext1:
            p += 16
    if p >= len(data):
        return None
    has_ext2 = data[p]
    if has_ext2 not in (0, 1):
        return None
    p += 1
    return net_id, dcode_id, posx, posy, p


def _find_pad_chain_start(data: bytes, search_from: int, num_nets: int,
                           window: int = 100000, min_chain: int = 20):
    """DCODE definicije (promenljive dužine) prethode padovima unutar
    sloja — umesto da ih eksplicitno parsiramo, skeniramo unapred dok ne
    nađemo dovoljno dug lanac uzastopno validnih pad-zapisa."""
    for start in range(search_from, min(search_from + window, len(data))):
        r = _try_pad(data, start, num_nets)
        if r is None:
            continue
        chain_pos = start
        chain_len = 0
        while chain_len < min_chain:
            r2 = _try_pad(data, chain_pos, num_nets)
            if r2 is None:
                break
            chain_pos = r2[4]
            chain_len += 1
        if chain_len >= min_chain:
            return start
    return None


def read_pads(data: bytes, start: int, num_nets: int):
    """Vraća listu (net_id, dcode_id, pos_x, pos_y) — indeks u ovoj listi
    JE pad_id koji pinovi referenciraju (posle >>3 pomeraja)."""
    pads = []
    pos = start
    while True:
        r = _try_pad(data, pos, num_nets)
        if r is None:
            break
        net_id, dcode_id, posx, posy, pos = r
        pads.append((net_id, dcode_id, posx, posy))
    return pads


def read_layer_pads(data: bytes, label: bytes, search_end: int, num_nets: int):
    """Nađe goli TOP/BOTTOM marker i pročita njegovu pad-listu. Vraća
    listu padova, ili [] ako marker/lanac nije nađen (npr. neuobičajen
    fajl) — pozivalac tada pada nazad na aproksimaciju iz bounding box-a."""
    marker_pos = _find_bare_layer_marker(data, label, search_end)
    if marker_pos is None:
        return []
    chain_start = _find_pad_chain_start(data, marker_pos, num_nets)
    if chain_start is None:
        return []
    return read_pads(data, chain_start, num_nets)


def _component_to_part(tp: TvwPart, pads: list, nets: list) -> Part:
    x0, y0, x1, y1 = tp.bbox
    side = "T" if tp.layer == 2 else "B"
    part = Part(name=tp.refdes, side=side, origin_x=tp.pos[0], origin_y=tp.pos[1],
                mount="SMD", value=tp.value)

    # Prava pozicija + mreža preko PAD reference (potvrđeno tačno unakrsnom
    # proverom protiv stvarne aplikacije) — koristi se kad god je pad_id
    # validan indeks u pad-listi ODGOVARAJUĆE strane. Ako pad-lista nije
    # dostupna (npr. nismo našli sloj-marker), pada nazad na aproksimaciju
    # iz bounding box-a (ista kao pre — bbox-ivica za 2 pina, BGA-grid za
    # red/kolona imena, raspoređeno po obimu za ostalo).
    pin_names = [name for _pad, _num, name in tp.pins]
    n = len(pin_names)
    if pads:
        resolved = []
        for pad_id, _num, name in tp.pins:
            if 0 <= pad_id < len(pads):
                net_id, _dcode, px, py = pads[pad_id]
                net_name = nets[net_id] if 0 <= net_id < len(nets) else ""
                resolved.append((name, px, py, net_name))
            else:
                resolved = None
                break
        if resolved is not None:
            for name, px, py, net_name in resolved:
                part.pins.append(Pin(number=name, name=name, side=side, x=px, y=py, net=net_name))
            return part

    if n == 2:
        # Tačna bbox-ivica — pin1/pin2 na suprotnim krajevima duže ivice
        # (rotacija je već uračunata u bounding box).
        if (x1 - x0) >= (y1 - y0):
            ends = [(x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)]
        else:
            ends = [((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)]
        for name, (px, py) in zip(pin_names, ends):
            part.pins.append(Pin(number=name, name=name, side=side, x=px, y=py))
    elif n == 1:
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        part.pins.append(Pin(number=pin_names[0], name=pin_names[0], side=side, x=cx, y=cy))
    elif n > 2:
        grid = _bga_grid_positions(pin_names, x0, y0, x1, y1)
        for i, name in enumerate(pin_names):
            if grid is not None:
                px, py = grid[name]
            else:
                px, py = _perimeter_point(x0, y0, x1, y1, i / n)
            part.pins.append(Pin(number=name, name=name, side=side, x=px, y=py))
    return part


def parse_all_parts(data: bytes, search_from: int, max_chains: int = 50):
    """_read_part ume povremeno da naiđe na zapis koji ne uspe da
    parsira (nepoznato zašto — možda opciono polje koje još nismo
    identifikovali) i tu se lanac prekine, iako ima još komponenti
    odmah posle. Zato: kad se jedan lanac završi, odmah traži SLEDEĆI
    (bez preklapanja/duplikata — potvrđeno na oba uzorka da je ukupan
    broj posle spajanja svih lanaca tačan i bez duplih imena)."""
    pos = search_from
    all_parts = []
    for _ in range(max_chains):
        start, _count = find_parts_offset(data, pos)
        if start is None:
            break
        parts = parse_parts(data, start)
        if not parts:
            break
        all_parts.extend(parts)
        pos = parts[-1].end_offset
    return all_parts


def parse_tvw(path: str) -> Board:
    """Glavna ulazna tačka — vraća Board isti oblik kao bvr_parser/
    gencad_parser (gui.py radi bez izmena). Pin.x/y/net dolaze iz
    stvarnih PAD zapisa kad su nađeni (videti read_layer_pads); ako
    sloj-marker nije nađen (neuobičajen fajl), pada nazad na
    aproksimaciju iz bounding box-a i pin.net ostaje prazan za taj deo."""
    with open(path, "rb") as f:
        data = f.read()
    nets, after_nets_pos = parse_nets(data)
    top_pads = read_layer_pads(data, b"TOP", after_nets_pos, len(nets))
    bottom_pads = read_layer_pads(data, b"BOTTOM", after_nets_pos, len(nets))
    parts = parse_all_parts(data, after_nets_pos)
    if not parts:
        raise TvwParseError("nije nadjena nijedna komponenta")
    board = Board()
    for tp in parts:
        pads = top_pads if tp.layer == 2 else bottom_pads
        board.parts.append(_component_to_part(tp, pads, nets))
    return board


if __name__ == "__main__":
    import sys

    path = sys.argv[1]
    data = open(path, "rb").read()
    print(f"# {path} ({len(data)} bajtova)")

    nets, after_nets_pos = parse_nets(data)
    print(f"Mreže: {len(nets)} (prve 5: {nets[:5]})")

    parts = parse_all_parts(data, after_nets_pos)
    print(f"Komponente pročitane: {len(parts)}  (jedinstvenih: {len(set(p.refdes for p in parts))})")
    total_pins = sum(len(p.pins) for p in parts)
    print(f"Ukupno pinova: {total_pins}")
    top = sum(1 for p in parts if p.layer == 2)
    print(f"Top (layer==2): {top}  Bottom (ostalo): {len(parts) - top}")
    for p in parts[:10]:
        print(f"  {p.refdes:10s} value={p.value!r:30s} package={p.package!r:35s} "
              f"layer={p.layer} pinova={len(p.pins)}")
