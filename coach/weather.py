"""Weather for heat correction, averaged over each run (no keys needed).

- Open-Meteo hourly model values for every run, cached per location; requests are retried and
  fall back to Open-Meteo's historical-forecast server.
- JMA AMeDAS 10-min observations (`[location] amedas`) for runs near home in the last
  AMEDAS_DAYS days: measured temperature/humidity take precedence over the model values.
"""
import datetime as dt
import json
import math
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import DATA, atomic_replace
from .util import mean, parse_date, today

D_WEATHER = DATA / "weather"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FORECAST = "https://api.open-meteo.com/v1/forecast"
HIST_FORECAST = "https://historical-forecast-api.open-meteo.com/v1/forecast"  # fallback server
AMEDAS = "https://www.jma.go.jp/bosai/amedas/data/point/{code}/{block}.json"
AMEDAS_DAYS = 9          # JMA keeps about 10 days of point data online
RETRY_WAITS = (0, 3, 8)  # seconds before each attempt
TIMEOUT = 20
JST = dt.timezone(dt.timedelta(hours=9))
FIELDS = ["temperature_2m", "relative_humidity_2m", "dew_point_2m", "apparent_temperature",
          "wind_speed_10m", "shortwave_radiation"]
KEYS = ["temp", "rh", "dew", "feels", "wind", "rad"]
FINAL_LAG_DAYS = 7  # archive (ERA5) values older than this are treated as final
AWAY_KM = 30

# Hadley temperature + dew point rule (°F sum -> % pace slowdown)
HADLEY = [(100, 0.0), (110, 0.25), (120, 0.75), (130, 1.5), (140, 2.5), (150, 3.75),
          (160, 5.25), (170, 7.0), (180, 9.0)]


class WeatherError(Exception):
    pass


class _NotFound(WeatherError):
    pass


def heat_adj(temp_c, dew_c, scale=1.0):
    """Fractional speed slowdown caused by heat/humidity (0.03 = 3%)."""
    if temp_c is None or dew_c is None:
        return 0.0
    s = temp_c * 9 / 5 + 32 + dew_c * 9 / 5 + 32
    if s <= HADLEY[0][0]:
        return 0.0
    for (x0, y0), (x1, y1) in zip(HADLEY, HADLEY[1:]):
        if s <= x1:
            return scale * (y0 + (y1 - y0) * (s - x0) / (x1 - x0)) / 100
    return scale * min(12.0, HADLEY[-1][1] + 0.2 * (s - HADLEY[-1][0])) / 100


def _km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def location_for(detail, cfg):
    """(lat, lon, source). GPS start point only when clearly away from home."""
    loc = cfg["location"]
    home = (loc["lat"], loc["lon"])
    start = (detail or {}).get("start_latlng")
    if start and _km(home, start) > AWAY_KM:
        return round(start[0], 2), round(start[1], 2), "GPS起点"
    return home[0], home[1], loc.get("name", "默认位置")


def amedas_station(cfg, source):
    """(code, label) of the configured AMeDAS station when the run is near home, else (None, None)."""
    loc = cfg.get("location") or {}
    code = str(loc.get("amedas") or "").strip()
    if not code or source == "GPS起点":
        return None, None
    return code, f"{loc.get('amedas_name') or code}（气象厅实测）"


def _path(lat, lon):
    return D_WEATHER / f"{lat:.3f}_{lon:.3f}.json"


def load(lat, lon):
    try:
        return json.loads(_path(lat, lon).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"hours": {}, "final_until": None}


def _save(lat, lon, obj):
    p = _path(lat, lon)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8", newline="\n")
    atomic_replace(tmp, p)


