"""Quantitative run analysis from Intervals.icu activity + streams."""
import bisect
import math

from .util import linreg, mean, median, stdev

METRICS_VERSION = 15  # 14: reps/strides from workout laps; 15: score and AeI corrected by known-loop distance

RUN_TYPES = {"Run", "VirtualRun", "TrailRun"}
QUALITY_TYPES = {"interval", "threshold", "tempo", "long_quality", "race"}

TYPE_LABEL = {
    "race": "比赛/测试",
    "interval": "间歇",
    "threshold": "乳酸阈",
    "tempo": "节奏/马配",
    "long_quality": "长距离+质量段",
    "long": "长距离",
    "easy": "轻松跑",
    "recovery": "恢复跑",
    "short": "短跑/热身",
}
# which types are compared with each other
TYPE_GROUP = {
    "race": "race", "interval": "interval",
    "threshold": "tempo", "tempo": "tempo",
    "long_quality": "long", "long": "long",
    "easy": "easy", "recovery": "easy", "short": "short",
}
GROUP_LABEL = {"race": "比赛/测试", "interval": "间歇课", "tempo": "节奏/阈值课",
               "long": "长距离", "easy": "轻松/恢复跑", "short": "短跑"}

BEST_DISTANCES = [(400, "400m"), (1000, "1km"), (1609, "1mile"), (3000, "3km"), (5000, "5km"),
                  (10000, "10km"), (15000, "15km"), (21097.5, "半马"), (30000, "30km"), (42195, "全马")]
BEST_DURATIONS = [(600, "10min"), (1200, "20min"), (1800, "30min"), (3600, "60min")]

DEFAULT_SLOPE = 0.022  # m/s per bpm, used when pooled fit is not reliable

# Altitude: the watch's barometric altitude is preferred over Intervals' DEM correction
# (fixed_altitude), which adds false climbs on loops, slopes, bridges and embankments.
ALT_TRIM_S = 120          # barometer settles after the start: hold the first 2 min at the settled value
ALT_STEP_M = 2.0          # a step between valid samples >= 2 m and > 1.5 m/s is an artifact, not terrain
ALT_STEP_RATE = 1.5
ALT_MAX_STEPS = 5         # more artifacts than this -> barometer unreliable, use DEM
GRADE_DEADBAND_M = 1.0    # |delta z| < 1 m over a segment counts as flat (barometer noise)
GAIN_HYST_M = 2.0         # climb/descent counted only after a 2 m reversal


def is_run(a):
    return a.get("type") in RUN_TYPES


def is_placeholder(a):
    return bool(a.get("_note")) or (a.get("source") == "STRAVA" and not a.get("moving_time"))


def device_era(a):
    name = (a.get("device_name") or "").lower()
    if name.startswith("watch") or any(k in name for k in ("apple", "ultra", "intervals companion")):
        return "apple"
    if any(k in name for k in ("forerunner", "fenix", "garmin", "epix", "venu", "enduro", "instinct", "vivo")):
        return "garmin"
    return "other"


# ---------------------------------------------------------------- helpers

def _ffill(xs):
    out, last = [], None
    for x in xs:
        if x is not None:
            last = x
        out.append(last)
    return out


def _rolling(xs, w):
    out, acc, q = [], 0.0, []
    for x in xs:
        x = 0.0 if x is None else x
        q.append(x)
        acc += x
        if len(q) > w:
            acc -= q.pop(0)
        out.append(acc / len(q))
    return out


def _fill_gaps(vals, d):
    """Fill None by linear interpolation along distance; hold the ends. None if no valid sample."""
    idx = [i for i, x in enumerate(vals) if x is not None]
    if not idx:
        return None
    out = list(vals)
    for p, i in zip(idx, idx[1:]):
        if i - p > 1:
            span = d[i] - d[p]
            for k in range(p + 1, i):
                fr = (d[k] - d[p]) / span if span > 0 else (k - p) / (i - p)
                out[k] = vals[p] + (vals[i] - vals[p]) * fr
    for k in range(idx[0]):
        out[k] = vals[idx[0]]
    for k in range(idx[-1] + 1, len(out)):
        out[k] = vals[idx[-1]]
    return out


