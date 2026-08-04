#!/usr/bin/env python3
"""
Parser za .bvr (BVRAW_FORMAT_3) boardview format — obično tekstualan
format, linija-po-linija ključ-vrednost. Format je JAVAN/dokumentovan
preko open-source OpenBoardView projekta (src/openboardview/FileFormats/
BVR3File.cpp) — ovaj parser je NEZAVISNA reimplementacija na osnovu tog
javnog, otvorenog formata (ne kopira njihov kod, samo prati istu
specifikaciju polja).
"""
from dataclasses import dataclass, field


@dataclass
class Pin:
    number: str = ""
    name: str = ""
    side: str = "T"  # T=top, B=bottom, O=both
    x: float = 0.0
    y: float = 0.0
    radius: float = 0.0
    net: str = ""


@dataclass
class Part:
    name: str = ""
    side: str = "T"
    origin_x: float = 0.0
    origin_y: float = 0.0
    mount: str = "SMD"
    value: str = ""  # npr. "10k/4/1", "MT61K256M32JE-14-A_FBGA180" — nije dostupno u svim formatima
    pins: list = field(default_factory=list)


@dataclass
class Board:
    parts: list = field(default_factory=list)
    outline: list = field(default_factory=list)            # [(x,y), ...] iz OUTLINE_POINTS
    outline_segments: list = field(default_factory=list)    # [((x1,y1),(x2,y2)), ...] iz OUTLINE_SEGMENTED

    def nets(self):
        """Skup svih jedinstvenih naziva mreža na ploči."""
        return sorted({pin.net for part in self.parts for pin in part.pins if pin.net})

    def find_part(self, name: str):
        for p in self.parts:
            if p.name == name:
                return p
        return None


def build_net_index(board: "Board | None") -> dict:
    """net_name -> [(part, pin), ...] — za brzo 'ko je sve na ovoj mreži'
    pretragu (Net tab u GUI-ju), bez ponovnog skeniranja svih pinova."""
    index: dict = {}
    if board is None:
        return index
    for part in board.parts:
        for pin in part.pins:
            if pin.net:
                index.setdefault(pin.net, []).append((part, pin))
    return index


def parse_bvr(path: str) -> Board:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = [l.strip() for l in f]

    board = Board()
    part = None
    pin = None
    reading_outline = False

    for line in lines:
        if not line:
            continue
        if line == "PIN_END":
            if part is not None and pin is not None:
                part.pins.append(pin)
            pin = None
            continue
        if line == "PART_END":
            if part is not None:
                board.parts.append(part)
            part = None
            continue

        parts_sp = line.split(None, 1)
        key = parts_sp[0]
        val = parts_sp[1] if len(parts_sp) > 1 else ""

        if key == "PART_NAME":
            part = Part(name=val)
            continue
        if key == "OUTLINE_POINTS":
            # Nivo cele PLOČE (kontura PCB-a), NE unutar PART bloka —
            # mora se obraditi PRE "elif part is None: continue" dole,
            # inače se linije van PART bloka bezuslovno ignorišu.
            nums = [float(n) for n in val.split()]
            board.outline = list(zip(nums[0::2], nums[1::2]))
            continue
        if key == "OUTLINE_SEGMENTED":
            # Alternativni format konture — parovi (x1,y1,x2,y2) linijskih
            # segmenata umesto jednog nizu tačaka. Originalni OpenBoardView
            # ih spaja u jedan kontinualan poligon (uparivanje krajnjih
            # tačaka) — mi to NAMERNO preskačemo (kompleksno, sklono
            # greškama) i crtamo svaki segment kao samostalnu liniju u GUI;
            # vizuelno identičan rezultat, mnogo jednostavnije.
            nums = [float(n) for n in val.split()]
            pts = list(zip(nums[0::2], nums[1::2]))
            board.outline_segments = [
                ((pts[i][0], pts[i][1]), (pts[i + 1][0], pts[i + 1][1]))
                for i in range(0, len(pts) - 1, 2)
            ]
            continue
        if part is None:
            continue  # ostale linije van PART bloka (npr. header) ignorišu se
        elif key == "PART_SIDE":
            part.side = val
        elif key == "PART_ORIGIN":
            x, y = val.split()
            part.origin_x, part.origin_y = float(x), float(y)
        elif key == "PART_MOUNT":
            part.mount = val
        elif key == "PIN_NUMBER":
            pin = pin or Pin()
            pin.number = val
        elif key == "PIN_NAME":
            pin = pin or Pin()
            pin.name = val
        elif key == "PIN_SIDE":
            pin = pin or Pin()
            pin.side = val
        elif key == "PIN_ORIGIN":
            pin = pin or Pin()
            x, y = val.split()
            pin.x = float(x) + part.origin_x
            pin.y = float(y) + part.origin_y
        elif key == "PIN_RADIUS":
            pin = pin or Pin()
            pin.radius = float(val)
        elif key == "PIN_NET":
            pin = pin or Pin()
            pin.net = val

    return board


if __name__ == "__main__":
    import sys

    b = parse_bvr(sys.argv[1])
    print(f"Delova: {len(b.parts)}")
    total_pins = sum(len(p.pins) for p in b.parts)
    print(f"Pinova ukupno: {total_pins}")
    print(f"Jedinstvenih mreža: {len(b.nets())}")
    print(f"Prvih 5 delova: {[p.name for p in b.parts[:5]]}")
    if b.parts:
        p0 = b.parts[0]
        print(f"  {p0.name}: strana={p0.side} mount={p0.mount} pinovi={[(pi.name, pi.net, pi.x, pi.y) for pi in p0.pins]}")
