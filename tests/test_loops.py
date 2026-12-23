"""Known-length loop check: lap detection from a GPS track and the watch-distance error."""
import math
import unittest

from coach import loops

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


if __name__ == "__main__":
    unittest.main()