def _clean_watch_alt(alt, t, d):
    """Barometric altitude: remove single-step artifacts (0.0 placeholders, recalibration jumps),
    fill gaps along distance, hold the first ALT_TRIM_S seconds. Returns (series, n_steps)."""
    idx = [i for i, x in enumerate(alt) if x is not None]
    if not idx:
        return None, 0
    vals, shift, steps = list(alt), 0.0, 0
    for p, i in zip(idx, idx[1:]):
        dz = alt[i] - alt[p]
        if t[i] > ALT_TRIM_S and abs(dz) >= ALT_STEP_M and abs(dz) / max(1, t[i] - t[p]) > ALT_STEP_RATE:
            shift -= dz
            steps += 1
        vals[i] = alt[i] + shift
    vals = _fill_gaps(vals, d)
    k0 = next((k for k, tt in enumerate(t) if tt >= ALT_TRIM_S), None)
    if k0:
        vals[:k0] = [vals[k0]] * k0
    return vals, steps


def pick_altitude(s, t, d):
    """(altitude series or None, source): watch barometer first, Intervals DEM as fallback."""
    n = len(t)
    if not n:
        return None, None
    raw, dem = s.get("altitude") or [], s.get("fixed_altitude") or []
    dem_f = _fill_gaps(dem, d) if len(dem) == n else None
    if len(raw) == n and sum(x is not None for x in raw) >= 0.5 * n:
        watch, steps = _clean_watch_alt(raw, t, d)
        flat = (max(watch) - min(watch) < 0.3 and t[-1] >= 600
                and dem_f and max(dem_f) - min(dem_f) >= 10)  # flat-lined: no barometer
        if steps <= ALT_MAX_STEPS and not flat:
            return watch, "watch"
    if dem_f:
        return dem_f, "dem"
    return None, None


def _gain_loss(alt, a, b, thr=GAIN_HYST_M):
    """Climb/descent between turning points confirmed by a reversal of >= thr metres."""
    gain = loss = 0.0
    anchor = ext = alt[a]
    up = None
    for i in range(a + 1, b + 1):
        x = alt[i]
        if up is None:
            if abs(x - anchor) >= thr:
                up, ext = x > anchor, x
        elif up:
            if x > ext:
                ext = x
            elif ext - x >= thr:
                gain += ext - anchor
                anchor, ext, up = ext, x, False
        else:
            if x < ext:
                ext = x
            elif x - ext >= thr:
                loss += anchor - ext
                anchor, ext, up = ext, x, True
    if up:
        gain += ext - anchor
    elif up is False:
        loss += anchor - ext
    return gain, loss


