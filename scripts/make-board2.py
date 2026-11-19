#!/usr/bin/env python3
"""Crea un board-2.bin per ath10k da un file bdwlan del telefono.

Uso: make-board2.py <bdwlan> <output> <nome-board> [<nome-board> ...]
"""
import struct
import sys


def pad4(b):
    return b + b"\0" * (-len(b) % 4)


def ie(ie_id, data):
    return struct.pack("<II", ie_id, len(data)) + pad4(data)


def main():
    bdwlan, out, names = sys.argv[1], sys.argv[2], sys.argv[3:]
    data = open(bdwlan, "rb").read()
    blob = pad4(b"QCA-ATH10K-BOARD\0")
    for name in names:
        # IE board (0) = nome (0) + dati (1)
        blob += ie(0, ie(0, name.encode()) + ie(1, data))
    open(out, "wb").write(blob)


if __name__ == "__main__":
    main()
