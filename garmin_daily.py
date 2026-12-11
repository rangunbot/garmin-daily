#!/usr/bin/env python3
"""Daily Garmin Connect running briefing.

Pulls HRV, VO2max, training status, race predictions, recent activities and
sleep from Garmin Connect and prints a compact JSON report to stdout. Meant to
be triggered by a scheduler; the output is machine-readable on purpose.

Credentials come from the environment or GARMIN_ENV (default ~/.garmin.env).
The token store is persisted so re-runs reuse it instead of re-logging in —
Garmin rate-limits repeated logins hard.

Install:  pip install garminconnect
"""
import json
import sys
from datetime import datetime, timedelta

import garmin_core as core


def main():
    verbose = "--verbose" in sys.argv
    today = datetime.now().strftime("%Y-%m-%d")

    try:
        api = core.connect(verbose=verbose)
    except Exception as exc:
        print(f"ERROR: Garmin login failed: {exc}", file=sys.stderr)
        sys.exit(2)

    report = {"date": today}

    # HRV (response shape varies; handle partial/incomplete replies)
    try:
        hrv = api.get_hrv_data(today)
        s = hrv.get("hrvSummary") or {}  # dict in garminconnect 0.3.x
        report["hrv"] = {
            "weekly_avg": s.get("weeklyAvg"),
            "last_night": s.get("lastNightAvg"),
            "status": s.get("status"),
            "baseline": s.get("baseline", {}),
            "feedback": s.get("feedbackPhrase"),
        }
    except Exception as e:
        report["hrv"] = {"error": str(e)}

    # Training status / VO2max
    try:
        ts = api.get_training_status(today) or {}
        vo2 = (ts.get("mostRecentVO2Max") or {}).get("generic", {}).get("vo2MaxValue")
        report["vo2max"] = vo2
        report["training_status"] = ts.get("trainingStatus")
        report["load"] = {
            "acute": ts.get("acuteLoad"),
            "chronic": ts.get("chronicLoad"),
            "ratio": ts.get("trainingLoadRatio"),
        }
    except Exception as e:
        report["vo2max"] = {"error": str(e)}

    # Race predictions
    try:
        rp = api.get_race_predictions()
        report["race_predictions"] = {
            "5k": rp.get("time5K"),
            "10k": rp.get("time10K"),
            "half": rp.get("timeHalfMarathon"),
            "marathon": rp.get("timeMarathon"),
        }
    except Exception as e:
        report["race_predictions"] = {"error": str(e)}

    # Last 14 days of runs
    try:
        end = datetime.now()
        start = end - timedelta(days=14)
        acts = api.get_activities_by_date(
            start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"), "running"
        )
        report["activities_14d"] = [
            {
                "date": a.get("startTimeLocal", "")[:10],
                "name": a.get("activityName"),
                "dist_km": round(a.get("distance", 0) / 1000, 2),
                "dur_min": round(a.get("duration", 0) / 60),
                "avg_hr": a.get("averageHR"),
                # Garmin returns averageSpeed (m/s); older payloads had averagePace
                "pace_min_km": round(1000 / spd / 60, 2)
                if (spd := (a.get("averageSpeed") or a.get("avgSpeed")))
                else None,
            }
            for a in acts
        ]
    except Exception as e:
        report["activities_14d"] = {"error": str(e)}

    # Sleep (best effort)
    try:
        sleep = api.get_sleep_data(today)
        if sleep:
            daily = sleep.get("dailySleepDTO")
            report["sleep"] = {
                "sleep_time": daily.get("sleepTime"),
                "sleep_score": (daily.get("sleepScores") or {})
                .get("overall", {})
                .get("value"),
                "total_sleep_seconds": daily.get("sleepTimeSeconds"),
            }
        else:
            report["sleep"] = {"note": "no sleep data"}
    except Exception as e:
        report["sleep"] = {"error": str(e)}

    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
