#!/usr/bin/env python3
"""
Eksploratorni alat za .tvw format — izvlači sve čitljive ASCII runove
(pozicija + tekst) iz fajla, radi ručnog poređenja strukture između više
uzoraka. Ne parsira format formalno, samo pomaže da se vidi šta je gde.

Korišćenje: python3 explore_strings.py <fajl.tvw> [min_len]
"""
import sys


def find_ascii_runs(data: bytes, min_len: int = 6):
    runs = []
    cur = []
    start = 0
    for i, b in enumerate(data):
        if 32 <= b < 127:
            if not cur:
                start = i
            cur.append(b)
        else:
            if len(cur) >= min_len:
                runs.append((start, bytes(cur).decode("ascii")))
            cur = []
    if len(cur) >= min_len:
        runs.append((start, bytes(cur).decode("ascii")))
    return runs


if __name__ == "__main__":
    path = sys.argv[1]
    min_len = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    data = open(path, "rb").read()
    print(f"# {path}  ({len(data)} bajtova)")
    for pos, s in find_ascii_runs(data, min_len):
        print(f"{pos:10d}  {s!r}")