def _get(url, params=None, name="Open-Meteo", waits=RETRY_WAITS):
    """GET JSON; transient failures (5xx, 429, timeouts, TLS/connection errors) are retried."""
    full = url + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(full, headers={"User-Agent": "tokyo-marathon-coach/1.0"})
    err = None
    for k, wait in enumerate(waits):
        if wait:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise _NotFound(f"{name} HTTP 404") from None
            err = f"{name} HTTP {e.code}"
            if e.code < 500 and e.code != 429:
                break
        except urllib.error.URLError as e:
            if isinstance(e.reason, socket.gaierror):
                raise WeatherError(f"{name} DNS 解析失败：sandbox 网络受限，请以 full_network 权限重试") from None
            err = f"{name} 网络错误：{e.reason}"
        except (TimeoutError, socket.timeout):
            err = f"{name} 超时"
        except OSError as e:
            err = f"{name} 连接错误：{e}"
        except ValueError:
            err = f"{name} 返回内容无法解析"
    raise WeatherError(f"{err}（共尝试 {k + 1} 次）")


def _merge(cache, payload):
    h = payload.get("hourly") or {}
    times = h.get("time") or []
    n = 0
    for i, t in enumerate(times):
        row = [(h.get(f) or [None] * len(times))[i] for f in FIELDS]
        if row[0] is None:
            continue
        cache["hours"][t] = row
        n += 1
    return n


def ensure(lat, lon, dates):
    """Make sure hourly weather exists for all dates (YYYY-MM-DD). Returns number of hours fetched."""
    cache = load(lat, lon)
    t = today()
    final_until = parse_date(cache["final_until"]) if cache.get("final_until") else None
    have = {k[:10] for k in cache["hours"]}
    want = sorted({str(d)[:10] for d in dates})
    recent_cut = t - dt.timedelta(days=FINAL_LAG_DAYS)
    old = [d for d in want if parse_date(d) <= recent_cut and (d not in have or not final_until or parse_date(d) > final_until)]
    recent = [d for d in want if parse_date(d) > recent_cut]
    base = {"latitude": lat, "longitude": lon, "hourly": ",".join(FIELDS), "timezone": "auto"}
    n, errs = 0, []
    if old:
        try:
            n += _merge(cache, _get(ARCHIVE, {**base, "start_date": old[0], "end_date": old[-1]}))
            cache["final_until"] = str(max(parse_date(old[-1]), final_until or parse_date(old[-1])))
        except WeatherError as e:  # fallback values are not marked final -> archive is tried again next sync
            n += _fallback(cache, base, old[0], old[-1], e, errs)
    if recent:
        try:
            past = (t - parse_date(recent[0])).days + 1
            n += _merge(cache, _get(FORECAST, {**base, "past_days": min(92, past), "forecast_days": 1}))
        except WeatherError as e:
            n += _fallback(cache, base, recent[0], str(t), e, errs)
    if n:
        _save(lat, lon, cache)
    if errs:
        raise errs[0]
    return n


def _fallback(cache, base, start, end, first_err, errs):
    try:
        return _merge(cache, _get(HIST_FORECAST, {**base, "start_date": start, "end_date": end},
                                  name="Open-Meteo 备用服务器"))
    except WeatherError as e:
        errs.append(WeatherError(f"{first_err}；{e}"))
        return 0


# ---------------------------------------------------------------- JMA AMeDAS observations

def _amedas_path(code):
    return D_WEATHER / f"amedas_{code}.json"


def load_amedas(code):
    try:
        return json.loads(_amedas_path(code).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"obs": {}, "blocks": []}


def _save_amedas(code, obj):
    p = _amedas_path(code)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8", newline="\n")
    atomic_replace(tmp, p)


def _blocks(t0, t1):
    """JMA point files hold 3 h of 10-min data, named YYYYMMDD_HH with HH = 00, 03, ..., 21 (JST)."""
    h = t0.replace(minute=0, second=0, microsecond=0)
    h = h.replace(hour=h.hour - h.hour % 3)
    out = []
    while h <= t1:
        out.append(h)
        h += dt.timedelta(hours=3)
    return out


def _qv(x):
    """JMA value [v, quality]; only quality 0 (normal) is used."""
    return x[0] if isinstance(x, list) and len(x) >= 2 and x[0] is not None and x[1] == 0 else None


