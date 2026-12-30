"""
python3 -m coach init [--reset --yes]   第一次使用：生成 athlete.toml / 凭据文件模板，建好目录（--reset 清掉仓库里作者的个人数据）
python3 -m coach today            晨间准备度报告（先增量同步）
python3 -m coach run [ID|日期]     跑后分析，默认最近一次跑步
python3 -m coach week [日期]       周复盘，默认最近一个完整周（周日当天=本周）
python3 -m coach runs [--days 42] [--group easy|long|tempo|interval|race]
python3 -m coach serve [--port 8787] [--open]   训练中心（本地网页，实时读取报告与教练结论，可直接同步/生成报告/提交反馈）
python3 -m coach dash             静态看板 reports/dashboard.html（today/run/week/log 后自动更新）
python3 -m coach publish [--dry-run]   把静态看板发布到 GitHub Pages（gh-pages 分支；先同步）
python3 -m coach log ...          记录主观反馈（RPE、疼痛等）
python3 -m coach sync [--full] [--rebuild]
python3 -m coach push-plan [周] [--apply]   把周计划推到 Intervals.icu 日历（默认只预览），再在手机 App 里同步到手表
所有报告命令加 --offline 可跳过同步，只用本地缓存。
"""
import argparse
import datetime as dt
import sys

from . import dashboard, reports, store


def _sync(args):
    if getattr(args, "offline", False):
        return None
    _, err = store.safe_sync(quiet=False)
    if err:
        print(f"⚠️ 同步失败，改用本地缓存：{err}", file=sys.stderr)
    return err


PERSONAL = ["reports", "plan/season_plan.md", "plan/weeks", "journal/feedback.jsonl",
            "docs/athlete_background.md", "docs/running_pb.md"]


def _init(args):
    import shutil
    from . import config
    root = config.ROOT
    if args.reset:
        if not args.yes:
            print("--reset 会删除仓库里原作者的个人数据，并用 athlete.example.toml 覆盖 athlete.toml：")
            for x in PERSONAL + ["athlete.toml"]:
                print("  ", x)
            print("确认无误请加 --yes。已提交的内容可以用 git 恢复。")
            raise SystemExit(2)
        for x in PERSONAL:
            t = root / x
            if t.is_dir():
                shutil.rmtree(t)
            elif t.exists():
                t.unlink()
        (root / "athlete.toml").unlink(missing_ok=True)
        print("已清掉原作者的个人数据。")
    for d in ("data", "reports/daily", "reports/runs", "reports/weekly", "plan/weeks", "journal"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "journal/feedback.jsonl").touch()
    made = []
    for dst, src in (("athlete.toml", "athlete.example.toml"), ("intervals_icu_api.txt", "intervals_icu_api.example.txt")):
        if not (root / dst).exists():
            shutil.copy(root / src, root / dst)
            made.append(dst)
    print("已生成：" + "、".join(made) if made else "athlete.toml 和 intervals_icu_api.txt 都已存在，未改动。")
    print("""
下一步：
  1. 编辑 athlete.toml，改掉带“← 必改”的项（目标、心率、伤病史等）
  2. 编辑 intervals_icu_api.txt，填入 Intervals.icu 的 athlete id 和 API key
     （或设置环境变量 INTERVALS_ICU_ID / INTERVALS_ICU_TOKEN）
  3. python3 -m coach sync --full        # 首次全量同步，历史越长越慢
  4. python3 -m coach serve --open       # 打开训练中心；或让 agent 跑 `python3 -m coach today`""")


