#!/usr/bin/env python3
"""Garmin Connect CLI: activities, weekly volume, health, training load.

    garmintool.py activities --days 28
    garmintool.py weekly --weeks 6
    garmintool.py health
    garmintool.py load

Design rule: every line of output carries the calendar date it refers to
(date, weekday, ISO week). Dates get misread; labels do not.

Run it with the venv that has garminconnect installed:
    ~/venvs/garmin/bin/python garmintool.py weekly --weeks 4
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date

import garmin_core as core


def cmd_activities(api, args) -> int:
    today = core.resolve_today(args.today)
    acts = core.fetch_activities(
        api, days=args.days, end=today, everything=args.all_types
    )
    if args.json:
        print(json.dumps({"as_of": today.isoformat(), "activities": acts},
                         ensure_ascii=False, indent=1))
        return 0

    print(f"as of {core.stamp(today)} · window {args.days}d · {len(acts)} activities")
    if not acts:
        return 0
    for a in acts:
        when = f"{a['date']} {a['weekday']}" if a["date"] else "?"
        hr = f"{int(a['avg_hr'])}" if a["avg_hr"] else " – "
        print(
            f"{when}  KW{a['iso_week']:02d}  {a['km']:5.2f} km  "
            f"{a['minutes']:3d} min  HR {hr:>3}  "
            f"{core.fmt_pace(a['pace_min_km']):>8}  "
            f"{int(a['ascent_m'] or 0):3d} hm  {a['name']} [{a['type']}]"
        )
    total = sum(a["km"] for a in acts)
    print(f"{'-' * 60}\ntotal {total:.1f} km over {len(acts)} activities")
    return 0


def cmd_weekly(api, args) -> int:
    today = core.resolve_today(args.today)
    # Fetch the whole span plus a few days of slack, so the oldest week is not
    # silently clipped by the query window.
    span = args.weeks * 7 + 7
    acts = core.fetch_activities(api, days=span, end=today, everything=args.all_types)
    rows = core.km_by_week(acts, weeks=args.weeks, today=today)

    if args.json:
        print(json.dumps({"as_of": today.isoformat(), "weeks": rows}, indent=1))
        return 0

    print(f"as of {core.stamp(today)} · Monday-start weeks")
    for row in rows:
        state = "running" if row["partial"] else "full"
        print(
            f"{row['label']}  {row['km']:6.1f} km  "
            f"{row['runs']} run(s)  [{state}]"
        )
    complete = [r for r in rows if not r["partial"]]
    if complete:
        avg = sum(r["km"] for r in complete) / len(complete)
        print(f"{'-' * 60}\naverage of complete weeks: {avg:.1f} km")
    return 0


def cmd_health(api, args) -> int:
    today = core.resolve_today(args.today)
    data = core.fetch_health(api, today)

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return 0

    print(f"as of {core.stamp(today)}")

    hrv = data.get("hrv") or {}
    if "error" in hrv:
        print(f"HRV       unavailable ({hrv['error']})")
    else:
        band = ""
        if hrv.get("balanced_low") is not None:
            band = f"  baseline {hrv['balanced_low']}–{hrv['balanced_high']}"
        print(f"HRV       weekly avg {hrv.get('weekly_avg')} · last night "
              f"{hrv.get('last_night')} · {hrv.get('status')}{band}")
        print(f"          (values dated {hrv.get('date')}, {hrv.get('feedback')})")

    print(f"VO2max    {data.get('vo2max')} (precise {data.get('vo2max_precise')})")

    sleep = data.get("sleep") or {}
    if "error" not in sleep:
        print(f"Sleep     {sleep.get('hours')} h · score {sleep.get('score')}")

    lthr = data.get("lactate_threshold") or {}
    if "error" not in lthr:
        if lthr.get("pace_min_km"):
            where = core.fmt_pace(lthr["pace_min_km"])
        else:
            where = f"pace n/a (raw speed {lthr.get('raw_speed')})"
        print(f"Threshold HR {lthr.get('hr')} at {where} (set {lthr.get('date')})")

    pred = data.get("race_predictions") or {}
    if "error" not in pred:
        parts = [f"{label} {core.fmt_duration(pred.get(key))}"
                 for label, key in (("5k", "5k"), ("10k", "10k"),
                                    ("HM", "half"), ("M", "marathon"))]
        print("Predict   " + " · ".join(parts))
    return 0


def cmd_load(api, args) -> int:
    today = core.resolve_today(args.today)
    data = core.fetch_health(api, today)
    balance = data.get("load_balance")

    if args.json:
        print(json.dumps({"as_of": today.isoformat(),
                          "training_status": data.get("training_status"),
                          "load_balance": balance}, ensure_ascii=False, indent=1))
        return 0

    status = data.get("training_status") or "not available"
    print(f"as of {core.stamp(today)} · training status {status}")
    if not balance:
        print("no load balance data (Garmin needs more history in the window)")
        return 0
    print(f"values dated {balance.get('date')} · {balance.get('feedback')}")

    def line(name, value, target):
        low, high = target
        verdict = "ok"
        if low is not None and value < low:
            verdict = "LOW"
        elif high is not None and value > high:
            verdict = "HIGH"
        return (f"{name:13s} {value:5d}  target {low}–{high}  {verdict}")

    print(line("aerobic low", balance["aerobic_low"], balance["aerobic_low_target"]))
    print(line("aerobic high", balance["aerobic_high"], balance["aerobic_high_target"]))
    print(line("anaerobic", balance["anaerobic"], balance["anaerobic_target"]))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Garmin Connect reports: activities, weekly volume, health, load."
    )
    parser.add_argument("--verbose", action="store_true",
                        help="log every API request URL + status to stderr")
    parser.add_argument("--today", metavar="YYYY-MM-DD",
                        help="reference date instead of the system date")
    sub = parser.add_subparsers(dest="command", required=True)

    p_act = sub.add_parser("activities", help="list activities with date, weekday, ISO week")
    p_act.add_argument("--days", type=int, default=28)
    p_act.add_argument("--all-types", action="store_true",
                       help="include cycling/other activities, not just running")
    p_act.add_argument("--json", action="store_true")
    p_act.set_defaults(func=cmd_activities)

    p_week = sub.add_parser("weekly", help="running km per Monday-start week")
    p_week.add_argument("--weeks", type=int, default=4)
    p_week.add_argument("--all-types", action="store_true")
    p_week.add_argument("--json", action="store_true")
    p_week.set_defaults(func=cmd_weekly)

    p_health = sub.add_parser("health", help="HRV, sleep, VO2max, predictions, threshold")
    p_health.add_argument("--json", action="store_true")
    p_health.set_defaults(func=cmd_health)

    p_load = sub.add_parser("load", help="training load balance vs Garmin targets")
    p_load.add_argument("--json", action="store_true")
    p_load.set_defaults(func=cmd_load)

    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        api = core.connect(verbose=args.verbose)
    except Exception as exc:
        print(f"ERROR: Garmin login failed: {exc}", file=sys.stderr)
        return 2
    return args.func(api, args)


if __name__ == "__main__":
    sys.exit(main())
