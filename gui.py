#!/usr/bin/env python3
"""
PortBvPdf (www.servisport.rs) — GUI (GTK3). Levo: prikaz ploče iz .bvr fajla (tačke za
pinove, klik bira komponentu). Desno: PDF šematik (PyMuPDF), klik na
komponentu automatski nađe refdes u šemi (kroz sve stranice) i
highlight-uje ga. Sopstvena implementacija — ne poziva/pokreće tuđe
programe, samo čita otvoren .bvr format (dokumentovan preko open-source
OpenBoardView-a) i renderuje PDF sam preko PyMuPDF biblioteke.
"""
import os

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib, cairo as _unused  # noqa: F401

import cairo
import fitz  # PyMuPDF
import numpy as np

from bvr_parser import parse_bvr, Board, build_net_index
from gencad_parser import parse_gencad
from tvw_parser import parse_tvw

PIN_RADIUS_PX = 3
HIGHLIGHT_COLOR = (0.95, 0.2, 0.2)
NET_HIGHLIGHT_COLOR = (1.0, 0.85, 0.15)  # ostali pinovi na istoj mreži kao izabrani
NORMAL_COLOR = (0.3, 0.6, 0.95)
BG_COLOR = (0.11, 0.12, 0.15)


class BoardCanvas(Gtk.DrawingArea):
    def __init__(self, on_select):
        super().__init__()
        self.board: Board | None = None
        self.selected_part = None
        self.selected_pin = None  # tacan pin klik-nut, ne cela komponenta
        self.on_select = on_select
        self.scale = 1.0
        self.offset_x = 0.0
        self.offset_y = 0.0
        self._bbox = (0, 0, 1, 1)
        self._needs_fit = False
        self._drag_start = None  # (event.x, event.y, offset_x, offset_y)
        self._dragged = False
        self._drag_button = None
        self.show_top = True
        self.show_bottom = True
        self._part_bbox = {}  # part -> (x0,y0,x1,y1), racunato jednom pri load()

        self.set_can_focus(True)
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self.connect("draw", self._on_draw)
        self.connect("button-press-event", self._on_button_press)
        self.connect("button-release-event", self._on_button_release)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("scroll-event", self._on_scroll)
        self.connect("size-allocate", self._on_size_allocate)

    def _on_size_allocate(self, _widget, allocation):
        # Prvi put kad widget dobije STVARNU (ne-nultu) veličinu posle
        # load()-a, uklopi prikaz — pre toga get_allocated_width/height
        # mogu vratiti pogrešne/default vrednosti (widget još nije
        # realizovan), pa se uklapanje mora ponoviti čim prava veličina
        # stigne, ne samo jednom na load().
        if self._needs_fit and allocation.width > 1 and allocation.height > 1:
            self._fit()
            self._needs_fit = False

    def load(self, board: Board):
        self.board = board
        self.selected_part = None
        self.selected_pin = None
        xs = [pin.x for part in board.parts for pin in part.pins]
        ys = [pin.y for part in board.parts for pin in part.pins]
        # Uključi i konturu ploče (OUTLINE_POINTS/OUTLINE_SEGMENTED) u
        # granice, ne samo pinove — ploča je često fizički veća od
        # raspona pinova.
        xs += [p[0] for p in board.outline]
        ys += [p[1] for p in board.outline]
        for (sx0, sy0), (sx1, sy1) in board.outline_segments:
            xs += [sx0, sx1]
            ys += [sy0, sy1]
        if xs and ys:
            self._bbox = (min(xs), min(ys), max(xs), max(ys))

        # Okvir (bounding box) svake komponente iz njenih pinova — crta se
        # kao pravougaonik oko pinova, da izgleda kao pravi footprint
        # oblik, ne samo razbacane tačke. Računa se JEDNOM ovde (ne u
        # _on_draw), 3000+ komponenti bi bilo presporo da se radi svaki put.
        self._part_bbox = {}
        for part in board.parts:
            if len(part.pins) < 2:
                continue
            pxs = [p.x for p in part.pins]
            pys = [p.y for p in part.pins]
            self._part_bbox[id(part)] = (min(pxs), min(pys), max(pxs), max(pys))

        self._needs_fit = True
        self._fit()  # odmah probaj (radi OK ako je prozor već realizovan)
        self.queue_draw()

    def set_side_filter(self, show_top: bool, show_bottom: bool):
        self.show_top = show_top
        self.show_bottom = show_bottom
        self.queue_draw()

    def _fit(self):
        if self.board is None:
            return
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        if w <= 1 or h <= 1:
            return  # widget jos nije realizovan, sacekaj size-allocate
        x0, y0, x1, y1 = self._bbox
        bw, bh = max(x1 - x0, 1), max(y1 - y0, 1)
        margin = 30
        self.scale = min((w - 2 * margin) / bw, (h - 2 * margin) / bh)
        # centriraj ostatak prostora (ne samo margin uz ivicu) — inače se
        # ploča lepi za donji-levi ugao kad joj se odnos širina/visina ne
        # poklapa sa platnom, ostavljajući praznu prazninu s druge strane
        self.offset_x = (w - bw * self.scale) / 2 - x0 * self.scale
        self.offset_y = (h - bh * self.scale) / 2 - y0 * self.scale
        self._needs_fit = False  # uspešno uklopljeno — sledeći resize NE sme da ponovo resetuje zoom/pan

    def center_on_part(self, part):
        """Pomera prikaz (bez menjanja zuma) tako da centar komponente
        bude u centru vidljive površine — koristi se kad se komponenta
        bira iz Net/Pin liste, ne mišem, pa nema drugog načina da
        korisnik vidi gde se ona nalazi dok je zumirano."""
        bbox = self._part_bbox.get(id(part))
        if bbox is None:
            return
        x0, y0, x1, y1 = bbox
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        self.offset_x = w / 2 - cx * self.scale
        self.offset_y = h / 2 - cy * self.scale
        self.queue_draw()

    def center_on_pin(self, pin):
        """Kao center_on_part, ali centrira na TAČAN pin, ne na centar
        cele komponente — bitno za ogromne višepinske delove (npr. GPU
        čip sa 2000+ pinova), gde bi centriranje na centar komponente
        uvek ostalo na istom mestu bez obzira koji je pin izabran iz
        Pin liste (svi pinovi dele isti roditeljski deo)."""
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        self.offset_x = w / 2 - pin.x * self.scale
        self.offset_y = h / 2 - pin.y * self.scale
        self.queue_draw()

    def _to_screen(self, x, y):
        # board Y raste na gore, ekran Y raste na dole -> flip
        h = self.get_allocated_height()
        sx = x * self.scale + self.offset_x
        sy = h - (y * self.scale + self.offset_y)
        return sx, sy

    def _to_board(self, sx, sy):
        h = self.get_allocated_height()
        x = (sx - self.offset_x) / self.scale
        y = (h - sy - self.offset_y) / self.scale
        return x, y

    def _zoom_anchor_screen(self, event_x, event_y):
        """Tačka oko koje se zumira: izabrani PIN (ne cela komponenta) ako
        postoji, da ostane u sredini tokom zumiranja; inače kursor."""
        if self.selected_pin is not None:
            return self._to_screen(self.selected_pin.x, self.selected_pin.y)
        return event_x, event_y

    def _on_scroll(self, _widget, event):
        # Scroll = ZUM uvek (jednostavnije, bez modifikatora — Ctrl+scroll
        # se na nekim sistemima sudara sa OS-nivo zumom). Pan ide preko
        # klik-i-drži-vuci (levi taster miša).
        if self.board is None:
            return True
        factor = 1.15 if event.direction == Gdk.ScrollDirection.UP else (
            1 / 1.15 if event.direction == Gdk.ScrollDirection.DOWN else 1.0)
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            factor = 1.15 ** (-event.delta_y)
        if factor == 1.0:
            return True
        ax, ay = self._zoom_anchor_screen(event.x, event.y)
        bx, by = self._to_board(ax, ay)
        self.scale *= factor
        h = self.get_allocated_height()
        self.offset_x = ax - bx * self.scale
        self.offset_y = (h - ay) - by * self.scale
        self.queue_draw()
        return True

    def _on_button_press(self, _widget, event):
        # Levi (i srednji/desni) dugme: klik (bez pomeranja) = selekcija,
        # klik-i-drži-vuci (pomeranje >3px) = pan. Ista logika za sve
        # tastere — jednostavnije i radi isto na mišu i touchpad-u.
        self._drag_start = (event.x, event.y, self.offset_x, self.offset_y)
        self._dragged = False
        self._drag_button = event.button
        return True

    _BUTTON_MASKS = None  # popunjava se lenjo (Gdk mora biti spreman)

    def _any_button_held(self, event) -> bool:
        if BoardCanvas._BUTTON_MASKS is None:
            BoardCanvas._BUTTON_MASKS = (
                Gdk.ModifierType.BUTTON1_MASK
                | Gdk.ModifierType.BUTTON2_MASK
                | Gdk.ModifierType.BUTTON3_MASK
            )
        return bool(event.state & BoardCanvas._BUTTON_MASKS)

    def _on_motion(self, _widget, event):
        if self._drag_start is None:
            return True
        if not self._any_button_held(event):
            # Odbrana od "zaglavljenog" drag-a (npr. touchpad tap-and-drag
            # gest koji ponekad ne pošalje čist button-release) — ako
            # nijedan taster nije stvarno pritisnut, odmah prekini pan.
            self._drag_start = None
            self._dragged = False
            self._drag_button = None
            return True
        sx0, sy0, ox0, oy0 = self._drag_start
        dx, dy = event.x - sx0, event.y - sy0
        if abs(dx) > 3 or abs(dy) > 3:
            self._dragged = True
        if self._dragged:
            self.offset_x = ox0 + dx
            self.offset_y = oy0 - dy  # ekran Y je obrnut od board Y
            self.queue_draw()
        return True

    def _on_button_release(self, _widget, event):
        if event.button == 1 and self._drag_start is not None and not self._dragged:
            self._select_at(event.x, event.y)
        self._drag_start = None
        self._dragged = False
        self._drag_button = None
        return True

    def _on_draw(self, _widget, cr: cairo.Context):
        cr.set_source_rgb(*BG_COLOR)
        cr.paint()
        if self.board is None:
            return
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        margin = 20  # malo van vidljivog okvira, da se ne odsecaju ivicni pinovi

        # Kontura ploče (OUTLINE_POINTS iz .bvr) — fizički oblik PCB-a.
        if self.board.outline:
            cr.set_source_rgb(0.5, 0.5, 0.55)
            cr.set_line_width(1.5)
            first = True
            for x, y in self.board.outline:
                sx, sy = self._to_screen(x, y)
                if first:
                    cr.move_to(sx, sy)
                    first = False
                else:
                    cr.line_to(sx, sy)
            cr.close_path()
            cr.stroke()

        # Kontura ploče iz OUTLINE_SEGMENTED (alternativni format, kad
        # OUTLINE_POINTS ne postoji) — svaki segment kao samostalna linija,
        # grupno u jedan path/stroke (isti razlog kao kod pinova/okvira).
        if self.board.outline_segments:
            cr.set_source_rgb(0.5, 0.5, 0.55)
            cr.set_line_width(1.5)
            for (x0, y0), (x1, y1) in self.board.outline_segments:
                sx0, sy0 = self._to_screen(x0, y0)
                sx1, sy1 = self._to_screen(x1, y1)
                cr.move_to(sx0, sy0)
                cr.line_to(sx1, sy1)
            cr.stroke()

        # Okvir (bounding box) svake komponente — grupno u JEDAN path/stroke
        # (isti razlog kao kod pinova: 3000+ pojedinačnih stroke() poziva bi
        # bilo presporo). Samo za vidljive (top/bottom filter) delove.
        cr.set_source_rgba(*NORMAL_COLOR, 0.35)
        cr.set_line_width(1.0)
        any_box = False
        for part in self.board.parts:
            if part.side == "T" and not self.show_top:
                continue
            if part.side == "B" and not self.show_bottom:
                continue
            bbox = self._part_bbox.get(id(part))
            if bbox is None or part is self.selected_part:
                continue
            x0, y0, x1, y1 = bbox
            sx0, sy0 = self._to_screen(x0, y0)
            sx1, sy1 = self._to_screen(x1, y1)
            l, t = min(sx0, sx1), min(sy0, sy1)
            rw, rh = abs(sx1 - sx0), abs(sy1 - sy0)
            if l + rw < -margin or l > w + margin or t + rh < -margin or t > h + margin:
                continue
            cr.rectangle(l - 3, t - 3, rw + 6, rh + 6)
            any_box = True
        if any_box:
            cr.stroke()

        # Okvir IZABRANE komponente — posebno, uočljivije. Samo ako
        # komponenta pripada trenutno vidljivoj strani (Top/Bottom filter)
        # — inače (npr. izabrana komponenta je sa Top strane, korisnik
        # posle prebaci prikaz samo na Bottom) i dalje bi se video obris
        # komponente sa DRUGE strane, zbunjujuće kao da pripada trenutnoj.
        if self.selected_part is not None and not (
            (self.selected_part.side == "T" and not self.show_top)
            or (self.selected_part.side == "B" and not self.show_bottom)
        ):
            bbox = self._part_bbox.get(id(self.selected_part))
            if bbox is not None:
                x0, y0, x1, y1 = bbox
                sx0, sy0 = self._to_screen(x0, y0)
                sx1, sy1 = self._to_screen(x1, y1)
                l, t = min(sx0, sx1), min(sy0, sy1)
                rw, rh = abs(sx1 - sx0), abs(sy1 - sy0)
                cr.set_source_rgba(*HIGHLIGHT_COLOR, 0.8)
                cr.set_line_width(2.0)
                cr.rectangle(l - 4, t - 4, rw + 8, rh + 8)
                cr.stroke()

        # Grupno crtanje: SVE tačke normalne boje u JEDAN path/fill
        # (umesto fill() po pinu — sa 10000+ pinova, pojedinačni fill() po
        # tački je bio glavni uzrok "guši se/zoom kasni" problema).
        # Kvadratići (rectangle) umesto kružića (arc) — mnogo jeftinije za
        # rasterizaciju (nema tesselacije krivih), vizuelno skoro isto na
        # ovoj veličini tačke.
        d = PIN_RADIUS_PX * 2
        net_name = self.selected_pin.net if self.selected_pin is not None else None
        net_points = []  # pinovi na ISTOJ mreži kao izabrani — crtaju se posebno, upadljivije
        cr.set_source_rgb(*NORMAL_COLOR)
        any_normal = False
        for part in self.board.parts:
            if part.side == "T" and not self.show_top:
                continue
            if part.side == "B" and not self.show_bottom:
                continue
            for pin in part.pins:
                if pin is self.selected_pin:
                    continue  # crta se posebno ispod, u boji za highlight
                sx, sy = self._to_screen(pin.x, pin.y)
                if sx < -margin or sx > w + margin or sy < -margin or sy > h + margin:
                    continue  # van vidljivog dela — preskoci (viewport culling)
                if net_name and pin.net == net_name:
                    net_points.append((sx, sy))
                    continue  # ne u "normalnoj" boji — crta se posebno ispod
                cr.rectangle(sx - PIN_RADIUS_PX, sy - PIN_RADIUS_PX, d, d)
                any_normal = True
        if any_normal:
            cr.fill()

        # Svi OSTALI pinovi na istoj mreži kao izabrani pin — vizuelno
        # markirani direktno na ploči (ne samo u Net listi sa strane), da
        # se odmah vidi gde se sve mreža proteže (npr. GND ume da ima
        # hiljade veza — u listi je nepregledno, na ploči se vidi na prvi
        # pogled).
        if net_points:
            nd = (PIN_RADIUS_PX + 1) * 2
            cr.set_source_rgba(*NET_HIGHLIGHT_COLOR, 0.85)
            for sx, sy in net_points:
                cr.rectangle(sx - nd / 2, sy - nd / 2, nd, nd)
            cr.fill()

        # Highlight SAMO izabranog pina (ne cele komponente kojoj pripada).
        # Isto tako, samo ako je pin na trenutno vidljivoj strani.
        pin_side_visible = self.selected_pin is not None and self.selected_part is not None and not (
            (self.selected_part.side == "T" and not self.show_top)
            or (self.selected_part.side == "B" and not self.show_bottom)
        )
        if pin_side_visible:
            sx, sy = self._to_screen(self.selected_pin.x, self.selected_pin.y)
            dd = (PIN_RADIUS_PX + 2) * 2
            cr.set_source_rgb(*HIGHLIGHT_COLOR)
            cr.rectangle(sx - dd / 2, sy - dd / 2, dd, dd)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.8)
            cr.move_to(sx - 8, sy - 10)
            label = f"{self.selected_part.name}.{self.selected_pin.name}" if self.selected_part else self.selected_pin.name
            cr.show_text(label)

    def _select_at(self, ex, ey):
        if self.board is None:
            return
        best_part = None
        best_pin = None
        best_d2 = 15 ** 2  # klik mora biti unutar 15px od nekog pina
        for part in self.board.parts:
            if part.side == "T" and not self.show_top:
                continue
            if part.side == "B" and not self.show_bottom:
                continue
            for pin in part.pins:
                sx, sy = self._to_screen(pin.x, pin.y)
                d2 = (sx - ex) ** 2 + (sy - ey) ** 2
                if d2 < best_d2:
                    best_d2 = d2
                    best_part = part
                    best_pin = pin
        if best_part is not None:
            self.selected_part = best_part
            self.selected_pin = best_pin  # SAMO ovaj pin se highlight-uje, ne cela komponenta
            self.queue_draw()
            self.on_select(best_part, best_pin)


