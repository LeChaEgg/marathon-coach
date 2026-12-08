"""力量训练跟踪：计划（plan/weeks/<周>.workouts.toml 里 type = "WeightTraining" 的条目）对照实际（Intervals.icu 活动）。

实际记录来源：Hevy 写入 Apple 健康 → 同步到 Intervals.icu，类型为 WeightTraining（手表上直接开“力量训练”也一样）。
Apple 健康不带 Hevy 的模版名，所以每次力量课属于哪个模版按以下顺序判断：
  1. journal 里当天的 `strength` 反馈（`coach log --strength A`，或训练中心「力量」页的表单）
  2. 活动名里的模版关键词（Legs Heavy / Legs Light / Calf / Core，或“模版A”之类）
  3. 当天计划的模版
  4. 都没有 → 未标注；周统计时按日期就近补给本周还没完成的计划
动作、组数、负重只在 Hevy 里；这里只跟踪次数、时长、按计划完成情况和练后酸痛（`--soreness`）。
"""
import datetime as dt
import re

from .config import PLAN, read_toml
from .util import iso_week_label, parse_date, week_start

STRENGTH_TYPES = {"WeightTraining", "Workout"}
TEMPLATES = {
    "A": {"name": "下肢主力量", "hevy": "Marathon - Legs Heavy"},
    "B": {"name": "小腿肌腱 + 后链激活", "hevy": "Marathon - Calf & Activation"},
    "C": {"name": "跑者核心", "hevy": "Marathon - Runner Core"},
    "D": {"name": "下肢轻量", "hevy": "Marathon - Legs Light"},
}
# D 必须排在 A 前面：“下肢轻量”也含“下肢”
NAME_HINTS = (("D", ("legs light", "下肢轻量", "模版d", "模板d")), ("A", ("legs heavy", "下肢", "模版a", "模板a")), ("B", ("calf", "activation", "小腿", "模版b", "模板b")),
              ("C", ("core", "核心", "模版c", "模板c")))
MIN_SECS = 300  # 少于 5 分钟的力量记录视为误触


def tpl_label(t):
    return f"{t} {TEMPLATES[t]['name']}" if t in TEMPLATES else "未标注"


def is_strength(a):
    return a.get("type") in STRENGTH_TYPES and (a.get("moving_time") or a.get("elapsed_time") or 0) >= MIN_SECS


# ---------------------------------------------------------------- plan

def planned_week(label):
    """该周 workouts.toml 里的力量条目：[{date, template, name, desc, minutes, optional}]。"""
    path = PLAN / "weeks" / f"{label}.workouts.toml"
    if not path.exists():
        return []
    out = []
    for w in read_toml(path).get("workout", []):
        if w.get("type") not in STRENGTH_TYPES:
            continue
        out.append({"date": str(w["date"]), "template": str(w.get("template") or "").upper() or None,
                    "name": w.get("name", ""), "desc": (w.get("steps") or "").strip(),
                    "minutes": w.get("minutes"), "optional": bool(w.get("optional"))})
    return sorted(out, key=lambda x: x["date"])


def planned_range(start, end):
    out, ws = [], week_start(start)
    while ws <= end:
        out += [p for p in planned_week(iso_week_label(ws)) if str(start) <= p["date"] <= str(end)]
        ws += dt.timedelta(days=7)
    return out


# ---------------------------------------------------------------- actual

def _fb_index(fb):
    by_act, by_date = {}, {}
    for f in fb:
        if f.get("activity"):
            by_act.setdefault(f["activity"], []).append(f)
        if f.get("strength") or f.get("soreness") is not None:
            by_date.setdefault(f.get("date"), []).append(f)
    return by_act, by_date


def sessions(ctx, start, end):
    """[{id, date, minutes, load, hr, template, source, fb:[...]}]，按时间排序。"""
    plan = {}
    for p in planned_range(start, end):
        plan.setdefault(p["date"], []).append(p)
    by_act, by_date = _fb_index(ctx.fb)
    out = []
    acts = sorted((a for a in ctx.acts.values() if is_strength(a)
                   and str(start) <= (a.get("start_date_local") or "")[:10] <= str(end)),
                  key=lambda a: a.get("start_date_local") or "")
    for a in acts:
        d = a["start_date_local"][:10]
        fbs = by_act.get(a.get("id"), []) + [f for f in by_date.get(d, []) if not f.get("activity")]
        tpl, src = None, None
        named = [f["strength"].upper() for f in fbs if f.get("strength")]
        if named:
            tpl, src = named[-1], "反馈"
        if tpl is None:
            nm = (a.get("name") or "").lower().replace(" ", "")
            for t, keys in NAME_HINTS:
                if any(k.replace(" ", "") in nm for k in keys):
                    tpl, src = t, "活动名"
                    break
        if tpl is None and plan.get(d):
            used = {x["template"] for x in out if x["date"] == d}
            left = [p["template"] for p in plan[d] if p["template"] and p["template"] not in used]
            if left:
                tpl, src = left[0], "当天计划"
        out.append({"id": a.get("id"), "date": d, "start": a.get("start_date_local"), "minutes": round((a.get("moving_time") or a.get("elapsed_time") or 0) / 60),
                    "load": a.get("icu_training_load"), "hr": a.get("average_heartrate"), "template": tpl, "source": src,
                    "rpe": next((f["rpe"] for f in reversed(fbs) if f.get("rpe") is not None), None),
                    "soreness": next((f["soreness"] for f in reversed(fbs) if f.get("soreness") is not None), None),
                    "note": next((f["note"] for f in reversed(fbs) if f.get("note")), None)})
    return out


