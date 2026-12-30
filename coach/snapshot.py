"""Static HTML tables of the dashboard data, for readers that do not run JavaScript (AI page fetchers, crawlers).

The dashboard draws everything from a JS variable, so without JS the page has titles but no numbers. Here the same
numbers are rendered as plain tables into <body>; the page's own script removes / replaces them on load, so nothing
changes in a browser. Never hide this markup with CSS or <noscript>: fetchers skip hidden content.
"""
import datetime as dt
from html import escape

from .config import PLAN, read_toml
from .metrics import QUALITY_TYPES, TYPE_GROUP
from .reports import WD, fb_line, label_type
from .scoring import DIM_LABEL
from .util import fmt_dur, fmt_pace, fmt_speed_pace, fnum, iso_week_label, parse_date, signed, week_start

RUNS_N = 30          # recent runs in the per-run table
MIN_KM = 3           # same cut as the JS table
WEEKS_MIN = 12
KEY_DAYS = 28
WELL_DAYS = 21
PLAN_WEEKS = 6       # weeks after the current one
DIM_KEYS = ("composite", "aerobic", "threshold", "speed", "endurance")


def _c(v):
    return "-" if v is None or v == "" else escape(str(v))


def table(headers, rows, attrs=""):
    head = "".join(f"<th>{_c(h)}</th>" for h in headers)
    body = "\n".join("<tr>" + "".join(f"<td>{_c(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table{attrs}>\n<thead><tr>{head}</tr></thead>\n<tbody>\n{body}\n</tbody>\n</table>"


def _section(title, *parts):
    return "\n".join([f"<h2>{_c(title)}</h2>", *parts])


def _p(text):
    return f"<p>{_c(text)}</p>"


def _plain(md):
    return (md or "").replace("**", "").strip()


# ---------------------------------------------------------------- status

def status_line(data):
    """One sentence with the headline numbers (also pre-rendered under the page title)."""
    dims = data["now"]["dims"]
    last = data["runs"][-1]["d"] if data["runs"] else "-"
    state = "，".join(f"{DIM_LABEL[k]} {fnum(dims[k]['v'])}" for k in DIM_KEYS if k in dims)
    return (f"数据截止 {data['generated'][:10]}（最近一次跑步 {last}，同步于 {data.get('synced') or '-'}，页面生成 {data['generated']}）"
            f"｜状态跑力：{state or '-'}")


def _status(ctx, data):
    cfg, now, race, gl = ctx.cfg, data["now"], data["race"], data["labels"]["goal"]
    dims, need, ref = now["dims"], data["need"], data.get("ref")
    weights = cfg["score"].get("weights", {})
    rows = []
    for k in DIM_KEYS:
        x = dims.get(k)
        w = f"{weights[k] * 100:.0f}%" if k in weights else None
        if not x:
            rows.append([DIM_LABEL[k], None, None, *([None] if ref else []), None, w, "近 90 天无证据"])
            continue
        ev = None if x.get("age") is None else f"{x['last']}（{x['age']} 天前{'，已过期' if x.get('stale') else ''}）"
        rows.append([DIM_LABEL[k], fnum(x["v"]), signed(x["v"] - need), *([signed(x["v"] - ref)] if ref else []),
                     signed(x.get("delta")), w, ev])
    heads = ["维度", "状态跑力", f"距{gl}（{need}）", *([f"距准备线（{ref:g}）"] if ref else []), "较4周前", "综合权重", "最近证据"]
    hr, sc = cfg["hr"], cfg["score"]
    names, tops = hr.get("zone_names") or [], hr["zones"]
    zones, lo = [], None
    for i, top in enumerate(tops):
        zones.append(f"{names[i] if i < len(names) else f'Z{i + 1}'} " + (f"≤{top}" if lo is None else f"{lo}–{top}"))
        lo = top + 1
    mp = hr.get("marathon_hr")
    progress = (data.get("readiness") or {}).get("progress")
    out = [
        _p(status_line(data)),
        _p(f"{race['name']} {race['date']}，距比赛 {race['days']} 天；{gl}目标 {fmt_dur(race['goal_s'])}（{fmt_pace(race['goal_s'] / 42.195)}/km）"
           + (f"；{gl}进度 {progress:.0f}%（难度加权）" if progress is not None else "")
           + f"；全马预测 Daniels {fmt_dur(now.get('marathon_daniels'))}（乐观上限）、Tanda {fmt_dur(now.get('marathon_tanda'))}"
           + f"；近 8 周周均 {fnum(now.get('k8'))} km"),
        table(heads, rows),
        _p(f"心率口径：LTHR {hr['lthr']}，HRmax {hr['max']}，评分用静息心率 {sc.get('rest_hr', '按日取值')}"
           + (f"，目标马配心率 {mp[0]}–{mp[1]}" if mp else "") + f"，AeI 标准化心率 {ctx.ref_hr}。区间（bpm）：" + "，".join(zones)),
        _p(f"跑力为 VDOT 刻度；状态跑力 = {sc.get('window_days', 42)} 天加权、半衰期 {sc.get('half_life_days', 14)} 天；"
           "单次跑力波动 ±1.5 分内属正常，看趋势不看单次。"),
    ]
    if data.get("weather_error"):
        out.append(_p(f"天气获取失败，受影响的跑步未做热修正：{data['weather_error']}"))
    return _section("当前状态摘要", *out)


# ---------------------------------------------------------------- weeks

def _weeks(ctx, data):
    ws = data["weeks"]
    season = [w for w in ws if w["ws"] >= str(week_start(data["season_start"]))]
    ws = season if len(season) >= WEEKS_MIN else ws[-WEEKS_MIN:]
    t = data["generated"][:10]
    rows = []
    for w in reversed(ws):
        mon = parse_date(w["ws"])
        sun = mon + dt.timedelta(days=6)
        z = [w["low"] or 0, w["mid"] or 0, w["high"] or 0]
        tot = sum(z)
        run_load = sum(m.get("load") or 0 for m in ctx.runs(mon, sun))
        all_load = sum(ctx.load_on(mon + dt.timedelta(days=k)) for k in range(7))
        st = w.get("state") or {}
        rows.append([w["w"] + ("（进行中）" if str(sun) >= t else ""), f"{mon:%m-%d}~{sun:%m-%d}", fnum(w["km"]), fnum(w["long"]), w["n"],
                     fnum(run_load, 0), fnum(all_load, 0),
                     *[f"{v:.0f}（{v / tot * 100:.0f}%）" if tot else None for v in z],
                     fmt_pace(w["aei"]), fnum(w["gct"], 0), fnum(w["cad"], 0), *[fnum(st.get(k)) for k in DIM_KEYS],
                     fnum(w["hrv"], 0), fnum(w["rhr"], 0), fnum(w["sleep"]), fnum(w["pain"], 0)])
    return _section(
        f"周汇总（{len(rows)} 周，新→旧）",
        table(["周次", "日期", "周跑量km", "最长km", "次数", "跑步负荷", "全运动负荷", "Z1–2 分钟", "Z3 分钟", "Z4+ 分钟", "AeI中位/km",
               "触地ms", "步频spm", *[f"周末状态·{DIM_LABEL[k]}" for k in DIM_KEYS], "HRV均", "静息HR均", "睡眠h均", "最高疼痛"], rows),
        _p(f"AeI = 心率 {ctx.ref_hr} 等效配速（越低越快，未做天气修正）；触地时间与步频为轻松跑/长距离周中位；疼痛 0–10，“-”为没有记录，不等于无痛。"))


# ---------------------------------------------------------------- runs

def _rpe(ctx, m):
    if m.get("rpe") is not None:
        return m["rpe"]
    return next((f["rpe"] for f in reversed(ctx.feedback_for(m["id"])) if f.get("rpe") is not None), None)


def runs_table(ctx, data, attrs=""):
    """Per-run table; rendered inside the page's own #runs element, which the script re-renders on load."""
    rows = []
    for r in [r for r in data["runs"] if r["km"] >= MIN_KM][-RUNS_N:][::-1]:
        m = ctx.rm[r["id"]]
        rows.append([r["d"], m.get("name"), r["label"], r["km"], fmt_dur(r["mt"]), fmt_pace(r["pace"]), fmt_speed_pace(m.get("gap_speed")),
                     fnum(r["hr"], 0), fnum(m.get("hr_max"), 0), fnum(m.get("ef"), 2), signed(r["dec"], 1), fmt_pace(r["aei"]),
                     fnum(_rpe(ctx, m), 0), fnum(r["pain"], 0), *[fnum(r[k]) for k in ("comp", "A", "T", "S", "E")], r["conf"],
                     fnum(r["temp"]), fnum(r["dew"]), fnum(r["heat"]) if r["temp"] is not None else None])
    return table(["日期", "名称", "类型", "km", "用时", "配速", "GAP", "均HR", "最大HR", "EF", "脱钩%", "AeI", "RPE", "疼痛",
                  "综合", "有氧", "阈值", "速度", "耐力", "置信度", "气温°C", "露点°C", "热修正%"], rows, attrs)


def _segments(m):
    """(label, segment) pairs: quality reps, or thirds for a long run without any."""
    reps = m.get("reps") or []
    if reps:
        return [(f"快段 {i}", s) for i, s in enumerate(reps, 1)]
    return [(f"第 {i}/3 段", s) for i, s in enumerate(m.get("thirds") or [], 1)]


def _key_sessions(ctx, data):
    t = parse_date(data["generated"])
    ms = [m for m in ctx.runs(t - dt.timedelta(days=KEY_DAYS - 1), t)
          if m["type"] in QUALITY_TYPES or TYPE_GROUP.get(m["type"]) == "long"][::-1]
    if not ms:
        return _section("近 4 周关键课与长距离", _p("近 4 周没有关键课或长距离。"))
    info, segs = [], []
    for m in ms:
        corr = m.get("dist_corr") or {}
        fb = " / ".join(fb_line(f) for f in ctx.feedback_for(m["id"]))
        info.append([m["date"], m.get("name"), label_type(m), fnum(m["dist"] / 1000), fmt_speed_pace(m["speed"]), fnum(_rpe(ctx, m), 0),
                     f"×{corr['f']:.3f}" if corr.get("why") == "corrected" else None, fb or "无记录"])
        segs += [[m["date"], label_type(m), name, fnum((s["dist"] or 0) / 1000, 2), fmt_dur(s["mt"]), fmt_speed_pace(s["speed"]),
                  fnum(s.get("hr"), 0), fnum(s.get("hr_max"), 0)] for name, s in _segments(m)]
    return _section(
        "近 4 周关键课与长距离",
        table(["日期", "名称", "类型", "km", "全程配速", "RPE", "环线测距修正", "主观反馈"], info),
        "<h3>质量段拆分</h3>",
        table(["日期", "类型", "段", "km", "用时", "配速", "均HR", "最大HR"], segs),
        _p("段的距离和配速是手表原始值；“环线测距修正”是按已知环线圈长得到的速度系数，只用于跑力和 AeI。没有质量段的长距离按移动时间三等分。"))


# ---------------------------------------------------------------- wellness / plan

def _wellness(ctx, data):
    t = parse_date(data["generated"])
    pain = {}
    for f in ctx.fb:
        if f.get("pain") is not None and f.get("date"):
            pain.setdefault(f["date"], []).append(f"{f['pain']:g}/10" + (f"（{f['pain_loc']}）" if f.get("pain_loc") else ""))
    rows = []
    for k in range(WELL_DAYS):
        d = t - dt.timedelta(days=k)
        sleep = ctx.w(d, "sleepSecs")
        rows.append([f"{d} 周{WD[d.weekday()]}", fnum(ctx.w(d, "ctl")), fnum(ctx.w(d, "atl")), fnum(ctx.w(d, "restingHR"), 0),
                     fnum(ctx.w(d, "hrv"), 0), fnum(sleep / 3600) if sleep else None, fnum(ctx.w(d, "sleepScore"), 0),
                     "；".join(dict.fromkeys(pain.get(str(d), [])))])
    return _section(f"近 {WELL_DAYS} 天每日 Wellness（新→旧）",
                    table(["日期", "CTL", "ATL", "静息HR", "HRV", "睡眠h", "睡眠评分", "主观疼痛"], rows),
                    _p("“-”为没有记录（当天数据可能尚未完结）。"))


def _plan(ctx, data):
    t = parse_date(data["generated"])
    ws, rows, days = week_start(t), [], []
    for k in range(PLAN_WEEKS + 1):
        mon = ws + dt.timedelta(days=7 * k)
        if mon > ctx.race:
            break
        lbl = iso_week_label(mon)
        row = ctx.plan_row(lbl)
        if row:
            rows.append([lbl + ("（本周）" if k == 0 else "")] + [_plain(row.get(c)) for c in ("日期", "阶段", "目标跑量km", "长距离", "关键课", "备注")])
        path = PLAN / "weeks" / f"{lbl}.workouts.toml"
        for w in sorted(read_toml(path).get("workout", []), key=lambda w: str(w["date"])) if path.exists() else []:
            d = parse_date(w["date"])
            days.append([f"{d} 周{WD[d.weekday()]}", w["name"], "力量" if w.get("type", "Run") != "Run" else "跑步",
                         "选做" if w.get("optional") else None])
    parts = [table(["周次", "日期", "阶段", "目标跑量km", "长距离", "关键课/测试", "备注"], rows) if rows else _p("赛季计划里没有未来几周的条目。")]
    if days:
        parts += ["<h3>已排好的逐日课表</h3>", table(["日期", "课程", "类别", "说明"], days)]
    return _section(f"本周与未来 {PLAN_WEEKS} 周计划", *parts)


# ---------------------------------------------------------------- assembled

def sections(ctx, data):
    """Everything except the per-run table (that one lives in the page's #runs element)."""
    return "\n".join([_status(ctx, data), _weeks(ctx, data), _key_sessions(ctx, data), _wellness(ctx, data), _plan(ctx, data)])


def latest_page(ctx, data):
    """latest.html: the same data as one small page without scripts or styles."""
    title = f"{data['race']['name']} 训练数据快照"
    runs = _section(f"近期跑步评分与明细（最近 {RUNS_N} 次 ≥{MIN_KM} km，新→旧）", runs_table(ctx, data))
    return f"""<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_c(title)}</title>
</head>
<body>
<h1>{_c(title)}</h1>
<p>纯静态数据，与看板同时生成。图表版：<a href="./">跑力与能力看板</a></p>
{_status(ctx, data)}
{runs}
{_weeks(ctx, data)}
{_key_sessions(ctx, data)}
{_wellness(ctx, data)}
{_plan(ctx, data)}
</body>
</html>
"""
