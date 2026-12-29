"""Distance check on known-length loops.

Complete laps of the athlete's fixed loops (athlete.toml [[loops]]) are found in the GPS track by
self-revisit: the track comes back to the same point after a path about one loop long, and the lap
encloses an area (an out-and-back does not). No coordinates are stored or configured — the repo is
public — so the same check works on any loop of a known length. The watch's distance over each lap
is then compared with the nominal length.
"""
import math

from .util import mean, median, stdev

REVISIT_M = 8.0     # the lap's end point must come back within this distance of its start
KEEP_STEP_M = 5.0   # path length is measured between points ≥5 m apart: standing GPS jitter adds nothing
TOL = 0.04          # GPS path length within ±4% of a nominal length: real laps sit at −3…+1%, other loops nearby at ±5–9%
MIN_COMPACT = 0.2   # 4πA/P²: an oval track ≈0.6–0.8, an out-and-back ≈0
CLUSTER_M = 200     # laps of one loop must lie in the same place
ANCHOR_STEP = 5     # samples to move on when no lap starts at a point
CORR_MIN_ERR = 0.01    # watch error up to 1 % counts as accurate: left alone (runner's line and GPS noise are that large)
CORR_GPS_TOL = 0.025   # GPS path further than this from the nominal length: another loop of a similar length
CORR_MIN_LAPS = 3      # laps of one loop needed before the error is trusted enough to correct a run
CORR_MIN_SHARE = 0.2   # and they must cover at least this share of the run


def loops_config(cfg):
    """[(name, length_m)] from athlete.toml [[loops]]."""
    return [(x.get("name") or f"{x['length_m']} m", float(x["length_m"]))
            for x in (cfg.get("loops") or []) if x.get("length_m")]


def config_key(cfg):
    return ",".join(f"{L:g}" for _, L in loops_config(cfg))


def _points(lat, lng):
    pts = [(i, a, b) for i, (a, b) in enumerate(zip(lat or [], lng or []))
           if a is not None and b is not None and (a, b) != (0, 0)]
    if not pts:
        return []
    lat0, lon0 = pts[0][1], pts[0][2]
    k = math.cos(math.radians(lat0))
    return [(i, (b - lon0) * 111320 * k, (a - lat0) * 110540) for i, a, b in pts]


def _path(P):
    """Cumulative path length over points ≥ KEEP_STEP_M apart."""
    g, tot, kx, ky = [], 0.0, P[0][1], P[0][2]
    for _, x, y in P:
        d = math.hypot(x - kx, y - ky)
        if d >= KEEP_STEP_M:
            tot += d
            kx, ky = x, y
        g.append(tot)
    return g


def _revisit(P, g, a, lo, hi):
    """First index b where the track returns within REVISIT_M of P[a] after a path in [lo, hi]."""
    ax, ay = P[a][1], P[a][2]
    best, bd = None, REVISIT_M
    for b in range(a + 1, len(P)):
        s = g[b] - g[a]
        if s > hi:
            break
        if s < lo:
            continue
        d = math.hypot(P[b][1] - ax, P[b][2] - ay)
        if d < bd:
            best, bd = b, d
        elif best is not None and d > REVISIT_M:
            break  # left the end point's neighbourhood: keep its closest sample
    return best


def _compact(P, a, b, length):
    area = 0.0
    for k in range(a, b):
        area += P[k][1] * P[k + 1][2] - P[k + 1][1] * P[k][2]
    area += P[b][1] * P[a][2] - P[a][1] * P[b][2]
    return 4 * math.pi * abs(area) / 2 / length ** 2


