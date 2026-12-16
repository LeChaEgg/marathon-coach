"""Minimal FIT reader (pure standard library): only the device laps.

Intervals.icu counts the watch's laps (icu_lap_count) but its API returns only its own auto-detected
intervals, whose edges can be 5-20 s off. The original file (GET /activity/{id}/file) still has the laps.
"""
import gzip
import struct

SESSION, LAP, RECORD = 18, 19, 20
_FMT = {1: "B", 2: "H", 4: "I"}
_INVALID = {1: 0xFF, 2: 0xFFFF, 4: 0xFFFFFFFF}


def _messages(data, want):
    if len(data) < 12 or data[8:12] != b".FIT":
        raise ValueError("not a FIT file")
    p = data[0]
    end = min(len(data), p + struct.unpack("<I", data[4:8])[0])
    defs = {}
    while p < end:
        h = data[p]
        p += 1
        if h & 0x80:  # compressed timestamp header: always a data message
            local, is_def, dev = (h >> 5) & 0x03, False, False
        else:
            local, is_def, dev = h & 0x0F, bool(h & 0x40), bool(h & 0x20)
        if is_def:
            e = ">" if data[p + 1] else "<"
            gnum = struct.unpack(e + "H", data[p + 2:p + 4])[0]
            nf = data[p + 4]
            p += 5
            fields = [(data[p + 3 * k], data[p + 3 * k + 1]) for k in range(nf)]
            p += 3 * nf
            extra = 0
            if dev:
                nd = data[p]
                p += 1
                extra = sum(data[p + 3 * k + 1] for k in range(nd))
                p += 3 * nd
            defs[local] = (gnum, e, fields, extra)
            continue
        if local not in defs:
            raise ValueError("FIT data message without definition")
        gnum, e, fields, extra = defs[local]
        rec = {} if gnum in want else None
        for num, size in fields:
            if rec is not None and size in _FMT:
                v = struct.unpack(e + _FMT[size], data[p:p + size])[0]
                if v != _INVALID[size]:
                    rec[num] = v
            p += size
        p += extra
        if rec is not None:
            yield gnum, rec


def laps(data):
    """Device laps as [{start, elapsed, dist}]: start in s from the first record (= stream time 0)."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    t0 = session_start = None
    raw = []
    for gnum, r in _messages(data, (SESSION, LAP, RECORD)):
        if gnum == RECORD and t0 is None and 253 in r:
            t0 = r[253]
        elif gnum == SESSION and session_start is None and 2 in r:
            session_start = r[2]
        elif gnum == LAP and 2 in r and 7 in r:
            raw.append(r)
    t0 = t0 or session_start or (raw[0][2] if raw else 0)
    return [{"start": r[2] - t0, "elapsed": r[7] / 1000, "dist": r[9] / 100 if 9 in r else None} for r in raw]