class PDFPanel(Gtk.DrawingArea):
    """Prikaz JEDNE strane odjednom (kao ploča — bez kontinualnog skrola
    kroz ceo dokument). Sopstveno upravlja pan/zum (offset_x/offset_y/zoom)
    isto kao BoardCanvas — klik-i-vuci pomera, skrol zumira, BEZ
    Gtk.ScrolledWindow-a (koji je pravio niz asinhronih grešaka oko
    adjustment vrednosti). Promena strane ide preko strelica ispod
    prikaza (BoardviewApp._build_pdf_panel)."""

    MIN_MATCH_ZOOM = 1.2  # ispod ovoga je highlight-ovan element na šemi prakticno nevidljiv

    def __init__(self):
        super().__init__()
        self.doc: fitz.Document | None = None
        self.current_page = 0
        self.zoom = 1.0
        self.offset_x = 0.0
        self.offset_y = 0.0
        self.highlight_page = None
        self.highlight_rect = None
        self._matches = []
        self._match_index = 0
        self._cache_key = None
        self._cache_surface = None
        self._needs_fit = False
        self.on_page_changed = None  # callback(BoardviewApp postavlja) za osvežavanje labele strane
        self.on_word_clicked = None  # callback(word:str) — klik na reč u šemi (obrnut smer: PDF -> ploča)

        self.set_can_focus(True)
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self.connect("draw", self._on_draw)
        self.connect("button-press-event", self._on_button_press)
        self.connect("button-release-event", self._on_button_release)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("scroll-event", self._on_scroll)
        self.connect("size-allocate", self._on_size_allocate)
        self._drag_start = None  # (event.x, event.y, offset_x, offset_y)
        self._dragged = False

    def _on_size_allocate(self, _widget, allocation):
        if self._needs_fit and allocation.width > 1 and allocation.height > 1:
            self._center_page()
            self._needs_fit = False

    def load(self, path: str, fit_width_px: int | None = None):
        self.doc = fitz.open(path)
        self.current_page = 0
        self.highlight_page = None
        self.highlight_rect = None
        self._matches = []
        self._match_index = 0
        self._cache_key = None
        self._cache_surface = None
        if fit_width_px and self.doc.page_count:
            page_w = self.doc[0].rect.width
            self.zoom = max(fit_width_px / page_w, 0.05) if page_w > 0 else 1.0
        self._needs_fit = True
        self._center_page()  # odmah probaj (radi OK ako je prozor već realizovan)
        self.queue_draw()

    def _center_page(self):
        if self.doc is None:
            return
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        if w <= 1 or h <= 1:
            return  # widget jos nije realizovan, sacekaj size-allocate
        page = self.doc[self.current_page]
        self.offset_x = (w - page.rect.width * self.zoom) / 2
        self.offset_y = (h - page.rect.height * self.zoom) / 2
        self._needs_fit = False

    def set_page(self, idx: int):
        if self.doc is None:
            return
        idx = max(0, min(idx, self.doc.page_count - 1))
        if idx == self.current_page:
            return
        self.current_page = idx
        self._center_page()
        self.queue_draw()
        if self.on_page_changed:
            self.on_page_changed()

    def next_page(self):
        self.set_page(self.current_page + 1)

    def prev_page(self):
        self.set_page(self.current_page - 1)

    def page_status(self) -> str:
        if self.doc is None:
            return "0/0"
        return f"{self.current_page + 1}/{self.doc.page_count}"

    def fit_width(self, viewport_width: int):
        if self.doc is None:
            return
        page_w = self.doc[self.current_page].rect.width
        if page_w > 0:
            self.zoom = max(viewport_width / page_w, 0.05)
            self._center_page()
            self.queue_draw()

    def _to_doc(self, sx, sy):
        return (sx - self.offset_x) / self.zoom, (sy - self.offset_y) / self.zoom

    def _zoom_anchor_screen(self, event_x, event_y):
        """Tačka oko koje se zumira: centar highlight-ovanog nalaza (ako je
        na TRENUTNOJ strani) da ostane u fokusu, inače kursor — isto
        načelo kao kod ploče."""
        if self.highlight_page == self.current_page and self.highlight_rect is not None:
            r = self.highlight_rect
            sx = self.offset_x + (r.x0 + r.width / 2) * self.zoom
            sy = self.offset_y + (r.y0 + r.height / 2) * self.zoom
            return sx, sy
        return event_x, event_y

    def _on_scroll(self, _widget, event):
        # Scroll = ZUM uvek (isto načelo kao ploča). Pan ide preko
        # klik-i-drži-vuci. Samo JEDNA strana je ikad prikazana, pa nema
        # "menja stranicu na skrol".
        if self.doc is None:
            return True
        factor = 1.15 if event.direction == Gdk.ScrollDirection.UP else (
            1 / 1.15 if event.direction == Gdk.ScrollDirection.DOWN else 1.0)
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            factor = 1.15 ** (-event.delta_y)
        if factor == 1.0:
            return True
        ax, ay = self._zoom_anchor_screen(event.x, event.y)
        bx, by = self._to_doc(ax, ay)
        self.zoom = min(max(self.zoom * factor, 0.05), 8.0)
        self.offset_x = ax - bx * self.zoom
        self.offset_y = ay - by * self.zoom
        self.queue_draw()
        return True

    def _on_button_press(self, _widget, event):
        self._drag_start = (event.x, event.y, self.offset_x, self.offset_y)
        self._dragged = False
        return True

    _BUTTON_MASKS = None

    def _any_button_held(self, event) -> bool:
        if PDFPanel._BUTTON_MASKS is None:
            PDFPanel._BUTTON_MASKS = (
                Gdk.ModifierType.BUTTON1_MASK
                | Gdk.ModifierType.BUTTON2_MASK
                | Gdk.ModifierType.BUTTON3_MASK
            )
        return bool(event.state & PDFPanel._BUTTON_MASKS)

    def _on_motion(self, _widget, event):
        if self._drag_start is None:
            return True
        if not self._any_button_held(event):
            self._drag_start = None
            self._dragged = False
            return True
        sx0, sy0, ox0, oy0 = self._drag_start
        dx, dy = event.x - sx0, event.y - sy0
        if abs(dx) > 3 or abs(dy) > 3:
            self._dragged = True
        if self._dragged:
            self.offset_x = ox0 + dx
            self.offset_y = oy0 + dy
            self.queue_draw()
        return True

    def _on_button_release(self, _widget, event):
        if event.button == 1 and self._drag_start is not None and not self._dragged:
            self._word_click_at(event.x, event.y)
        self._drag_start = None
        self._dragged = False
        return True

    def _word_click_at(self, sx, sy):
        """Klik (bez vučenja) na šemu — nađi reč na toj poziciji i javi
        preko on_word_clicked callback-a (obrnut smer: PDF -> ploča).
        Koordinate reči su u NEROTIRANOM prostoru stranice — transformiši
        preko page.rotation_matrix isto kao u goto_and_highlight, inače bi
        na rotiranim stranicama pogrešno pogađalo (videti napomenu tamo)."""
        if self.doc is None or self.on_word_clicked is None:
            return
        dx, dy = self._to_doc(sx, sy)
        page = self.doc[self.current_page]
        m = page.rotation_matrix
        for w in page.get_text("words"):
            r = fitz.Rect(w[:4]) * m
            if r.x0 <= dx <= r.x1 and r.y0 <= dy <= r.y1:
                self.on_word_clicked(w[4])
                return

    def goto_and_highlight(self, search_text: str) -> bool:
        """Traži search_text kroz SVE stranice (pamti SVE pogotke, ne samo
        prvi — prvi pogodak je često indeks/BOM tabela, ne prava šema; zato
        next_match()/prev_match() postoje da se prelistaju ostali).

        Prvo traži TAČNU reč (preko get_text("words")) — obično kratki
        refdes-i (npr. "G1", "U1", "C1") kao obična podniska (search_for)
        pogađaju i nepovezana mesta gde se pojavljuju kao DEO dužeg
        labela (npr. "G1" unutar "G1A"), što vodi na pogrešnu stranicu.
        Ako nema tačnog poklapanja reči nigde u dokumentu, padne nazad na
        obično pretraživanje podniske (bolje nešto nego ništa).

        VAŽNO: i get_text("words") i search_for() vraćaju koordinate u
        NEROTIRANOM prostoru stranice (page.mediabox), NE u prostoru
        koji mi koristimo za prikaz/render (page.rect, koji već
        uračunava page.rotation) — kod stranica sa rotacijom (npr. 90°,
        česta za pejzažne šeme u portret PDF-u) te dve sisteme koordinata
        se NE poklapaju (viđeno: Y koordinata pogotka veća od visine
        cele stranice!), pa se highlight/skrol završavao van vidljive
        stranice. Zato se svaki pravougaonik MORA transformisati preko
        page.rotation_matrix pre čuvanja."""
        if self.doc is None:
            return False
        self._matches = []  # [(page_index, rect), ...]
        needle = search_text.strip().lower()
        for i in range(self.doc.page_count):
            page = self.doc[i]
            m = page.rotation_matrix
            for w in page.get_text("words"):
                if w[4].lower() == needle:
                    self._matches.append((i, fitz.Rect(w[:4]) * m))
        if not self._matches:
            for i in range(self.doc.page_count):
                page = self.doc[i]
                m = page.rotation_matrix
                for r in page.search_for(search_text):
                    self._matches.append((i, r * m))
        self._match_index = 0
        if self._matches:
            self._show_match()
            return True
        return False

    def next_match(self):
        if not self._matches:
            return
        self._match_index = (self._match_index + 1) % len(self._matches)
        self._show_match()

    def prev_match(self):
        if not self._matches:
            return
        self._match_index = (self._match_index - 1) % len(self._matches)
        self._show_match()

    def match_status(self) -> str:
        if not self._matches:
            return "0/0"
        return f"{self._match_index + 1}/{len(self._matches)}"

    def _show_match(self):
        i, r = self._matches[self._match_index]
        self.highlight_page = i
        self.highlight_rect = r
        # Ako je trenutni zum (npr. "uklopi širinu" posle učitavanja PDF-a)
        # ispod čitljivog nivoa, highlight-ovan element je tehnički u
        # vidljivom opsegu ali je vizuelno sitna tačka — korisnik ga ne
        # primeti. Zumiraj na razuman nivo pre centriranja.
        if self.zoom < self.MIN_MATCH_ZOOM:
            self.zoom = self.MIN_MATCH_ZOOM
        self.current_page = i
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        self.offset_x = w / 2 - (r.x0 + r.width / 2) * self.zoom
        self.offset_y = h / 2 - (r.y0 + r.height / 2) * self.zoom
        self.queue_draw()
        if self.on_page_changed:
            self.on_page_changed()

    def _get_surface(self, i: int) -> cairo.ImageSurface:
        key = (i, round(self.zoom, 3))
        if self._cache_key == key:
            return self._cache_surface
        page = self.doc[i]
        pixmap = page.get_pixmap(matrix=fitz.Matrix(self.zoom, self.zoom))
        w, h, n = pixmap.width, pixmap.height, pixmap.n
        fmt = cairo.FORMAT_RGB24
        stride = cairo.ImageSurface.format_stride_for_width(fmt, w)
        # PyMuPDF daje RGB (n=3) po redu — brzo (numpy) prebaci u BGRX
        # raspored koji cairo FORMAT_RGB24 očekuje (B,G,R,X po pikselu).
        rgb = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(h, w, n)[:, :, :3]
        row = np.zeros((h, w, 4), dtype=np.uint8)
        row[:, :, 0] = rgb[:, :, 2]
        row[:, :, 1] = rgb[:, :, 1]
        row[:, :, 2] = rgb[:, :, 0]
        pad = stride - w * 4
        buf = np.pad(row.reshape(h, w * 4), ((0, 0), (0, pad))).tobytes() if pad else row.tobytes()
        surface = cairo.ImageSurface.create_for_data(bytearray(buf), fmt, w, h, stride)

        self._cache_key = key
        self._cache_surface = surface
        return surface

    def _on_draw(self, _widget, cr: cairo.Context):
        cr.set_source_rgb(0.35, 0.35, 0.38)
        cr.paint()
        if self.doc is None:
            return

        i = self.current_page
        page = self.doc[i]
        surface = self._get_surface(i)
        cr.save()
        cr.translate(self.offset_x, self.offset_y)
        w = page.rect.width * self.zoom
        h = page.rect.height * self.zoom
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(0, 0, w, h)
        cr.fill()
        cr.set_source_surface(surface, 0, 0)
        cr.paint()
        if i == self.highlight_page and self.highlight_rect is not None:
            m = self.zoom
            r = self.highlight_rect
            cr.set_source_rgba(1, 0.1, 0.1, 0.9)
            cr.set_line_width(2.5)
            cr.rectangle((r.x0 - 3) * m, (r.y0 - 3) * m, (r.width + 6) * m, (r.height + 6) * m)
            cr.stroke()
        cr.restore()