def find_laps(time, dist, lat, lng, lengths):
    """Complete laps of loops with the given nominal lengths, consecutive where possible."""
    P = _points(lat, lng)
    if len(P) < 60 or not lengths or not dist:
        return []
    g = _path(P)
    laps, a = [], 0
    while a < len(P) - 1:
        lap = b = None
        for nom in sorted(lengths):  # one search window per loop: a loop of another length must not mask this one
            b = _revisit(P, g, a, nom * (1 - TOL), nom * (1 + TOL))
            if b is None:
                continue
            gl = g[b] - g[a]
            i, j = P[a][0], P[b][0]
            if _compact(P, a, b, gl) >= MIN_COMPACT and dist[i] is not None and dist[j] is not None:
                seg = P[a:b + 1]
                lap = {"nominal": nom, "watch": dist[j] - dist[i], "gps": gl,
                       "secs": (time[j] - time[i]) if time else None,
                       "cx": mean([p[1] for p in seg]), "cy": mean([p[2] for p in seg])}
                break
        if lap:
            laps.append(lap)
            a = b
        else:
            a += ANCHOR_STEP
    return laps


def summarize(laps, cfg_loops):
    """Per loop: the largest group of laps in one place, kept when it has ≥2 laps. No coordinates."""
    names = {L: n for n, L in cfg_loops}
    out = []
    for nom in sorted({l["nominal"] for l in laps}, reverse=True):
        L = [l for l in laps if l["nominal"] == nom]
        grp = max(([q for q in L if math.hypot(q["cx"] - p["cx"], q["cy"] - p["cy"]) < CLUSTER_M] for p in L), key=len)
        if len(grp) < 2:
            continue
        w = [l["watch"] for l in grp]
        out.append({"name": names.get(nom, f"{nom:g} m"), "nominal": nom, "n": len(grp),
                    "watch": mean(w), "med": median(w), "sd": stdev(w), "min": min(w), "max": max(w),
                    "err_pct": (mean(w) / nom - 1) * 100, "gps": mean([l["gps"] for l in grp]),
                    "secs": sum(l["secs"] for l in grp) if all(l["secs"] for l in grp) else None})
    return out


def suspect(x):
    """GPS path itself far from the nominal length while the watch agrees with it: probably another route."""
    return abs(x["gps"] / x["nominal"] - 1) > 0.025 and abs(x["watch"] / x["gps"] - 1) < 0.01


def correction(summary, run_dist):
    """What this run's own laps say about the watch: {"f", "n", "err_pct", "why"}, or None without usable laps.

    f multiplies the watch's distance and speed; it is 1.0 when no correction applies and `why` says so
    ("ok" = accurate, "few" = too few laps or too small a share of the run). Never uses other runs: the
    same watch was off by −0.8 % one day and −2.9 % the day before. Median laps, so that one lap cut or
    matched wrongly (2026-11-26: 510 and 512 m among eleven of 490) does not decide.
    """
    L = [x for x in summary or [] if abs(x["gps"] / x["nominal"] - 1) <= CORR_GPS_TOL]
    L = [x for x in L if x["n"] >= CORR_MIN_LAPS] or L
    if not L:
        return None
    n = sum(x["n"] for x in L)
    watch = sum(x["n"] * x.get("med", x["watch"]) for x in L)
    nominal = sum(x["n"] * x["nominal"] for x in L)
    out = {"f": 1.0, "n": n, "err_pct": (watch / nominal - 1) * 100}
    if n < CORR_MIN_LAPS or watch < CORR_MIN_SHARE * (run_dist or 0):
        out["why"] = "few"
    elif abs(watch / nominal - 1) <= CORR_MIN_ERR:
        out["why"] = "ok"
    else:
        out.update(f=nominal / watch, why="corrected")
    return out


def scaled(streams, f):
    """The streams with distance and speed multiplied by f."""
    return {**streams, **{k: [None if v is None else v * f for v in streams[k]]
                          for k in ("distance", "velocity_smooth") if streams.get(k)}}


def check(streams, latlng, cfg):
    """Loop distance check for one run, or None when there is nothing to check."""
    cl = loops_config(cfg)
    if not cl or not latlng or not streams:
        return None
    laps = find_laps(streams.get("time"), streams.get("distance"), latlng.get("lat"), latlng.get("lng"),
                     [L for _, L in cl])
    return summarize(laps, cl)
