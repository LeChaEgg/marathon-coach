"""Known-length loop check: lap detection from a GPS track and the watch-distance error."""
import math
import unittest

from coach import loops, metrics

LAT0, LON0 = 35.0, 139.0
CFG = {"loops": [{"name": "外圈", "length_m": 833}, {"name": "内圈", "length_m": 633}]}


def _latlng(x, y):
    return LAT0 + y / 110540, LON0 + x / (111320 * math.cos(math.radians(LAT0)))


def _ellipse(perimeter, ratio=1.8):
    """Semi-axes of an ellipse with the given perimeter (Ramanujan)."""
    b = 1.0
    a = ratio * b
    h = ((a - b) / (a + b)) ** 2
    p = math.pi * (a + b) * (1 + 3 * h / (10 + math.sqrt(4 - 3 * h)))
    return a * perimeter / p, b * perimeter / p


def _track(segments, speed=3.0, watch_scale=1.0):
    """segments: list of (kind, arg). 'loop', (perimeter, laps) | 'line', metres out and back | 'stand', seconds."""
    lat, lng, dist, time = [], [], [], []
    d, t = 0.0, 0
    x, y = 0.0, 0.0

    def emit(nx, ny, step):
        nonlocal d, t, x, y
        d += step * watch_scale
        x, y = nx, ny
        la, lo = _latlng(x, y)
        lat.append(la)
        lng.append(lo)
        dist.append(d)
        time.append(t)
        t += 1

    for kind, arg in segments:
        if kind == "loop":
            per, laps = arg
            a, b = _ellipse(per)
            cx, cy = x - a, y  # start on the ellipse's east end
            n = int(per * laps / speed)
            for k in range(1, n + 1):
                th = 2 * math.pi * k * speed / per
                emit(cx + a * math.cos(th), cy + b * math.sin(th), speed)
        elif kind == "line":
            n = int(arg / speed)
            for k in list(range(1, n + 1)) + list(range(n - 1, -1, -1)):
                emit(x, k * speed if k else 0.0, speed)
        elif kind == "stand":
            for k in range(arg):
                emit(x + 1.5 * math.sin(k), y + 1.5 * math.cos(k * 1.3), 0.0)
    return {"time": time, "distance": dist}, {"lat": lat, "lng": lng}


class LoopCheckTest(unittest.TestCase):
    def test_outer_loop_short_watch(self):
        s, ll = _track([("loop", (833, 5))], watch_scale=0.978)
        out = loops.check(s, ll, CFG)
        self.assertEqual(len(out), 1)
        x = out[0]
        self.assertEqual(x["name"], "外圈")
        self.assertGreaterEqual(x["n"], 4)
        self.assertAlmostEqual(x["err_pct"], -2.2, delta=0.5)

    def test_inner_loop_with_standing_rests(self):
        s, ll = _track([("loop", (633, 2)), ("stand", 90), ("loop", (633, 2))])
        out = loops.check(s, ll, CFG)
        self.assertEqual([x["name"] for x in out], ["内圈"])
        self.assertAlmostEqual(out[0]["err_pct"], 0.0, delta=1.0)

    def test_adding_a_shorter_loop_does_not_change_the_others(self):
        cfg = {"loops": CFG["loops"] + [{"name": "短圈", "length_m": 490}]}
        for per in (604.5, 633, 833):  # 604.5: laps at the inner loop's window edge, lost when the windows were shared
            s, ll = _track([("loop", (per, 5))])
            before, after = loops.check(s, ll, CFG), loops.check(s, ll, cfg)
            self.assertTrue(before, per)
            self.assertEqual(before, after, per)

    def test_short_loop_is_recognised(self):
        cfg = {"loops": CFG["loops"] + [{"name": "短圈", "length_m": 490}]}
        s, ll = _track([("loop", (490, 5))], watch_scale=0.97)
        out = loops.check(s, ll, cfg)
        self.assertEqual([x["name"] for x in out], ["短圈"])
        self.assertAlmostEqual(out[0]["err_pct"], -3.0, delta=0.5)

    def test_out_and_back_is_not_a_lap(self):
        s, ll = _track([("line", 330), ("line", 330)])
        self.assertEqual(loops.check(s, ll, CFG), [])

    def test_single_lap_is_not_enough(self):
        s, ll = _track([("loop", (833, 1.2))])
        self.assertEqual(loops.check(s, ll, CFG), [])

    def test_no_config_or_gps(self):
        s, ll = _track([("loop", (833, 3))])
        self.assertIsNone(loops.check(s, ll, {}))
        self.assertIsNone(loops.check(s, None, CFG))


