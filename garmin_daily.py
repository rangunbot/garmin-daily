#!/usr/bin/env python3
"""Daily Garmin Connect running briefing.

Pulls HRV, VO2max, training status, race predictions, recent activities and
sleep from Garmin Connect and prints a compact JSON report to stdout.

Credentials come from the environment (never hardcoded / committed):
  GARMIN_EMAIL, GARMIN_PASSWORD

The Garmin session is persisted to GARMIN_SESSION_PATH (default
~/.garmin_session.json) so re-runs reuse the token store instead of triggering
rate-limit-inducing re-logins.

Install:  pip install garminconnect
"""
import json
import os
import sys
from datetime import datetime, timedelta

try:
    from garminconnect import Garmin
except ImportError:
    # fall back to a venv path if passed explicitly
    _fl = os.environ.get("GARMIN_VENV")
    if _fl:
        sys.path.insert(0, _fl)
        from garminconnect import Garmin
    else:
        raise


def enable_verbose_logging(api):
    """Wrap the central API dispatcher to print request URLs + status to stderr.

    GarminConnect lib uses self._fresh_api_session() per call, so requests-level
    event hooks won't capture everything. Every data endpoint the briefing uses
    flows through _run_request(), so wrapping it gives full coverage without
    patching the library.
    """
    orig = api.client._run_request

    def wrapped(method, path, **kwargs):
        sys.stderr.write(f"[verbose] {method.upper()} {path}\n")
        sys.stderr.flush()
        resp = orig(method, path, **kwargs)
        try:
            sys.stderr.write(f"[verbose]   -> {getattr(resp, 'status_code', '?')}\n")
        except Exception:
            pass
        sys.stderr.flush()
        return resp

    api.client._run_request = wrapped

ENV_PATH = os.path.expanduser(os.environ.get("GARMIN_ENV", "~/.garmin.env"))
SESSION_PATH = os.path.expanduser(
    os.environ.get("GARMIN_SESSION_PATH", "~/.garmin_session.json")
)


def load_env(path):
    creds = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    creds[k.strip()] = v.strip()
    except FileNotFoundError:
        pass
    for k in ("GARMIN_EMAIL", "GARMIN_PASSWORD"):
        v = os.environ.get(k)
        if v:
            creds[k] = v
    return creds


def main():
    verbose = "--verbose" in sys.argv
    creds = load_env(ENV_PATH)
    email = creds.get("GARMIN_EMAIL") or os.environ.get("GARMIN_EMAIL")
    pwd = creds.get("GARMIN_PASSWORD") or os.environ.get("GARMIN_PASSWORD")
    if not email or not pwd:
        print("ERROR: set GARMIN_EMAIL and GARMIN_PASSWORD", file=sys.stderr)
        sys.exit(2)
    today = datetime.now().strftime("%Y-%m-%d")

    api = Garmin(email, pwd, is_cn=False)
    if verbose:
        enable_verbose_logging(api)
    if os.path.exists(SESSION_PATH):
        try:
            api.client.load(SESSION_PATH)
            api.login(tokenstore=SESSION_PATH)
        except Exception as e:
            print(f"WARN session reuse failed ({e}); fresh login", file=sys.stderr)
            api = Garmin(email, pwd, is_cn=False)
            api.login(tokenstore=SESSION_PATH)
    else:
        api.login(tokenstore=SESSION_PATH)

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