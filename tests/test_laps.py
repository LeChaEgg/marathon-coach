"""Device laps: FIT parsing and snapping detected reps to the watch's own lap boundaries."""
import gzip
import struct
import unittest

from coach import fit
from coach.metrics import Series, snap_to_laps

T0 = 1166308741  # FIT timestamp of the first record


def _fit(messages, big_endian=False):
    """Build a FIT file. messages: [(local, global_num, [(field_num, size)], [values per record])]."""
    e = ">" if big_endian else "<"
    fmt = {1: "B", 2: "H", 4: "I"}
    body = b""
    for local, gnum, fields, rows in messages:
        body += bytes([0x40 | local, 0, 1 if big_endian else 0]) + struct.pack(e + "H", gnum) + bytes([len(fields)])
        for num, size in fields:
            body += bytes([num, size, {1: 0x02, 2: 0x84, 4: 0x86}[size]])
        for row in rows:
            body += bytes([local]) + b"".join(struct.pack(e + fmt[s], v) for (_, s), v in zip(fields, row))
    header = struct.pack("<BBHI4sH", 14, 0x20, 2132, len(body), b".FIT", 0)
    return header + body + b"\x00\x00"


RECORDS = (0, 20, [(253, 4), (3, 1)], [(T0, 140), (T0 + 1, 141)])
LAP_FIELDS = [(253, 4), (2, 4), (7, 4), (9, 4)]  # timestamp, start_time, total_elapsed_time (ms), total_distance (cm)


class FitLapsTest(unittest.TestCase):
    def test_laps_are_offsets_from_first_record(self):
        data = _fit([RECORDS, (1, 19, LAP_FIELDS, [(T0 + 600, T0, 600000, 206275),
                                                    (T0 + 838, T0 + 600, 238141, 100255)])])
        self.assertEqual(fit.laps(data), [{"start": 0, "elapsed": 600.0, "dist": 2062.75},
                                          {"start": 600, "elapsed": 238.141, "dist": 1002.55}])

    def test_big_endian_and_invalid_distance(self):
        data = _fit([RECORDS, (1, 19, LAP_FIELDS, [(T0 + 60, T0 + 10, 50000, 0xFFFFFFFF)])], big_endian=True)
        self.assertEqual(fit.laps(data), [{"start": 10, "elapsed": 50.0, "dist": None}])

    def test_gzip_compressed_file(self):
        data = _fit([RECORDS, (1, 19, LAP_FIELDS, [(T0 + 600, T0, 600000, 206275)])])
        self.assertEqual(fit.laps(gzip.compress(data)), [{"start": 0, "elapsed": 600.0, "dist": 2062.75}])

    def test_not_a_fit_file(self):
        with self.assertRaises(ValueError):
            fit.laps(b"<html>not found</html>")


def _series(profile):
    """1 Hz streams from [(seconds, speed m/s)]."""
    v = [s for n, s in profile for _ in range(n)]
    d, acc = [], 0.0
    for x in v:
        acc += x
        d.append(acc)
    hr = [170 if x > 4 else 140 for x in v]
    return Series({"time": list(range(len(v))), "distance": d, "velocity_smooth": v, "heartrate": hr})


# jog 300 s, rep 240 s, walk 120 s, rep 240 s, jog 100 s
SESSION = [(300, 3.0), (240, 4.4), (120, 1.5), (240, 4.4), (100, 3.0)]
SESSION_LAPS = [{"start": 0, "elapsed": 300}, {"start": 300, "elapsed": 240}, {"start": 540, "elapsed": 120},
                {"start": 660, "elapsed": 240}, {"start": 900, "elapsed": 99}]


def _rep(S, a, b):
    sg = S.seg(a, b)
    sg["i"] = [a, b]
    return sg


