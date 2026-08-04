#!/usr/bin/env python3
"""
Parser za GenCAD 1.4 format (.cad) — otvoren, dokumentovan tekstualni
format (ne kao .bvr/.tvw koji su vlasnički/obfuskovani). Specifikacija je
javno dostupna (GenCAD 1.4 format description, više EDA alata ga
podržava kao izvoz/uvoz).

Sekcije koje koristimo:
  $BOARD    — LINE segmenti konture ploče (isto kao OUTLINE_SEGMENTED)
  $SHAPES   — SHAPE <ime>: PIN <broj> <padstack> <lx> <ly> <strana> ...
              lokalne (relativne) koordinate pinova za TIP komponente
  $COMPONENTS — COMPONENT <refdes>: PLACE x y / LAYER TOP|BOTTOM /
              ROTATION deg / SHAPE <ime> [MIRRORY] [FLIP] / ATTRIBUTE VALUE
  $SIGNALS  — SIGNAL <mreža>: NODE <refdes> <pin_broj> — veze pinova

Apsolutna pozicija pina = rotiraj (i mirror-uj ako MIRRORY) lokalnu
poziciju iz SHAPE-a, pa translatiraj za PLACE komponente. Isti Board/Part/
Pin oblik kao bvr_parser (gui.py radi sa oba bez izmena).
"""
import math
from dataclasses import dataclass, field

from bvr_parser import Board, Part, Pin, build_net_index  # noqa: F401  (re-export)


def _read_section(lines, start_tag, end_tag):
    """Vrati (start_idx, end_idx) opsega linija IZMEĐU $TAG i $ENDTAG
    (ekskluzivno oba markera), ili None ako sekcija ne postoji."""
    try:
        i0 = lines.index(start_tag)
    except ValueError:
        return None
    try:
        i1 = lines.index(end_tag, i0)
    except ValueError:
        i1 = len(lines)
    return i0 + 1, i1


def _parse_shapes(lines, i0, i1):
    """SHAPE ime -> [(pin_broj, lx, ly, side), ...]"""
    shapes = {}
    cur_name = None
    cur_pins = []
    for line in lines[i0:i1]:
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "SHAPE":
            if cur_name is not None:
                shapes[cur_name] = cur_pins
            cur_name = parts[1]
            cur_pins = []
        elif parts[0] == "PIN" and cur_name is not None:
            # PIN <broj> <padstack> <lx> <ly> <TOP|BOTTOM> <rot> <mirror?>
            pin_num = parts[1]
            lx, ly = float(parts[3]), float(parts[4])
            side = parts[5] if len(parts) > 5 else "TOP"
            cur_pins.append((pin_num, lx, ly, side))
    if cur_name is not None:
        shapes[cur_name] = cur_pins
    return shapes


@dataclass
class _ComponentRaw:
    name: str = ""
    px: float = 0.0
    py: float = 0.0
    layer: str = "TOP"
    rotation: float = 0.0
    shape: str = ""
    mirror: bool = False
    mount: str = "SMD"
    value: str = ""


def _parse_components(lines, i0, i1):
    comps = []
    cur = None
    for line in lines[i0:i1]:
        parts = line.split(None, 1)
        if not parts:
            continue
        key = parts[0]
        rest = parts[1] if len(parts) > 1 else ""
        if key == "COMPONENT":
            if cur is not None:
                comps.append(cur)
            cur = _ComponentRaw(name=rest.strip())
        elif cur is None:
            continue
        elif key == "PLACE":
            x, y = rest.split()[:2]
            cur.px, cur.py = float(x), float(y)
        elif key == "LAYER":
            cur.layer = rest.strip()
        elif key == "ROTATION":
            cur.rotation = float(rest.strip())
        elif key == "SHAPE":
            toks = rest.split()
            cur.shape = toks[0]
            cur.mirror = "MIRRORY" in toks or "MIRRORX" in toks
        elif key == "ATTRIBUTE":
            # ATTRIBUTE COMPONENT_N "TECHNOLOGY" "SMD"  (razdvojeno navodnicima)
            toks = rest.split('"')
            if len(toks) >= 4 and toks[1] == "TECHNOLOGY":
                cur.mount = toks[3]
            elif len(toks) >= 4 and toks[1] == "VALUE":
                cur.value = toks[3]
    if cur is not None:
        comps.append(cur)
    return comps