def main():
    p = argparse.ArgumentParser(prog="python3 -m coach", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    ini = sub.add_parser("init", help="第一次使用：生成配置模板、建目录")
    ini.add_argument("--reset", action="store_true", help="清掉仓库里原作者的个人数据（报告、计划、反馈、背景）")
    ini.add_argument("--yes", action="store_true", help="确认 --reset")

    s = sub.add_parser("sync")
    s.add_argument("--full", action="store_true")
    s.add_argument("--no-streams", action="store_true")
    s.add_argument("--rebuild", action="store_true", help="重算所有跑步指标")

    for name in ("today", "run", "week", "runs", "dash", "publish"):
        sp = sub.add_parser(name)
        sp.add_argument("--offline", action="store_true")
        if name in ("today", "week"):
            sp.add_argument("date", nargs="?")
        if name == "publish":
            sp.add_argument("--dry-run", action="store_true", help="只生成 reports/dashboard.published.html 和 latest.published.html，不推送")
        if name == "run":
            sp.add_argument("ref", nargs="?", default="latest", help="活动ID、日期YYYY-MM-DD 或 latest")
        if name == "runs":
            sp.add_argument("--days", type=int, default=42)
            sp.add_argument("--group")

    sv = sub.add_parser("serve", help="本地训练中心网页")
    sv.add_argument("--port", type=int, default=8787)
    sv.add_argument("--host", default="127.0.0.1", help="0.0.0.0 可让同一局域网的手机访问")
    sv.add_argument("--open", action="store_true", help="启动后打开浏览器")

    pp = sub.add_parser("push-plan", help="把周计划（plan/weeks/<周>.workouts.toml）推到 Intervals.icu 日历，默认只预览")
    pp.add_argument("week", nargs="?", help="2026-W47 或该周任意日期；默认最新一份")
    pp.add_argument("--apply", action="store_true", help="真的写线上（需用户授权）")
    pp.add_argument("--keep-stale", action="store_true", help="不删除线上已有、但文件里已去掉的教练事件")

    lg = sub.add_parser("log", help="记录主观反馈")
    lg.add_argument("--date", default=str(dt.date.today()))
    lg.add_argument("--activity", help="活动ID；跑后反馈必填，不填则为当天整体反馈")
    lg.add_argument("--rpe", type=float)
    lg.add_argument("--pain", type=float, help="0–10 最大疼痛")
    lg.add_argument("--pain-loc")
    lg.add_argument("--pain-when", help="跑中/跑后/次日/晨起")
    lg.add_argument("--gait", help="正常/改变")
    lg.add_argument("--fatigue")
    lg.add_argument("--fuel")
    lg.add_argument("--type", help="修正跑步类型：easy recovery long long_quality tempo threshold interval race short")
    lg.add_argument("--strength", choices=["A", "B", "C", "D", "a", "b", "c", "d"], help="这条记录是力量课：A 下肢主力量 / B 小腿肌腱+后链激活 / C 跑者核心 / D 下肢轻量")
    lg.add_argument("--soreness", type=float, help="0–10 力量课后/次日的肌肉酸痛（DOMS，不是骨性疼痛）")
    lg.add_argument("--red-flag", action="store_true", help="骨性压痛/跳跃痛/跛行/持续到次日/全身病症")
    lg.add_argument("--note")

    args = p.parse_args()
    if args.cmd == "init":
        _init(args)
        return
    if args.cmd == "serve":
        from . import server
        server.serve(args.host, args.port, args.open)
        return
    if args.cmd == "push-plan":
        from . import push
        push.push(args.week, apply=args.apply, prune=not args.keep_stale)
        return
    if args.cmd == "sync":
        from .api import ApiError
        try:
            store.sync(full=args.full, fetch_streams=not args.no_streams)
        except ApiError as e:
            raise SystemExit(f"同步失败：{e}")
        if args.rebuild:
            print(f"重算 {store.rebuild_metrics(force=True)} 个", file=sys.stderr)
        return
    if args.cmd == "log":
        entry = {k: v for k, v in {
            "date": args.date, "activity": args.activity, "rpe": args.rpe, "pain": args.pain,
            "pain_loc": args.pain_loc, "pain_when": args.pain_when, "gait": args.gait, "fatigue": args.fatigue,
            "fuel": args.fuel, "type": args.type,
            "strength": args.strength.upper() if args.strength else None, "soreness": args.soreness, "red_flag": args.red_flag or None, "note": args.note,
            "logged_at": dt.datetime.now().isoformat(timespec="seconds"),
        }.items() if v is not None}
        store.add_feedback(entry)
        if args.type:
            store.rebuild_metrics()
        print("已记录：", entry)
        _refresh()
        return

    err = _sync(args)
    if args.cmd == "publish":
        from . import publish
        publish.publish(err, dry_run=args.dry_run)
        return
    if args.cmd == "dash":
        for p in dashboard.write(err):
            print(f"[已生成 {p}]")
        return
    if args.cmd == "today":
        text, path = reports.morning(args.date, err)
    elif args.cmd == "run":
        text, path = reports.run_report(args.ref, err)
    elif args.cmd == "week":
        text, path = reports.weekly(args.date, err)
    else:
        text, path = reports.list_runs(args.days, args.group, err)
    print(text)
    if path:
        print(f"\n[已保存 {path.relative_to(path.parents[2])}]")
    if args.cmd in ("today", "run", "week"):
        _refresh(err)


def _refresh(err=None):
    try:
        print("[看板已更新 " + "、".join(p.name for p in dashboard.write(err)) + "]")
    except Exception as e:  # dashboard must never block a report
        print(f"⚠️ 看板生成失败：{e}", file=sys.stderr)


if __name__ == "__main__":
    main()