_LAST_DIR_FILE = os.path.expanduser("~/.config/portbvpdf/last_dir.txt")


def _load_last_dir():
    try:
        with open(_LAST_DIR_FILE, "r", encoding="utf-8") as f:
            d = f.read().strip()
        return d if os.path.isdir(d) else None
    except OSError:
        return None


def _save_last_dir(path):
    try:
        os.makedirs(os.path.dirname(_LAST_DIR_FILE), exist_ok=True)
        with open(_LAST_DIR_FILE, "w", encoding="utf-8") as f:
            f.write(os.path.dirname(path))
    except OSError:
        pass  # ne sme da obori aplikaciju ako fajl nije upisiv


class BoardviewApp(Gtk.Window):
    def __init__(self):
        super().__init__(title="PortBvPdf — www.servisport.rs")
        self.set_default_size(1300, 800)
        self.last_dir = _load_last_dir()  # pamti poslednji direktorijum otvaranja (i posle restarta)
        try:
            self.set_icon_from_file("/home/port/Pictures/logo.bmp")
        except GLib.Error:
            pass  # nedostupna/oštećena ikona ne sme da obori pokretanje aplikacije
        self.connect("destroy", Gtk.main_quit)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        root.set_border_width(8)
        self.add(root)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        root.pack_start(toolbar, False, False, 0)

        open_bvr_btn = Gtk.Button(label="Otvori BV")
        open_bvr_btn.connect("clicked", self.on_open_bvr)
        toolbar.pack_start(open_bvr_btn, False, False, 0)

        open_pdf_btn = Gtk.Button(label="Otvori PDF šemu")
        open_pdf_btn.connect("clicked", self.on_open_pdf)
        toolbar.pack_start(open_pdf_btn, False, False, 0)

        # Prvi tekstualni pogodak u PDF-u je često indeks/BOM tabela, ne
        # prava šema — ova dugmad prelistavaju SVE pogotke istog imena.
        prev_match_btn = Gtk.Button(label="◀ nalaz")
        prev_match_btn.connect("clicked", lambda _b: (self.pdf_panel.prev_match(), self._update_match_label()))
        toolbar.pack_start(prev_match_btn, False, False, 8)
        self.match_label = Gtk.Label(label="0/0")
        toolbar.pack_start(self.match_label, False, False, 0)
        next_match_btn = Gtk.Button(label="nalaz ▶")
        next_match_btn.connect("clicked", lambda _b: (self.pdf_panel.next_match(), self._update_match_label()))
        toolbar.pack_start(next_match_btn, False, False, 0)

        # Top/Bottom su međusobno isključivi (tačno JEDAN uvek aktivan) —
        # RadioButton u "button" modu (set_mode(False)) da izgleda kao
        # obično dugme, ali se ponaša kao radio-grupa.
        self.top_btn = Gtk.RadioButton.new_with_label_from_widget(None, "Top")
        self.top_btn.set_mode(False)
        self.top_btn.set_active(True)
        self.top_btn.connect("toggled", self.on_side_toggle)
        toolbar.pack_start(self.top_btn, False, False, 8)

        self.bottom_btn = Gtk.RadioButton.new_with_label_from_widget(self.top_btn, "Bottom")
        self.bottom_btn.set_mode(False)
        self.bottom_btn.connect("toggled", self.on_side_toggle)
        toolbar.pack_start(self.bottom_btn, False, False, 0)

        self.status_label = Gtk.Label(label="Nema učitane ploče")
        toolbar.pack_start(self.status_label, False, False, 12)

        # Tri dela: ploča | Pin/Net tabovi | PDF — Gtk.Paned podržava samo
        # 2 panela, pa se ugnježdava jedan u drugi.
        outer_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        root.pack_start(outer_paned, True, True, 0)
        inner_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)

        # BoardCanvas NAMERNO nije u ScrolledWindow-u — sami radimo
        # zoom(scroll)/pan(drag), a Gtk.ScrolledWindow bi "pojeo" scroll
        # događaje pre nego što stignu do našeg handlera.
        # shrink=True na svim panelima: PDFPanel forsira set_size_request
        # na punu veličinu stranice (da bi ScrolledWindow znao kad da
        # prikaže scroll bar-ove), a sa shrink=False bi to gurnulo ostale
        # panele skoro na nulu širine. shrink=True pušta razdelnik/prozor
        # da stvarno kontroliše podelu.
        self.canvas = BoardCanvas(self.on_part_selected)
        outer_paned.pack1(self.canvas, resize=True, shrink=True)
        outer_paned.pack2(inner_paned, resize=True, shrink=True)

        self.net_index = build_net_index(None)  # popunjava se pri load()-u
        pin_net_notebook = self._build_pin_net_panel(inner_paned)

        # PDFPanel NIJE u Gtk.ScrolledWindow-u — isti razlog kao kod
        # BoardCanvas-a: sam upravlja pan(klik-vuci)/zum(skrol), a
        # ScrolledWindow je pravio niz asinhronih grešaka oko adjustment
        # vrednosti (highlight beži, "menja stranicu na skrol"). Prikazuje
        # se samo JEDNA strana; strelice ispod menjaju stranicu.
        self.pdf_panel = PDFPanel()
        self.pdf_panel.set_size_request(200, -1)
        self.pdf_panel.on_page_changed = self._update_page_label
        self.pdf_panel.on_word_clicked = self.on_pdf_word_clicked

        pdf_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        brand_link = Gtk.LinkButton.new_with_label("https://www.servisport.rs", "www.servisport.rs")
        brand_link.set_halign(Gtk.Align.START)
        pdf_box.pack_start(brand_link, False, False, 0)
        pdf_box.pack_start(self.pdf_panel, True, True, 0)

        pdf_nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        pdf_prev_page_btn = Gtk.Button(label="◀ strana")
        pdf_prev_page_btn.connect("clicked", lambda _b: self.pdf_panel.prev_page())
        pdf_nav.pack_start(pdf_prev_page_btn, False, False, 0)
        self.pdf_page_label = Gtk.Label(label="0/0")
        pdf_nav.pack_start(self.pdf_page_label, False, False, 0)
        pdf_next_page_btn = Gtk.Button(label="strana ▶")
        pdf_next_page_btn.connect("clicked", lambda _b: self.pdf_panel.next_page())
        pdf_nav.pack_start(pdf_next_page_btn, False, False, 0)
        pdf_box.pack_start(pdf_nav, False, False, 0)

        inner_paned.pack2(pdf_box, resize=True, shrink=True)

        self.show_all()

        # Pozicije razdelnika NE SME se postaviti samo jednom odmah posle
        # show_all() — u tom trenutku ugnježdeni inner_paned još ne zna
        # svoju konačnu širinu, GTK klampuje poziciju na tu preusku
        # privremenu vrednost, notebook (Pin/Net) dobije negativan
        # x-offset i deo mu je sakriven ispod platna kad prozor nije
        # maksimiziran. Ni reagovanje na "size-allocate" nije dovoljno
        # pouzdano — ume da stigne svega 1-2 puta pre nego što se prozor
        # stvarno slegne, što nije dovoljno da se ispravna pozicija
        # "primi". Umesto toga: kratak "watchdog" tajmer koji sam sebi
        # iznova zakazuje proveru dok god notebook ne dobije ispravan
        # (ne-negativan) x-offset, do razumnog broja pokušaja.
        def _settle_paned_positions(attempt=0):
            w = self.get_allocated_width()
            outer_paned.set_position(int(w * 0.38))
            inner_paned.set_position(int(w * 0.22))
            if pin_net_notebook.get_allocation().x >= 0 or attempt >= 20:
                return False
            GLib.timeout_add(30, _settle_paned_positions, attempt + 1)
            return False

        GLib.timeout_add(30, _settle_paned_positions, 0)

    def _build_pin_net_panel(self, inner_paned):
        notebook = Gtk.Notebook()
        notebook.set_size_request(260, -1)

        self.pin_store = Gtk.ListStore(str, str, str)  # broj, ime, mreza
        self.pin_view = Gtk.TreeView(model=self.pin_store)
        for idx, title in enumerate(["Pin #", "Ime", "Mreža"]):
            self.pin_view.append_column(Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx))
        self.pin_view.connect("row-activated", self.on_pin_row_activated)
        pin_scroll = Gtk.ScrolledWindow()
        pin_scroll.add(self.pin_view)
        notebook.append_page(pin_scroll, Gtk.Label(label="Pin"))

        self.net_store = Gtk.ListStore(str, str, str)  # mreza, komponenta, pin
        net_view = Gtk.TreeView(model=self.net_store)
        for idx, title in enumerate(["Mreža", "Komponenta", "Pin"]):
            net_view.append_column(Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=idx))
        net_view.connect("row-activated", self.on_net_row_activated)
        net_scroll = Gtk.ScrolledWindow()
        net_scroll.add(net_view)
        notebook.append_page(net_scroll, Gtk.Label(label="Net"))

        # resize=False: notebook drži svoju eksplicitno postavljenu širinu
        # (position), PDF panel (pack2, resize=True) upija promene veličine
        # prozora. Sa resize=True na oba child-a, GTK PROPORCIONALNO
        # preskalira position pri svakoj promeni ALOKACIJE inner_paned-a
        # (position * novaSirina/staraSirina) — pošto se inner_paned
        # alocira u više prolaza dok se layout ne sleže (prolazi kroz
        # privremene širine pre konačne), position na kraju završi
        # preskaliran na pogrešnu (preusku) vrednost, notebook padne ispod
        # svoje set_size_request širine i GTK ga gurne u negativan
        # x-offset (delimično sakriven ispod platna) — to je uzrok bug-a
        # gde se posle ne-maksimiziranog pokretanja vidi samo "Mreža".
        inner_paned.pack1(notebook, resize=False, shrink=True)
        return notebook

    def on_pin_row_activated(self, view, path, _col):
        part = self.canvas.selected_part
        if part is None:
            return
        idx = path.get_indices()[0]
        if idx >= len(part.pins):
            return
        pin = part.pins[idx]  # pin_store je popunjen istim redosledom kao part.pins
        self.canvas.selected_pin = pin
        self.canvas.center_on_pin(pin)
        self.on_part_selected(part, pin)

    def on_net_row_activated(self, view, path, _col):
        model = view.get_model()
        net_name, part_name, pin_name = model[path]
        part = self.canvas.board.find_part(part_name) if self.canvas.board else None
        if part is not None:
            pin = next((p for p in part.pins if p.name == pin_name), part.pins[0] if part.pins else None)
            self._ensure_side_visible(part)
            self.canvas.selected_part = part
            self.canvas.selected_pin = pin
            self.canvas.center_on_part(part)
            self.on_part_selected(part, pin)

    def on_side_toggle(self, _btn):
        self.canvas.set_side_filter(self.top_btn.get_active(), self.bottom_btn.get_active())

    def _error(self, text):
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.ERROR,
                                 buttons=Gtk.ButtonsType.OK, text=text)
        dlg.run()
        dlg.destroy()

    def on_open_bvr(self, _btn):
        dlg = Gtk.FileChooserNative.new("Otvori ploču", self, Gtk.FileChooserAction.OPEN, "_Otvori", "_Otkaži")
        f = Gtk.FileFilter(); f.set_name("Boardview/GenCAD/TVW (*.bvr, *.cad, *.tvw)")
        f.add_pattern("*.bvr"); f.add_pattern("*.cad"); f.add_pattern("*.tvw")
        dlg.add_filter(f)
        if self.last_dir:
            dlg.set_current_folder(self.last_dir)
        resp = dlg.run()
        path = dlg.get_filename() if resp == Gtk.ResponseType.ACCEPT else None
        dlg.destroy()
        if not path:
            return
        self.last_dir = os.path.dirname(path)
        _save_last_dir(path)
        try:
            if path.lower().endswith(".cad"):
                board = parse_gencad(path)
            elif path.lower().endswith(".tvw"):
                board = parse_tvw(path)
            else:
                board = parse_bvr(path)
        except Exception as e:
            self._error(f"Ne mogu da učitam fajl:\n{e}")
            return
        self.canvas.load(board)
        self.canvas.set_side_filter(self.top_btn.get_active(), self.bottom_btn.get_active())
        self.net_index = build_net_index(board)
        self.pin_store.clear()
        self.net_store.clear()
        total_pins = sum(len(p.pins) for p in board.parts)
        status = f"{len(board.parts)} delova, {total_pins} pinova, {len(board.nets())} mreža"

        # Ako postoji PDF šema ISTOG imena u istom direktorijumu, učitaj je
        # automatski — obično idu upareni (boardview + šema istog naziva).
        pdf_guess = os.path.splitext(path)[0] + ".pdf"
        if os.path.isfile(pdf_guess):
            self._load_pdf_file(pdf_guess)
            status += f"  →  automatski učitana šema: {os.path.basename(pdf_guess)}"

        self.status_label.set_text(status)

    def _load_pdf_file(self, path):
        vw = self.pdf_panel.get_allocated_width() - 20
        self.pdf_panel.load(path, fit_width_px=max(vw, 100))
        self._update_page_label()
        # Ponovi uklapanje malo kasnije — širina panela u trenutku učitavanja
        # ponekad nije konačna (razdelnik/layout se tek smiruje).
        GLib.timeout_add(150, self._refit_pdf_once)

    def on_open_pdf(self, _btn):
        dlg = Gtk.FileChooserNative.new("Otvori PDF šemu", self, Gtk.FileChooserAction.OPEN, "_Otvori", "_Otkaži")
        f = Gtk.FileFilter(); f.set_name("PDF"); f.add_pattern("*.pdf")
        dlg.add_filter(f)
        if self.last_dir:
            dlg.set_current_folder(self.last_dir)
        resp = dlg.run()
        path = dlg.get_filename() if resp == Gtk.ResponseType.ACCEPT else None
        dlg.destroy()
        if not path:
            return
        self.last_dir = os.path.dirname(path)
        _save_last_dir(path)
        self._load_pdf_file(path)

    def _refit_pdf_once(self):
        vw = self.pdf_panel.get_allocated_width() - 20
        self.pdf_panel.fit_width(max(vw, 100))
        return False

    def _update_match_label(self):
        self.match_label.set_text(self.pdf_panel.match_status())

    def _update_page_label(self):
        self.pdf_page_label.set_text(self.pdf_panel.page_status())

    def _ensure_side_visible(self, part):
        """Ako je part na strani koja trenutno NIJE prikazana (Top/Bottom
        dugmad su međusobno isključiva — samo jedna strana vidljiva u
        isti mah), prebaci na tu stranu — inače bi komponenta ostala
        nevidljiva/nefokusirana posle skoka iz Net liste ili PDF šeme."""
        if part.side == "B" and not self.bottom_btn.get_active():
            self.bottom_btn.set_active(True)
        elif part.side == "T" and not self.top_btn.get_active():
            self.top_btn.set_active(True)

    def on_pdf_word_clicked(self, word):
        """Obrnut smer: klik na reč u šemi -> ako se poklapa sa refdes-om
        neke komponente na ploči, fokusiraj je tamo. Šema obično ispisuje
        samo refdes (npr. "R117"), ne i broj pina — biramo PRVI pin te
        komponente (isti princip kao on_net_row_activated) da bi
        highlight mreže na ploči (žuti pinovi) i Net tab radili isto kao
        i kad se klikne direktno na ploču, ne samo da se komponenta
        obeleži bez konteksta mreže."""
        board = self.canvas.board
        if board is None:
            return
        part = board.find_part(word)
        if part is None:
            return
        self._ensure_side_visible(part)
        pin = part.pins[0] if part.pins else None
        self.canvas.selected_part = part
        self.canvas.selected_pin = pin
        self.canvas.center_on_part(part)
        self.on_part_selected(part, pin, search_pdf=False)

    def on_part_selected(self, part, pin=None, search_pdf=True):
        # PDF pretraga i dalje ide po imenu KOMPONENTE (refdes) — pin imena
        # su obično kratka ("1","2",...), nisu korisna za pretragu šeme.
        # search_pdf=False kad je selekcija DOŠLA IZ same šeme (klik na
        # PDF) — tada NE sme ponovo da skoči/pretražuje šemu, samo da
        # ažurira ploču/Pin/Net (inače bi korisniku "pobegao" prikaz sa
        # mesta na koje je upravo kliknuo).
        found = self.pdf_panel.goto_and_highlight(part.name) if search_pdf else True
        pin_txt = f".{pin.name}" if pin is not None else ""
        msg = f"Izabrano: {part.name}{pin_txt}"
        if part.value:
            msg += f"  [{part.value}]"
        if pin is not None and pin.net:
            msg += f"  (mreža: {pin.net})"
        if search_pdf:
            msg += "  → nađeno u šemi" if found else "  → NIJE nađeno u šemi"
        self.status_label.set_text(msg)
        self._update_match_label()

        self.pin_store.clear()
        selected_iter = None
        for p in part.pins:
            it = self.pin_store.append([p.number, p.name, p.net])
            if p is pin:
                selected_iter = it

        # Obeleži u Pin listi red koji odgovara trenutno izabranom pinu na
        # ploči — pre je samo ploča pokazivala selekciju, lista ne.
        if selected_iter is not None:
            selection = self.pin_view.get_selection()
            selection.select_iter(selected_iter)
            path = self.pin_store.get_path(selected_iter)
            self.pin_view.scroll_to_cell(path, use_align=True, row_align=0.5)
        else:
            self.pin_view.get_selection().unselect_all()

        # Net tab prati mrežu SAMO izabranog pina (ne sve pinove komponente)
        # ako je konkretan pin poznat — fokusiraniji prikaz.
        self.net_store.clear()
        nets_to_show = [pin.net] if (pin is not None and pin.net) else sorted({p.net for p in part.pins if p.net})
        for net in nets_to_show:
            for other_part, other_pin in self.net_index.get(net, []):
                if other_part is part and other_pin is pin:
                    continue  # ne prikazuj bas ovaj isti pin
                self.net_store.append([net, other_part.name, other_pin.name])


if __name__ == "__main__":
    # set_prgname + set_default_icon_from_file PRE kreiranja prozora — neki
    # taskbar/WM (npr. Cinnamon) traže ikonu preko WM_CLASS/icon teme, ne
    # samo preko _NET_WM_ICON koji GTK postavi po prozoru; ovo pokriva oba
    # puta.
    GLib.set_prgname("PortBvPdf")
    try:
        Gtk.Window.set_default_icon_from_file("/home/port/Pictures/logo.bmp")
    except GLib.Error:
        pass
    app = BoardviewApp()
    Gtk.main()