class Series:
    def __init__(self, s):
        self.t = s.get("time") or []
        self.n = len(self.t)
        self.d = _ffill(s.get("distance") or [0.0] * self.n)
        self.d = [x or 0.0 for x in self.d]
        self.hr = s.get("heartrate") or [None] * self.n
        self.v = s.get("velocity_smooth") or [None] * self.n
        cad = s.get("cadence") or [None] * self.n
        med = median([c for c in cad if c])
        self.cad = [c * 2 if (c and med and med < 120) else c for c in cad]  # -> steps/min
        alt, self.alt_src = pick_altitude(s, self.t, self.d)
        self.alt = _rolling(alt, 15) if alt else None
        self.watts = s.get("watts") or [None] * self.n
        self.gct = s.get("stance_time") or [None] * self.n
        self.vo = s.get("vertical_oscillation") or [None] * self.n
        self.step = s.get("step_length") or [None] * self.n
        self.dt = [0.0] + [max(0.0, self.t[i] - self.t[i - 1]) for i in range(1, self.n)]
        self.dd = [0.0] + [max(0.0, self.d[i] - self.d[i - 1]) for i in range(1, self.n)]
        if any(self.dd[i] > 7.0 * max(self.dt[i], 1) for i in range(self.n)):  # GPS jumps
            self.dd = [0.0 if dd > 7.0 * max(dt_, 1) else dd for dd, dt_ in zip(self.dd, self.dt)]
            acc, self.d = 0.0, []
            for dd in self.dd:
                acc += dd
                self.d.append(acc)
        self.mov = [self.dt[i] > 0 and self.dd[i] / self.dt[i] >= 0.8 for i in range(self.n)]
        self.running = [self.mov[i] and (self.v[i] or 0) >= 2.2 for i in range(self.n)]
        acc, self.mt_cum = 0.0, []
        for i in range(self.n):
            if self.mov[i]:
                acc += self.dt[i]
            self.mt_cum.append(acc)

    def wavg(self, xs, a, b, positive=True, mask=None):
        mask = mask or self.mov
        num = den = 0.0
        for i in range(a + 1, b + 1):
            x = xs[i]
            if x is None or not mask[i] or (positive and x <= 0):
                continue
            num += x * self.dt[i]
            den += self.dt[i]
        return num / den if den else None

    def vmax(self, xs, a, b):
        vals = [xs[i] for i in range(a, b + 1) if xs[i] is not None]
        return max(vals) if vals else None

    def seg(self, a, b):
        dist = self.d[b] - self.d[a]
        mt = self.mt_cum[b] - self.mt_cum[a]
        out = {
            "dist": dist, "mt": mt, "et": self.t[b] - self.t[a],
            "speed": dist / mt if mt else None,
            "hr": self.wavg(self.hr, a, b), "hr_max": self.vmax(self.hr, a, b),
            "cad": self.wavg(self.cad, a, b), "watts": self.wavg(self.watts, a, b),
        }
        if self.alt:
            out["gain"], out["loss"] = _gain_loss(self.alt, a, b)
            dz = self.alt[b] - self.alt[a]
            grade = dz / dist if dist > 50 and abs(dz) >= GRADE_DEADBAND_M else 0.0
            out["grade"] = grade
            if out["speed"]:
                g = grade * 100
                factor = 1 + 0.033 * g if g >= 0 else 1 + 0.018 * g
                out["gap_speed"] = out["speed"] * factor
        return out

    def idx_at_mt(self, sec):
        for i, m in enumerate(self.mt_cum):
            if m >= sec:
                return i
        return self.n - 1


# ---------------------------------------------------------------- pieces

def km_splits(S):
    splits, start, k = [], 0, 1
    for i in range(S.n):
        if S.d[i] >= k * 1000:
            sg = S.seg(start, i)
            sg["km"] = k
            splits.append(sg)
            start, k = i, k + 1
    if S.n and S.d[-1] - S.d[start] >= 200:
        sg = S.seg(start, S.n - 1)
        sg["km"] = round(S.d[-1] / 1000, 2)
        sg["partial"] = True
        splits.append(sg)
    return splits


def best_by_distance(S, D):
    if not S.n or S.d[-1] < D:
        return None
    best, i = None, 0
    for j in range(S.n):
        while i + 1 < j and S.d[j] - S.d[i + 1] >= D:
            i += 1
        span = S.d[j] - S.d[i]
        if span >= D:
            el = (S.t[j] - S.t[i]) * D / span
            if best is None or el < best[0]:
                best = (el, i, j)
    if not best:
        return None
    el, i, j = best
    return {"time": el, "hr": S.wavg(S.hr, i, j), "start_km": S.d[i] / 1000}


def best_by_duration(S, W):
    if not S.n or S.t[-1] < W:
        return None
    best, i = None, 0
    for j in range(S.n):
        while i + 1 < j and S.t[j] - S.t[i + 1] >= W:
            i += 1
        if S.t[j] - S.t[i] >= W:
            sp = (S.d[j] - S.d[i]) / (S.t[j] - S.t[i])
            if best is None or sp > best[0]:
                best = (sp, i, j)
    if not best:
        return None
    sp, i, j = best
    return {"speed": sp, "hr": S.wavg(S.hr, i, j), "start_km": S.d[i] / 1000}