def soreness_reports(ctx, start, end):
    """不挂在某次力量课上的酸痛反馈（如次日晨起的 DOMS）。"""
    return [f for f in ctx.fb if f.get("soreness") is not None and str(start) <= (f.get("date") or "") <= str(end)]


# ---------------------------------------------------------------- week / season

def week(ctx, ws, t=None):
    """一周的计划 vs 实际。匹配：同模版同日 > 同模版本周 > 未标注的课按日期就近补给本周未完成的计划。"""
    ws = week_start(ws)
    we = ws + dt.timedelta(days=6)
    t = t or dt.date.today()
    label = iso_week_label(ws)
    plan = planned_week(label)
    done = sessions(ctx, ws, we)
    for p in plan:
        p["done"] = None
    used = set()

    def take(pred):
        for p in plan:
            if p["done"]:
                continue
            for k, s in enumerate(done):
                if k not in used and pred(p, s):
                    p["done"], used_k = s, k
                    used.add(used_k)
                    break

    take(lambda p, s: s["template"] and s["template"] == p["template"] and s["date"] == p["date"])
    take(lambda p, s: s["template"] and s["template"] == p["template"])
    # 未标注的课：全局按（必做优先、日期差、时长差）贪心配对
    pairs = sorted((p["optional"], abs((parse_date(s["date"]) - parse_date(p["date"])).days),
                    abs(s["minutes"] - (p.get("minutes") or s["minutes"])), i, k)
                   for i, p in enumerate(plan) if not p["done"]
                   for k, s in enumerate(done) if k not in used and not s["template"])
    for _, _, _, i, k in pairs:
        if plan[i]["done"] or k in used:
            continue
        plan[i]["done"] = done[k]
        used.add(k)
    for p in plan:
        d = parse_date(p["date"])
        p["status"] = "done" if p["done"] else ("skip" if p["optional"] and d < t else "missed" if d < t else "today" if d == t else "todo")
    extra = [s for k, s in enumerate(done) if k not in used]
    req = [p for p in plan if not p["optional"]]
    by_t = {}
    for k in TEMPLATES:
        by_t[k] = {"plan": sum(1 for p in req if p["template"] == k), "opt": sum(1 for p in plan if p["optional"] and p["template"] == k),
                   "done": sum(1 for s in done if (s["template"] or next((p["template"] for p in plan if p["done"] is s), None)) == k)}
    return {"label": label, "ws": str(ws), "we": str(we), "plan": plan, "sessions": done, "extra": extra,
            "req": len(req), "req_done": sum(1 for p in req if p["done"]), "due": sum(1 for p in req if parse_date(p["date"]) <= t),
            "n": len(done), "minutes": sum(s["minutes"] for s in done), "by_template": by_t,
            "soreness": soreness_reports(ctx, ws, we)}


def last_by_template(ctx, d, days=60):
    out = {}
    for s in sessions(ctx, d - dt.timedelta(days=days), d):
        if s["template"]:
            out[s["template"]] = s
    return out


def history(ctx, start, end):
    """每周一行：{w, ws, plan, done, A, B, C, minutes}；start 所在周 → end 所在周。"""
    out, ws = [], week_start(start)
    t = dt.date.today()
    while ws <= end:
        wk = week(ctx, ws, t)
        out.append({"w": wk["label"], "ws": wk["ws"], "plan": wk["req"], "done": wk["n"], "req_done": wk["req_done"],
                    "minutes": wk["minutes"], "future": ws > t, "current": ws == week_start(t),
                    **{k: v["done"] for k, v in wk["by_template"].items()},
                    "unlabeled": sum(1 for s in wk["sessions"] if not s["template"] and not any(p["done"] is s for p in wk["plan"]))})
        ws += dt.timedelta(days=7)
    return out


def streak(hist):
    """连续达标周数（已结束的周，完成必做课 ≥ 计划；没有计划的周不计入也不打断）。"""
    n = 0
    for h in reversed([h for h in hist if not h["future"] and not h["current"] and h["plan"]]):
        if h["req_done"] >= h["plan"]:
            n += 1
        else:
            break
    return n


def plan_doc():
    p = PLAN / "strength.md"
    return p.read_text(encoding="utf-8") if p.exists() else None


def rules_section():
    """strength.md 里「疼痛降级规则」一节的条目，晨报/页面直接引用。"""
    text = plan_doc() or ""
    m = re.search(r"## 疼痛降级规则[^\n]*\n(.*?)(?=\n## |\Z)", text, re.S)
    return [ln[2:].strip() for ln in (m.group(1).splitlines() if m else []) if ln.startswith("- ")]
