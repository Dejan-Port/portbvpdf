#!/usr/bin/env python3
"""
Most ka PDF čitaču preko D-Bus-a — otvara PDF i šalje komande za
pretragu teksta (search), što čitač sam highlight-uje/skroluje na
rezultat. Isti princip kao OpenBoardView-ov PDFBridgeEvince (org.gnome.
evince.Daemon/Window D-Bus interfejs), NEZAVISNA reimplementacija u
Pythonu preko PyGObject-a.

NAPOMENA (otkriveno 2026-08-04): na Linux Mint-u, /usr/bin/evince je
simlink na Xreader (Mint-ov fork), koji NE registruje pravi
org.gnome.evince.Daemon D-Bus servis — registruje SVOJ preimenovan
"org.x.reader.Daemon" (isti API oblik, drugo ime). Ovaj most probava
OBA imena, redom, da radi i na pravom GNOME Evince-u i na Xreader-u.
"""
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


_BACKENDS = [
    # (bus_name_prefix, object_path_prefix)
    ("org.gnome.evince", "/org/gnome/evince"),
    ("org.x.reader", "/org/x/reader"),
]


class PDFBridge:
    def __init__(self):
        self.dbus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.daemon_proxy = None
        self.window_proxy = None
        self.backend = None

    def open_document(self, pdf_path: str, spawn: bool = True):
        import os
        uri = Gio.File.new_for_path(os.path.abspath(pdf_path)).get_uri()

        last_error = None
        for bus_prefix, path_prefix in _BACKENDS:
            try:
                self.daemon_proxy = Gio.DBusProxy.new_sync(
                    self.dbus, Gio.DBusProxyFlags.NONE, None,
                    f"{bus_prefix}.Daemon", f"{path_prefix}/Daemon",
                    f"{bus_prefix}.Daemon", None,
                )
                result = self.daemon_proxy.call_sync(
                    "FindDocument", GLib.Variant("(sb)", (uri, spawn)),
                    Gio.DBusCallFlags.NONE, 10000, None,
                )
            except GLib.Error as e:
                last_error = e
                continue
            owner = result.unpack()[0]
            if not owner:
                continue
            self.window_proxy = Gio.DBusProxy.new_sync(
                self.dbus, Gio.DBusProxyFlags.NONE, None,
                owner, f"{path_prefix}/Window/0", f"{bus_prefix}.Window", None,
            )
            self.backend = bus_prefix
            return owner

        raise RuntimeError(
            f"Nijedan poznat PDF-čitač (Evince/Xreader) nije dostupan preko D-Bus-a. "
            f"Poslednja greška: {last_error}"
        )

    def search(self, text: str, whole_words: bool = False, case_sensitive: bool = False):
        if self.window_proxy is None:
            raise RuntimeError("Dokument nije otvoren — pozovi open_document() prvo")
        self.window_proxy.call_sync(
            "Search", GLib.Variant("(sbb)", (text, whole_words, case_sensitive)),
            Gio.DBusCallFlags.NONE, 5000, None,
        )


if __name__ == "__main__":
    import sys
    import time

    pdf_path = sys.argv[1]
    search_term = sys.argv[2] if len(sys.argv) > 2 else "GND"

    bridge = PDFBridge()
    owner = bridge.open_document(pdf_path)
    print("Evince vlasnik dokumenta (D-Bus ime):", owner)
    time.sleep(1.5)  # dati Evince-u trenutak da otvori prozor
    bridge.search(search_term)
    print(f"Poslata pretraga za: {search_term!r}")