def run_window(act):
    start = act.get("start_date_local")
    if not start:
        return None
    t0 = dt.datetime.fromisoformat(start[:19])
    return t0, t0 + dt.timedelta(seconds=act.get("elapsed_time") or act.get("moving_time") or 0)


def ensure_amedas(code, windows, now=None):
    """Fetch AMeDAS 10-min observations covering run windows (local JST) of the last AMEDAS_DAYS days."""
    now = now or dt.datetime.now(JST).replace(tzinfo=None)
    cache = load_amedas(code)
    done = set(cache["blocks"])
    oldest = now - dt.timedelta(days=AMEDAS_DAYS)
    need = sorted({b for t0, t1 in windows if t1 >= oldest for b in _blocks(t0, t1)})
    n = 0
    for b in need:
        key = b.strftime("%Y%m%d_%H")
        if key in done or b < oldest - dt.timedelta(hours=3) or b > now:
            continue
        try:
            data = _get(AMEDAS.format(code=code, block=key), name="气象厅 AMeDAS")
        except _NotFound:
            continue
        for k, v in data.items():
            temp, rh = _qv(v.get("temp")), _qv(v.get("humidity"))
            if temp is not None and rh is not None:
                cache["obs"][f"{k[0:4]}-{k[4:6]}-{k[6:8]}T{k[8:10]}:{k[10:12]}"] = [temp, rh, _qv(v.get("wind"))]
                n += 1
        if now >= b + dt.timedelta(hours=3, minutes=20):  # block complete: never fetch again
            cache["blocks"].append(key)
    if n:
        _save_amedas(code, cache)
    return n


def dew_point(t, rh):
    """Magnus formula (°C)."""
    if t is None or not rh:
        return None
    g = math.log(rh / 100) + 17.62 * t / (243.12 + t)
    return 243.12 * g / (17.62 - g)


def _amedas_conditions(act, obs):
    w = run_window(act)
    if not w:
        return None
    t0, t1 = w
    h = t0.replace(minute=t0.minute - t0.minute % 10, second=0, microsecond=0)
    rows, slots = [], 0
    while h <= t1 + dt.timedelta(minutes=9):
        slots += 1
        r = obs.get(h.strftime("%Y-%m-%dT%H:%M"))
        if r:
            rows.append(r)
        h += dt.timedelta(minutes=10)
    if not rows or len(rows) < 0.7 * slots:
        return None
    winds = [r[2] for r in rows if r[2] is not None]
    return {"temp": mean([r[0] for r in rows]), "rh": mean([r[1] for r in rows]),
            "dew": mean([dew_point(r[0], r[1]) for r in rows]),
            "wind": mean(winds) * 3.6 if winds else None}


def conditions(act, lat, lon, source, cache=None, obs=None, obs_name=None):
    """Mean weather over the run window; None if not cached.
    `obs` = AMeDAS observations (pass only for runs near home): measured temp/humidity/dew/wind
    replace the model values when they cover >= 70% of the window; feels/radiation stay model values."""
    w = run_window(act)
    if not w:
        return None
    t0, t1 = w
    start = act["start_date_local"]
    cache = cache or load(lat, lon)
    rows = []
    h = t0.replace(minute=0, second=0)
    while h <= t1:
        r = cache["hours"].get(h.strftime("%Y-%m-%dT%H:00"))
        if r:
            rows.append(r)
        h += dt.timedelta(hours=1)
    out = None
    if rows:
        out = {k: mean([r[i] for r in rows]) for i, k in enumerate(KEYS)}
        out["loc"] = source
        out["src"] = "open-meteo"
        out["lat"], out["lon"] = lat, lon
        out["final"] = bool(cache.get("final_until")) and start[:10] <= cache["final_until"]
    ob = _amedas_conditions(act, obs) if obs else None
    if ob:
        model = out or {}
        out = {**{k: model.get(k) for k in KEYS}, **{k: v for k, v in ob.items() if v is not None}}
        out.update(loc=obs_name or "AMeDAS", src="amedas", lat=lat, lon=lon, final=True)
    return out
