"""Device laps: FIT parsing and snapping detected reps to the watch's own lap boundaries."""
import gzip
import struct
import unittest

from coach import fit
from coach.metrics import Series, lap_reps, snap_to_laps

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


def _laps(profile):
    """One lap per profile step (like a watch workout: one lap per step)."""
    out, t = [], 0
    for n, _ in profile:
        out.append({"start": t, "elapsed": n, "dist": None})
        t += n
    return out


# warm-up 600 s, 2 strides (20 s fast / 40 s jog), 3 x (240 s rep / 120 s walk), cool-down 400 s
WORKOUT = [(600, 3.0), (20, 4.2), (40, 2.8), (20, 4.2), (40, 2.8),
           (240, 4.4), (120, 1.5), (240, 4.4), (120, 1.5), (240, 4.4), (120, 1.5), (400, 3.0)]


class LapRepsTest(unittest.TestCase):
    def test_workout_laps_are_the_reps_and_strides(self):
        S = _series(WORKOUT)
        reps, strides = lap_reps(S, _laps(WORKOUT))
        self.assertEqual([r["i"] for r in reps], [[720, 960], [1080, 1320], [1440, 1680]])
        self.assertEqual([r["i"] for r in strides], [[600, 620], [660, 680]])
        self.assertTrue(all(r.get("lap") for r in reps + strides))
        self.assertAlmostEqual(reps[0]["speed"], 4.4, delta=0.05)

    def test_easy_run_with_stride_laps(self):
        prof = [(3600, 3.1), (20, 4.3), (60, 2.9), (20, 4.3), (60, 2.9)]
        reps, strides = lap_reps(_series(prof), _laps(prof))
        self.assertEqual(reps, [])
        self.assertEqual(len(strides), 2)

    def test_warm_up_and_cool_down_laps_are_not_reps(self):
        # recoveries are slow jogs, so the warm-up/cool-down pace sits well above the slowest running
        prof = [(900, 3.1), (240, 4.4), (180, 2.3), (240, 4.4), (180, 2.3), (240, 4.4), (180, 2.3), (900, 3.2)]
        reps, _ = lap_reps(_series(prof), _laps(prof))
        self.assertEqual(len(reps), 3)

    def test_consecutive_work_laps_are_one_rep(self):
        # a tempo block the watch split into two laps (e.g. a lap press mid-block): one continuous rep
        prof = [(600, 3.0), (300, 4.0), (300, 4.0), (600, 3.0)]
        reps, _ = lap_reps(_series(prof), _laps(prof))
        self.assertEqual([r["i"] for r in reps], [[600, 1200]])

    def test_200m_reps_are_reps_not_strides(self):
        prof = [(600, 3.0)] + [(40, 5.0), (60, 2.0)] * 6 + [(600, 3.0)]
        reps, strides = lap_reps(_series(prof), _laps(prof))
        self.assertEqual((len(reps), len(strides)), (6, 0))

    def test_standing_lap_is_not_a_rep(self):
        # drills: 10 s of running, then 50 s standing within one lap
        prof = [(600, 3.0), (10, 4.4), (50, 0.0), (600, 3.0), (240, 4.4), (120, 1.5), (300, 3.0)]
        laps = _laps(prof)
        laps[1:3] = [{"start": 600, "elapsed": 60, "dist": None}]
        reps, _ = lap_reps(_series(prof), laps)
        self.assertEqual([r["i"] for r in reps], [[1260, 1500]])

    def test_strides_with_modest_lap_average(self):
        # a 20 s stride lap includes the acceleration, so its average is only ~13 % above the easy pace
        prof = [(3600, 3.1), (20, 3.5), (60, 2.9), (20, 3.5), (60, 2.9)]
        reps, strides = lap_reps(_series(prof), _laps(prof))
        self.assertEqual((len(reps), len(strides)), (0, 2))

    def test_reps_12_percent_faster_than_jog(self):
        prof = [(600, 3.0)] + [(240, 3.36), (120, 1.5)] * 3 + [(300, 3.0)]
        reps, _ = lap_reps(_series(prof), _laps(prof))
        self.assertEqual(len(reps), 3)

    def test_slightly_slower_remainder_lap_joins_its_rep(self):
        # Garmin auto-laps 1 km inside a step: 1000 m lap + a remainder lap a little slower (-5 %)
        # jog reference 3.45 → work from 3.80; the 3.75 remainder only gets in by joining its 1 km lap
        prof = [(300, 3.45)] + [(255, 3.92), (225, 3.75), (210, 1.4)] * 3 + [(600, 3.45)]
        reps, _ = lap_reps(_series(prof), _laps(prof))
        self.assertEqual([r["i"] for r in reps], [[300, 780], [990, 1470], [1680, 2160]])

    def test_too_few_laps_fall_back(self):
        prof = [(3000, 3.0), (2700, 3.8)]  # e.g. 21 km easy + 10 km marathon pace as two laps
        self.assertIsNone(lap_reps(_series(prof), _laps(prof)))

    def test_auto_km_laps_fall_back(self):
        S = _series([(600, 3.0), (500, 4.4), (300, 3.0)])
        ends = [i for i in range(1, S.n) if int(S.d[i] // 1000) > int(S.d[i - 1] // 1000)]
        starts = [0] + ends
        auto = [{"start": a, "elapsed": b - a, "dist": S.d[b] - S.d[a]} for a, b in zip(starts, ends + [S.n - 1])]
        self.assertIsNone(lap_reps(S, auto))

    def test_no_fast_lap_falls_back(self):
        # fartlek inside one long lap: the laps say nothing about the surges
        prof = [(600, 3.0), (60, 4.4), (120, 3.0), (60, 4.4), (120, 3.0), (60, 4.4), (600, 3.0)]
        laps = [{"start": 0, "elapsed": 600}, {"start": 600, "elapsed": 1020}, {"start": 1620, "elapsed": 1}]
        self.assertIsNone(lap_reps(_series(prof), laps))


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