def aerobic_bins(S, warmup=480, win=60):
    bins, i = [], S.idx_at_mt(warmup)
    while i < S.n - 1:
        j = i
        while j < S.n - 1 and S.mt_cum[j] - S.mt_cum[i] < win:
            j += 1
        if S.mt_cum[j] - S.mt_cum[i] < win * 0.9:
            break
        sg = S.seg(i, j)
        ok = (sg["et"] <= win * 1.1 and sg["hr"] and sg["hr"] >= 90 and sg["speed"] and sg["speed"] >= 1.8
              and abs(sg.get("grade", 0.0)) <= 0.03)
        if ok:
            bins.append([round(sg["hr"], 1), round(sg["speed"], 3)])
        i = j
    return bins


def _quantile(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None


def _moving_speeds(S):
    return [S.v[i] if (S.v[i] is not None and S.mov[i]) else 0.0 for i in range(S.n)]


def _jog_speed(vs):
    return _quantile([x for x in vs if x > 1.8], 0.30)


def detect_surges(S, thr_speed=None):
    """Stream-based detection of faster segments (reps and strides).

    The reference is the 30th percentile of running speed (the jog/easy part), so sessions where
    reps fill half the run are still detected. Hysteresis: enter at +10%, leave below 93% of that.
    """
    vs = _moving_speeds(S)
    base = _jog_speed(vs)
    if not base:
        return [], []
    enter = max(base * 1.10, 0.75 * thr_speed if thr_speed else 0)
    leave = enter * 0.93
    sm = _rolling(vs, 5)
    segs, a = [], None
    for i, x in enumerate(sm):
        if a is None and x >= enter:
            a = i
        elif a is not None and x < leave:
            segs.append([a, i - 1])
            a = None
    if a is not None:
        segs.append([a, S.n - 1])
    merged = []
    for sg in segs:
        if merged and S.t[sg[0]] - S.t[merged[-1][1]] < 20:
            merged[-1][1] = sg[1]
        else:
            merged.append(sg)
    reps, strides = [], []
    for a, b in merged:
        dur = S.t[b] - S.t[a]
        if dur < 8:
            continue
        sg = S.seg(a, b)
        if not sg["speed"] or sg["speed"] < enter * 0.98:
            continue
        sg["end_s"] = S.t[b]
        sg["i"] = [a, b]
        sg["start_s"] = S.t[a]
        _add_hrr60(S, sg, b)
        (reps if dur >= 45 else strides).append(sg)
    return reps, strides


def _add_hrr60(S, sg, b):
    j = min(S.n - 1, next((k for k in range(b, S.n) if S.t[k] - S.t[b] >= 60), S.n - 1))
    if S.hr[j] and sg["hr_max"]:
        sg["hrr60"] = sg["hr_max"] - S.hr[j]


def icu_reps(detail):
    ivs = (detail or {}).get("icu_intervals") or []
    work = [x for x in ivs if x.get("type") == "WORK" and x.get("average_speed")]
    rec = [x for x in ivs if x.get("type") in ("RECOVERY", "REST") and x.get("average_speed")]
    if len(work) < 3 or len(rec) < 2:
        return None
    ws, rs = median([x["average_speed"] for x in work]), median([x["average_speed"] for x in rec])
    if not rs or ws < rs * 1.15:
        return None
    return [{"dist": x.get("distance") or 0, "mt": x.get("moving_time") or 0, "speed": x["average_speed"],
             "hr": x.get("average_heartrate"), "hr_max": x.get("max_heartrate"),
             "cad": (x.get("average_cadence") or 0) * (2 if (x.get("average_cadence") or 0) < 120 else 1) or None,
             "i": [x["start_index"], x["end_index"]] if x.get("end_index") else None}
            for x in work]


LAP_MIN_OVERLAP = 0.5    # a device lap belongs to a rep when ≥50 % of the lap lies inside the detected rep
LAP_SNAP_MIN_SPEED = 0.98  # true rep edges cut the slow run-in/run-out, so the snapped rep must not get slower
                           # (guards against auto-laps every 1 km that don't line up with the effort)
AUTO_LAP_DISTANCES = (1000.0, 1609.344)  # auto-split every 1 km / 1 mile: laps unrelated to where efforts start


def _auto_laps(laps):
    ds = [L.get("dist") for L in laps[:-1] if L.get("dist")]
    return len(ds) >= 2 and any(sum(abs(x - D) <= 0.02 * D for x in ds) >= 0.5 * len(ds) for D in AUTO_LAP_DISTANCES)


LAP_WORK_FACTOR = 1.10    # a lap is a work step when it is ≥10 % faster than the jog/easy reference
LAP_JOIN = 0.95           # a lap next to a work lap and within 5 % of its pace is part of the same rep
LAP_REP_MIN_S = 30        # work laps ≥30 s are reps (200 m repeats ≈ 40 s), shorter ones strides
LAP_MIN_S = 8             # shorter laps are stray button presses


def _lap_bounds(S, laps):
    out = []
    for L in laps:
        a = min(S.n - 1, bisect.bisect_left(S.t, L["start"]))
        b = min(S.n - 1, bisect.bisect_left(S.t, L["start"] + L["elapsed"]))
        if b > a:
            out.append((a, b))
    return out


def lap_reps(S, laps, thr_speed=None):
    """Reps and strides straight from the watch's laps: a workout writes one lap per step.

    A lap is a work step when its pace over elapsed time (standing still counts, so drill laps don't pass)
    is clearly faster than the jog/easy reference (30th percentile of running speed, as in detect_surges).
    A lap right next to a work lap and within 5 % of its pace joins it (Garmin splits a step into a 1 km
    auto-lap plus a slightly slower remainder). Consecutive work laps are one rep. ≥30 s → rep, shorter →
    stride. Returns None (use stream detection) when the laps can't describe the session: <3 laps,
    auto 1 km / 1 mile splits, or no lap clearly faster.
    """
    if not laps or not S.n or _auto_laps(laps):
        return None
    bounds = _lap_bounds(S, laps)
    base = _jog_speed(_moving_speeds(S))
    if len(bounds) < 3 or not base:
        return None
    enter = max(base * LAP_WORK_FACTOR, 0.75 * thr_speed if thr_speed else 0)
    sp = [(S.d[b] - S.d[a]) / (S.t[b] - S.t[a]) if S.t[b] - S.t[a] >= LAP_MIN_S else 0.0 for a, b in bounds]
    hot = [x >= enter for x in sp]
    near = lambda k, j: 0 <= j < len(sp) and hot[j] and bounds[j][1 - (j > k)] == bounds[k][j > k]
    is_work = [hot[k] or (sp[k] > 0 and any(near(k, j) and sp[k] >= LAP_JOIN * sp[j] for j in (k - 1, k + 1)))
               for k in range(len(sp))]
    work = []
    for (a, b), w in zip(bounds, is_work):
        if not w:
            continue
        if work and work[-1][1] == a:
            work[-1] = (work[-1][0], b)
        else:
            work.append((a, b))
    reps, strides = [], []
    for a, b in work:
        sg = S.seg(a, b)
        if not sg["speed"]:
            continue
        sg.update({"i": [a, b], "start_s": S.t[a], "end_s": S.t[b], "lap": True})
        _add_hrr60(S, sg, b)
        (reps if S.t[b] - S.t[a] >= LAP_REP_MIN_S else strides).append(sg)
    return (reps, strides) if reps or strides else None


def snap_to_laps(S, reps, laps):
    """Move detected rep edges (Intervals.icu auto-intervals or stream surges) onto the watch's laps.

    Intervals.icu's detected edges are typically 3-7 s late at the start and 6-18 s late at the end, so a
    rep picks up the run-out and walking (2026-12-16: rep 2 read 1005 m @4:00 vs the watch's 1.00 km @3:50).
    """
    if not laps or not reps or not S.n or _auto_laps(laps):
        return reps
    bounds = _lap_bounds(S, laps)
    out = []
    for r in reps:
        if not r.get("i") or not r.get("speed"):
            out.append(r)
            continue
        a, b = min(r["i"][0], S.n - 1), min(r["i"][1], S.n - 1)  # Intervals' end_index is exclusive
        hit = [(la, lb) for la, lb in bounds
               if min(S.t[b], S.t[lb]) - max(S.t[a], S.t[la]) >= LAP_MIN_OVERLAP * (S.t[lb] - S.t[la])]
        if not hit:
            out.append(r)
            continue
        na, nb = hit[0][0], hit[-1][1]
        sg = S.seg(na, nb)
        if not sg["speed"] or sg["speed"] < LAP_SNAP_MIN_SPEED * r["speed"]:
            out.append(r)
            continue
        sg.update({"i": [na, nb], "start_s": S.t[na], "end_s": S.t[nb], "lap": True})
        _add_hrr60(S, sg, nb)
        out.append(sg)
    snapped = [r["i"] for r in out if r.get("lap")]
    res = []
    for r in out:  # drop detections that fall inside another rep's lap (Intervals split one lap in two)
        if not r.get("lap") and r.get("i") and any(x[0] <= r["i"][0] and r["i"][1] <= x[1] for x in snapped):
            continue
        if r.get("lap") and res and res[-1].get("i") == r["i"]:
            continue
        res.append(r)
    return res


def longest_block_above(S, hr_floor, smooth=60):
    hs = _rolling(_ffill(S.hr), smooth)
    best = cur = 0.0
    for i in range(S.n):
        if S.hr[i] is not None and hs[i] >= hr_floor and S.mov[i]:
            cur += S.dt[i]
            best = max(best, cur)
        elif S.dt[i] > 0:
            cur = 0.0
    return best


def dynamics(S, a, b, act=None):
    """Running dynamics on running samples only (walk breaks excluded)."""
    mk = S.running if sum(S.running[a:b + 1]) > 60 else S.mov
    out = {k: S.wavg(xs, a, b, mask=mk) for k, xs in
           (("cad", S.cad), ("watts", S.watts), ("gct", S.gct), ("vo", S.vo), ("step", S.step))}
    if out["step"] and out["step"] > 10:
        out["step"] /= 1000.0
    if not out["step"]:
        seg = S.seg(a, b)
        if seg["speed"] and out["cad"]:
            out["step"] = seg["speed"] / (out["cad"] / 60)
    if out["vo"] and out["step"]:
        out["vr"] = out["vo"] / 10 / (out["step"] * 100) * 100  # VO(cm)/step(cm) %
    return out


# ---------------------------------------------------------------- main

def classify(act, dist_km, mt_min, zone_secs, sustained_min, reps, cfg):
    name = (act.get("name") or "").lower()
    if act.get("race") or any(k in name for k in ("race", "比赛", "测试", "test")):
        return "race"
    if dist_km < 3:
        return "short"
    thr_speed = act.get("threshold_pace") or 1000 / 240
    hard = [r for r in reps or [] if (r.get("speed") or 0) >= 0.9 * thr_speed
            or (r.get("hr") or 0) > cfg["hr"]["zones"][2]]
    is_interval = len(hard) >= 3 and sum(r["mt"] for r in hard) >= 240
    z = zone_secs or [0] * 7
    z3p, z4p = sum(z[2:]) / 60, sum(z[3:]) / 60
    long_ = dist_km >= 16 or mt_min >= 90
    if long_:
        return "long_quality" if (sustained_min >= 20 or is_interval) else "long"
    if is_interval:
        return "interval"
    if sustained_min >= 15 or z3p >= 20:
        return "threshold" if z4p >= 12 else "tempo"
    lthr = cfg["hr"]["lthr"]
    if (act.get("average_heartrate") or 999) <= 0.78 * lthr and dist_km < 12:
        return "recovery"
    return "easy"


def analyze_run(act, detail, streams, cfg, override_type=None, rhr=None, rhr_src=None, wx=None, latlng=None):
    S = Series(streams or {})
    zones = cfg["hr"]["zones"]
    dist = act.get("distance") or (S.d[-1] if S.n else 0)
    mt = act.get("moving_time") or (S.mt_cum[-1] if S.n else 0)
    m = {
        "v": METRICS_VERSION, "id": act["id"], "date": act["start_date_local"][:10],
        "start": act["start_date_local"], "name": act.get("name"), "sport": act.get("type"),
        "treadmill": act.get("type") == "VirtualRun" or bool(act.get("trainer")),
        "era": device_era(act), "device": act.get("device_name"),
        "dist": dist, "mt": mt, "et": act.get("elapsed_time"),
        "speed": dist / mt if mt else None, "gap_speed": act.get("gap"),
        "hr": act.get("average_heartrate"), "hr_max": act.get("max_heartrate"),
        "load": act.get("icu_training_load"), "trimp": act.get("trimp"),
        "rpe": act.get("icu_rpe"), "feel": act.get("feel"),
        "icu_decoupling": act.get("decoupling"), "elev_gain": act.get("total_elevation_gain"),
        "icu_elev_gain": act.get("total_elevation_gain"), "icu_gap_speed": act.get("gap"), "alt_src": S.alt_src,
        "zone_secs": act.get("icu_hr_zone_times"), "has_streams": S.n > 0,
        "analyzed": act.get("analyzed"),
    }
    if m["speed"] and m["hr"]:
        m["ef"] = m["speed"] * 60 / m["hr"]  # m/min per bpm
    reps, strides = ([], [])
    SC = S  # series behind the score and AeI: corrected when the run's own laps show the watch is off
    if S.n > 10:
        m["splits"] = km_splits(S)
        if S.alt:  # local GAP / climb from the chosen altitude source (Intervals' use its DEM)
            gs = [s for s in m["splits"] if s.get("gap_speed") and s.get("speed")]
            if gs and m["speed"]:  # distance-weighted grade factor applied to the official average speed
                m["gap_speed"] = m["speed"] * sum(s["gap_speed"] * s["mt"] for s in gs) / sum(s["speed"] * s["mt"] for s in gs)
            m["elev_gain"] = _gain_loss(S.alt, 0, S.n - 1)[0]
        full = [s for s in m["splits"] if not s.get("partial") and s["speed"]]
        if len(full) >= 3:
            paces = [1000 / s["speed"] for s in full]
            m["split_cv"] = stdev(paces) / mean(paces) * 100 if stdev(paces) else 0.0
        # halves & thirds after 5-min warmup
        w = S.idx_at_mt(300)
        total_mt = S.mt_cum[-1]
        if total_mt - 300 > 900:
            mid = S.idx_at_mt(300 + (total_mt - 300) / 2)
            h1, h2 = S.seg(w, mid), S.seg(mid, S.n - 1)
            m["halves"] = [h1, h2]
            if h1["speed"] and h1["hr"] and h2["speed"] and h2["hr"]:
                ef1, ef2 = h1["speed"] / h1["hr"], h2["speed"] / h2["hr"]
                m["decoupling"] = (ef1 - ef2) / ef1 * 100
            t1 = S.idx_at_mt(300 + (total_mt - 300) / 3)
            t2 = S.idx_at_mt(300 + (total_mt - 300) * 2 / 3)
            m["thirds"] = [S.seg(w, t1), S.seg(t1, t2), S.seg(t2, S.n - 1)]
            m["dyn_thirds"] = [dynamics(S, w, t1), dynamics(S, t2, S.n - 1)]
        m["dyn"] = dynamics(S, 0, S.n - 1)
        pb_speed = max([{"5km": 5000, "10km": 10000, "半马": 21097.5}.get(k, 0) / v
                        for k, v in cfg.get("pb", {}).items() if v] or [4.2])
        m["best_dist"] = {}
        for D, lbl in BEST_DISTANCES:
            r = best_by_distance(S, D)
            cap = pb_speed * (1.45 if D <= 400 else 1.25 if D <= 1000 else 1.2 if D <= 1609 else 1.12 if D <= 3000 else 1.08)
            if r and D / r["time"] <= cap:
                m["best_dist"][lbl] = r
        m["best_dur"] = {lbl: r for W, lbl in BEST_DURATIONS if (r := best_by_duration(S, W))}
        laps = (detail or {}).get("laps")
        lr = lap_reps(S, laps, act.get("threshold_pace"))
        if lr:  # the watch's workout steps
            reps, strides = lr
        else:
            reps, strides = detect_surges(S, act.get("threshold_pace"))
            ir = icu_reps(detail)
            if ir:
                reps = ir
            reps = snap_to_laps(S, reps, laps)
        m["laps_n"] = len(laps or [])
        m["reps"], m["strides"] = reps, strides
        m["sustained_z3_min"] = longest_block_above(S, zones[1] + 1) / 60
        m["sustained_z4_min"] = longest_block_above(S, zones[2] + 1) / 60
        if latlng:
            from .loops import check, correction, scaled
            m["loops"] = check(streams, latlng, cfg)
            m["dist_corr"] = correction(m["loops"], dist)
            if m["dist_corr"] and m["dist_corr"]["f"] != 1.0:
                SC = Series(scaled(streams, m["dist_corr"]["f"]))
        m["bins"] = aerobic_bins(SC)
    m["type_auto"] = classify(act, dist / 1000, mt / 60, m["zone_secs"], m.get("sustained_z3_min", 0), reps, cfg)
    m["type"] = override_type or m["type_auto"]
    if m["type"] == "interval" or m["treadmill"]:
        m["bins_for_fit"] = False
    else:
        m["bins_for_fit"] = True
    m["score_key"] = score_key(rhr, wx)
    if S.n > 10 and rhr:
        from .scoring import score_run
        m["score"] = score_run(S, m, cfg, rhr, rhr_src, wx)
        if SC is not S:  # reps keep their indices and durations; only distance and speed change
            m["dist_corr"]["raw"] = (m["score"] or {}).get("composite")
            f = m["dist_corr"]["f"]
            m["score"] = score_run(SC, {**m, "dist": dist * f, "speed": (m["speed"] or 0) * f}, cfg, rhr, rhr_src, wx)
    return m


def score_key(rhr, wx):
    return f"{rhr}|{round(wx['temp'], 1) if wx else '-'}|{round(wx['dew'], 1) if wx else '-'}"


def basic_run_metrics(act, cfg, override_type=None):
    """For runs without streams (placeholders excluded)."""
    return analyze_run(act, None, None, cfg, override_type)


# ---------------------------------------------------------------- aerobic model

def pooled_fit(metrics_list):
    xs, ys = [], []
    for m in metrics_list:
        if m.get("bins_for_fit") and m.get("bins"):
            for h, s in m["bins"]:
                xs.append(h)
                ys.append(s)
    if len(xs) < 30 or (max(xs) - min(xs)) < 12:
        return None
    r = linreg(xs, ys)
    if not r:
        return None
    a, b, r2 = r
    return {"a": a, "b": b, "r2": r2, "n": len(xs), "hr_min": min(xs), "hr_max": max(xs)}


def slope_from(fit):
    if fit and 0.010 <= fit["b"] <= 0.040:
        return fit["b"]
    return DEFAULT_SLOPE


def aei(m, slope, ref_hr=150):
    """Aerobic index: speed normalized to ref_hr using a fixed HR-speed slope. Returns m/s."""
    bins = m.get("bins") or []
    if len(bins) < 5:
        return None
    return mean([s + slope * (ref_hr - h) for h, s in bins])


# ---------------------------------------------------------------- predictions

def vdot(dist_m, sec):
    t = sec / 60
    v = dist_m / t
    vo2 = -4.60 + 0.182258 * v + 0.000104 * v * v
    pct = 0.8 + 0.1894393 * math.exp(-0.012778 * t) + 0.2989558 * math.exp(-0.1932605 * t)
    return vo2 / pct


def time_for_vdot(vd, dist_m):
    lo, hi = 60.0, 60 * 60 * 8.0
    for _ in range(60):
        midt = (lo + hi) / 2
        if vdot(dist_m, midt) > vd:
            lo = midt
        else:
            hi = midt
    return (lo + hi) / 2


def riegel(sec, d1, d2, k=1.06):
    return sec * (d2 / d1) ** k


def tanda(weekly_km, mean_pace_s):
    """Tanda 2011: marathon pace (s/km) from 8-week mean weekly km and mean training pace."""
    pm = 17.1 + 140.0 * math.exp(-0.0053 * weekly_km) + 0.55 * mean_pace_s
    return pm * 42.195