class SnapToLapsTest(unittest.TestCase):
    def test_late_detection_snaps_to_lap_boundaries(self):
        S = _series(SESSION)
        reps = [_rep(S, 306, 556), _rep(S, 665, 915)]  # start 5-6 s late, end 15-16 s late (like Intervals.icu)
        out = snap_to_laps(S, reps, SESSION_LAPS)
        self.assertEqual([r["i"] for r in out], [[300, 540], [660, 900]])
        self.assertTrue(all(r.get("lap") for r in out))
        self.assertAlmostEqual(out[0]["speed"], 4.4, delta=0.05)
        self.assertGreater(out[0]["speed"], reps[0]["speed"])

    def test_misaligned_laps_keep_detection(self):
        S = _series(SESSION)
        auto_laps = [{"start": s, "elapsed": 200} for s in range(0, 1000, 200)]  # e.g. 200 s auto-laps
        reps = [_rep(S, 300, 540)]
        out = snap_to_laps(S, reps, auto_laps)
        self.assertEqual(out[0]["i"], [300, 540])
        self.assertFalse(out[0].get("lap"))

    def test_auto_km_laps_keep_detection(self):
        # jog 1800 m, fast 2200 m from 600 s to 1100 s, jog 900 m; the watch splits every 1000 m, so the
        # laps inside the effort start 46 s after it (same speed: the speed guard alone would let it through)
        S = _series([(600, 3.0), (500, 4.4), (300, 3.0)])
        ends = [i for i in range(1, S.n) if int(S.d[i] // 1000) > int(S.d[i - 1] // 1000)]
        starts = [0] + ends
        auto = [{"start": a, "elapsed": b - a, "dist": S.d[b] - S.d[a]} for a, b in zip(starts, ends + [S.n - 1])]
        out = snap_to_laps(S, [_rep(S, 600, 1100)], auto)
        self.assertEqual(out[0]["i"], [600, 1100])
        self.assertFalse(out[0].get("lap"))

    def test_without_laps_reps_unchanged(self):
        S = _series(SESSION)
        reps = [_rep(S, 306, 556)]
        self.assertIs(snap_to_laps(S, reps, None), reps)
        self.assertIs(snap_to_laps(S, reps, []), reps)

    def test_two_detections_in_one_lap_become_one_rep(self):
        S = _series(SESSION)
        reps = [_rep(S, 300, 400), _rep(S, 420, 545)]
        out = snap_to_laps(S, reps, SESSION_LAPS)
        self.assertEqual([r["i"] for r in out], [[300, 540]])

    def test_rep_end_index_past_last_sample(self):
        S = _series(SESSION)  # Intervals.icu end_index is exclusive: it can equal the number of samples
        rep = _rep(S, 665, 999)
        rep["i"] = [665, S.n]
        out = snap_to_laps(S, [rep], SESSION_LAPS)
        self.assertEqual(len(out), 1)

    def test_hrr60_after_snapped_rep(self):
        S = _series(SESSION)
        out = snap_to_laps(S, [_rep(S, 306, 556)], SESSION_LAPS)
        self.assertEqual(out[0]["hrr60"], 170 - 140)


class _FakeApi:
    def __init__(self, payload):
        self.payload = payload

    def activity_file(self, aid):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FetchLapsTest(unittest.TestCase):
    def test_laps_from_original_file(self):
        from coach.store import fetch_laps
        data = _fit([RECORDS, (1, 19, LAP_FIELDS, [(T0 + 600, T0, 600000, 206275)])])
        self.assertEqual(fetch_laps(_FakeApi(data), "i1"), [{"start": 0, "elapsed": 600.0, "dist": 2062.75}])

    def test_unreadable_file_gives_no_laps(self):
        from coach.store import fetch_laps
        self.assertEqual(fetch_laps(_FakeApi(b"not a fit file at all"), "i1"), [])

    def test_api_error_means_retry_later(self):
        from coach.api import ApiError
        from coach.store import fetch_laps
        self.assertIsNone(fetch_laps(_FakeApi(ApiError("HTTP 500")), "i1"))

    def test_missing_file_is_not_retried(self):
        from coach.api import ApiError
        from coach.store import fetch_laps
        self.assertEqual(fetch_laps(_FakeApi(ApiError("HTTP 404：接口或资源不存在 (/api/v1/activity/i1/file)")), "i1"), [])


if __name__ == "__main__":
    unittest.main()
