"""Static data tables: readable without JavaScript, not hidden, escaped, and removed by the page's own script."""
import datetime as dt
import unittest
from html.parser import HTMLParser
from unittest import mock

from coach import dashboard, snapshot
from coach.util import today, week_start

VOID = {"meta", "link", "br", "input", "img", "hr"}
T = today()
WS = week_start(T)
RUN = {"id": "i1", "date": str(T), "start": f"{T}T07:00:00", "name": "阈值 <b>2×5</b> & 测试", "type": "threshold", "dist": 12340.0,
       "mt": 3600, "speed": 3.4278, "gap_speed": 3.5, "hr": 161, "hr_max": 177, "ef": 1.31, "rpe": None, "load": 88, "treadmill": False,
       "reps": [{"dist": 5005.0, "mt": 1270, "speed": 3.941, "hr": 168.4, "hr_max": 176}]}
REC = {"id": "i1", "d": str(T), "t": "07:00", "label": "乳酸阈", "km": 12.34, "mt": 3600, "pace": 292, "hr": 161, "comp": 54.6, "conf": "高",
       "A": 54.1, "T": 55.2, "S": None, "E": None, "temp": 8.2, "dew": -5.1, "heat": 0.4, "aei": 286, "dec": 3.6, "pain": 1}
DATA = {
    "generated": f"{T}T21:00", "synced": f"{T}T20:59:00", "weather_error": None, "need": 53.6, "ref": 55.0, "pbs": [],
    "race": {"name": "测试马拉松", "date": str(T + dt.timedelta(days=60)), "goal_s": 10799, "days": 60},
    "labels": {"goal": "破3", "baseline": "B", "previous": "P", "injury": "胫骨"}, "season_start": str(WS), "location": "X",
    "now": {"dims": {"composite": {"v": 54.7, "delta": 1.4}, "threshold": {"v": 53.8, "age": 0, "stale": False, "last": str(T), "delta": 1.2}},
            "marathon_daniels": 10600, "marathon_tanda": 12000, "k8": 82.7},
    "readiness": {"progress": 80}, "runs": [REC], "daily": [], "wellness": [],
    "weeks": [{"w": "W", "ws": str(WS), "km": 77.7, "n": 5, "long": 27.1, "low": 300, "mid": 50, "high": 50, "hrv": 40, "rhr": 65,
               "sleep": 7.1, "aei": 301, "cad": 180, "gct": 242, "pain": 1.0, "state": {"composite": 54.7}, "best": 55}],
}


class FakeCtx:
    cfg = {"score": {"weights": {"threshold": 0.4}}, "hr": {"lthr": 173, "max": 195, "zones": [147, 156], "marathon_hr": [158, 163]}}
    ref_hr = 150
    race = T + dt.timedelta(days=60)
    rm = {"i1": RUN}
    fb = [{"date": str(T), "activity": "i1", "rpe": 6.0, "pain": 1.0, "pain_loc": "小腿 <前侧>"}]

    def runs(self, start=None, end=None):
        return [RUN]

    def feedback_for(self, aid):
        return [f for f in self.fb if f["activity"] == aid]

    def w(self, d, key):
        return {"ctl": 56.01, "atl": 60.8, "restingHR": 64, "hrv": 43, "sleepSecs": 24756, "sleepScore": 86}.get(key) if d == T else None

    def load_on(self, d):
        return 20

    def plan_row(self, label):
        return {"日期": "x", "阶段": "C 专项", "目标跑量km": "85", "长距离": "30", "关键课": "**半马测试**", "备注": ""}


class BodyText(HTMLParser):
    """Text a reader without JS sees: drops script/style/noscript, records tags and any hiding attribute."""

    def __init__(self):
        super().__init__()
        self.stack, self.text, self.cells, self.hidden = [], [], [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "hidden" in a or a.get("aria-hidden") == "true" or "display:none" in (a.get("style") or "").replace(" ", ""):
            self.hidden.append((tag, a))
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        assert self.stack and self.stack.pop() == tag, f"unbalanced </{tag}>"

    def handle_data(self, s):
        if "body" in self.stack and not {"script", "style", "noscript"} & set(self.stack):
            self.text.append(s)
            if self.stack[-1] in ("td", "p"):
                self.cells.append(s)


def parse(html):
    p = BodyText()
    p.feed(html)
    p.close()
    assert not p.stack, p.stack
    return p


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(dashboard, "build", lambda ctx: dict(DATA)):
            self.pages = dashboard.render_pages(FakeCtx(), "https://example.com/", published=True)
            self.local = dashboard.render(FakeCtx())

    def test_values_are_visible_without_js(self):
        for name, html in self.pages.items():
            with self.subTest(name):
                p = parse(html)
                for want in (str(T), "54.7", "77.7", "54.6", "+1.1", "300（75%）", "4:52", "5.00", "21:10", "168", "56.0", "6.9", "半马测试",
                             "1/10（小腿 <前侧>）"):
                    self.assertTrue(any(want in c for c in p.cells), want)
                self.assertEqual(p.hidden, [])
                self.assertNotIn("noscript", html.split("-->")[-1])

    def test_rpe_falls_back_to_feedback(self):
        self.assertIn("<td>6</td><td>1</td><td>54.6</td>", self.pages["latest.html"])

    def test_text_is_escaped_and_markers_are_filled(self):
        for html in (*self.pages.values(), self.local):
            self.assertIn("阈值 &lt;b&gt;2×5&lt;/b&gt; &amp; 测试", html)
            self.assertNotIn("<!--__", html)
            self.assertNotIn("/*__DATA__*/", html)

    def test_script_removes_snapshot_before_anything_else(self):
        html = self.pages["index.html"]
        main = html.rindex("<script>")
        self.assertTrue(html[main:].startswith('<script>\ndocument.getElementById("ssr-snapshot")?.remove();'))
        self.assertLess(html.index('<section id="ssr-snapshot">'), main)
        self.assertEqual(html.count('id="runs"'), 1)
        self.assertNotIn("ssr-snapshot", html[html.index("<style>"):html.index("</style>")])

    def test_latest_page_only_when_published(self):
        self.assertNotIn("<script", self.pages["latest.html"])
        self.assertNotIn("latest.html", self.local)
        for html in self.pages.values():
            self.assertNotIn('name="robots"', html)


if __name__ == "__main__":
    unittest.main()