def _summary(n, watch, nominal=833, gps=None):
    return {"name": "外圈", "nominal": nominal, "n": n, "watch": watch, "gps": gps or nominal * 0.99}


class LoopCorrectionTest(unittest.TestCase):
    def test_short_watch_is_scaled_up(self):
        c = loops.correction([_summary(10, 814)], 11500)
        self.assertEqual(c["why"], "corrected")
        self.assertAlmostEqual(c["f"], 833 / 814, places=4)

    def test_long_watch_is_scaled_down(self):
        self.assertLess(loops.correction([_summary(10, 850)], 11500)["f"], 1)

    def test_loops_are_weighted_by_distance(self):
        c = loops.correction([_summary(20, 814), _summary(17, 617, 630)], 30000)
        self.assertAlmostEqual(c["f"], (20 * 833 + 17 * 630) / (20 * 814 + 17 * 617), places=6)

    def test_accurate_watch_is_left_alone(self):
        c = loops.correction([_summary(10, 829)], 11500)
        self.assertEqual((c["f"], c["why"]), (1.0, "ok"))

    def test_too_few_laps_or_too_small_a_share(self):
        self.assertEqual(loops.correction([_summary(2, 814)], 4000)["why"], "few")
        self.assertEqual(loops.correction([_summary(4, 814)], 30000)["why"], "few")

    def test_a_loop_with_two_laps_does_not_weigh_in(self):
        c = loops.correction([_summary(2, 846), _summary(11, 491, 490)], 8000)
        self.assertEqual((c["n"], c["why"]), (11, "ok"))

    def test_mismatched_laps_do_not_decide(self):
        laps = [{"nominal": 490.0, "watch": w, "gps": 491, "secs": 155, "cx": 0, "cy": 0}
                for w in [530, 531] + [491] * 5]
        c = loops.correction(loops.summarize(laps, [("公司跑道", 490.0)]), 4000)
        self.assertEqual(c["why"], "ok")

    def test_another_route_or_no_laps_gives_nothing(self):
        self.assertIsNone(loops.correction([_summary(10, 808, gps=810)], 11500))
        self.assertIsNone(loops.correction([_summary(9, 479, 490, gps=472)], 5100))  # a 473 m loop, not the 490 m one
        self.assertIsNone(loops.correction([], 11500))
        self.assertIsNone(loops.correction(None, 11500))


class ScoreCorrectionTest(unittest.TestCase):
    """The same run seen by an accurate watch and by one that reads 2.3 % short must score alike."""

    CFG = {**CFG, "athlete": {"weight_kg": 58.0}, "hr": {"max": 195, "lthr": 173, "zones": [147, 156, 163, 172, 177, 182, 195]}, "pb": {},
           "score": {"aerobic_hr": [120, 163], "threshold_hr": [157, 177], "speed_hr_floor": 172,
                     "weights": {"aerobic": 0.3, "threshold": 0.4, "speed": 0.1, "endurance": 0.2}}}

    def _run(self, scale, segments=(("loop", (833, 14)),), latlng=True):
        s, ll = _track(list(segments), watch_scale=scale)
        n = len(s["time"])
        s.update(heartrate=[136] * n, velocity_smooth=[3.0 * scale] * n, cadence=[89] * n)
        act = {"id": "x", "start_date_local": "2026-12-29T07:00:00", "type": "Run", "distance": s["distance"][-1],
               "moving_time": n, "elapsed_time": n, "average_heartrate": 136, "device_name": "W"}
        return metrics.analyze_run(act, None, s, self.CFG, None, 65, "固定", None, ll if latlng else None)

    def test_score_and_bins_match_the_accurate_watch(self):
        good, short, raw = self._run(1.0), self._run(0.977), self._run(0.977, latlng=False)
        self.assertEqual(good["dist_corr"]["why"], "ok")
        self.assertEqual(short["dist_corr"]["why"], "corrected")
        self.assertAlmostEqual(short["score"]["composite"], good["score"]["composite"], delta=0.25)
        self.assertAlmostEqual(short["bins"][5][1], good["bins"][5][1], delta=0.015)
        self.assertGreater(good["score"]["composite"] - raw["score"]["composite"], 1.0)
        self.assertAlmostEqual(short["dist_corr"]["raw"], raw["score"]["composite"], places=6)

    def test_watch_distance_and_pace_stay_raw(self):
        short, raw = self._run(0.977), self._run(0.977, latlng=False)
        for k in ("dist", "speed", "ef", "splits", "best_dist", "type_auto"):
            self.assertEqual(short[k], raw[k], k)

    def test_no_loop_means_no_correction(self):
        m = self._run(0.977, segments=(("line", 6000),))
        self.assertIsNone(m["dist_corr"])


if __name__ == "__main__":
    unittest.main()