def _parse_signals(lines, i0, i1):
    """mreža -> [(refdes, pin_broj), ...]"""
    signals = {}
    cur_net = None
    cur_nodes = []
    for line in lines[i0:i1]:
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "SIGNAL":
            if cur_net is not None:
                signals[cur_net] = cur_nodes
            cur_net = parts[1]
            cur_nodes = []
        elif parts[0] == "NODE" and cur_net is not None:
            cur_nodes.append((parts[1], parts[2]))
    if cur_net is not None:
        signals[cur_net] = cur_nodes
    return signals


def _parse_board_outline(lines, i0, i1):
    segments = []
    for line in lines[i0:i1]:
        parts = line.split()
        if len(parts) == 5 and parts[0] == "LINE":
            x0, y0, x1, y1 = (float(v) for v in parts[1:5])
            segments.append(((x0, y0), (x1, y1)))
    return segments


def parse_gencad(path: str) -> Board:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = [l.strip() for l in f]

    board = Board()

    rng = _read_section(lines, "$BOARD", "$ENDBOARD")
    if rng:
        board.outline_segments = _parse_board_outline(lines, *rng)

    shapes = {}
    rng = _read_section(lines, "$SHAPES", "$ENDSHAPES")
    if rng:
        shapes = _parse_shapes(lines, *rng)

    comps_raw = []
    rng = _read_section(lines, "$COMPONENTS", "$ENDCOMPONENTS")
    if rng:
        comps_raw = _parse_components(lines, *rng)

    signals = {}
    rng = _read_section(lines, "$SIGNALS", "$ENDSIGNALS")
    if rng:
        signals = _parse_signals(lines, *rng)

    # (refdes, pin_broj) -> mreža — obrnuta mapa signala, za brzo pin.net
    # popunjavanje dok gradimo komponente.
    pin_net = {}
    for net_name, nodes in signals.items():
        for refdes, pin_num in nodes:
            pin_net[(refdes, pin_num)] = net_name

    for c in comps_raw:
        part = Part(name=c.name, side=("T" if c.layer.upper() == "TOP" else "B"),
                    origin_x=c.px, origin_y=c.py, mount=c.mount, value=c.value)
        theta = math.radians(c.rotation)
        cos_t, sin_t = math.cos(theta), math.sin(theta)
        for pin_num, lx, ly, _side in shapes.get(c.shape, []):
            if c.mirror:
                lx = -lx
            rx = lx * cos_t - ly * sin_t
            ry = lx * sin_t + ly * cos_t
            pin = Pin(number=pin_num, name=pin_num, side=part.side,
                      x=c.px + rx, y=c.py + ry, radius=0.0,
                      net=pin_net.get((c.name, pin_num), ""))
            part.pins.append(pin)
        board.parts.append(part)

    return board


if __name__ == "__main__":
    import sys

    b = parse_gencad(sys.argv[1])
    print(f"Delova: {len(b.parts)}")
    total_pins = sum(len(p.pins) for p in b.parts)
    print(f"Pinova ukupno: {total_pins}")
    print(f"Jedinstvenih mreža: {len(b.nets())}")
    print(f"Konturnih segmenata: {len(b.outline_segments)}")
    print(f"Prvih 5 delova: {[p.name for p in b.parts[:5]]}")
    if b.parts:
        p0 = b.parts[0]
        print(f"  {p0.name}: strana={p0.side} mount={p0.mount} "
              f"pinovi={[(pi.number, pi.net, round(pi.x,1), round(pi.y,1)) for pi in p0.pins]}")
