#!/usr/bin/env python3
"""Shared plumbing for the Garmin tools: credentials, session reuse, normalisation.

Every helper here exists because a hand-rolled variant of it went wrong at some
point (mis-parsed dates, a 14-day window used for a 4-week question, pace read
from a field Garmin does not send). Keep it in one place.

Credentials: GARMIN_EMAIL / GARMIN_PASSWORD from the environment or from the
dotenv file at GARMIN_ENV (default ~/.garmin.env). Never hardcoded.

Session: Garmin's token store is persisted to GARMIN_SESSION_PATH (default
~/.garmin_session.json). Garmin rate-limits hard on repeated logins, so reusing
the store is not an optimisation, it is required.
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta

ENV_PATH = os.path.expanduser(os.environ.get("GARMIN_ENV", "~/.garmin.env"))
SESSION_PATH = os.path.expanduser(
    os.environ.get("GARMIN_SESSION_PATH", "~/.garmin_session.json")
)

# Garmin typeKeys that mean "I was running". Add to this set rather than
# filtering inline, so `activities` and `weekly` never disagree.
RUNNING_TYPES = {
    "running",
    "trail_running",
    "treadmill_running",
    "track_running",
    "indoor_running",
    "virtual_run",
    "ultra_run",
    "obstacle_run",
}

WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# ---------------------------------------------------------------- credentials


def load_credentials(path: str | None = None) -> dict[str, str]:
    """Read GARMIN_EMAIL / GARMIN_PASSWORD from the dotenv file, env wins."""
    creds: dict[str, str] = {}
    try:
        with open(path or ENV_PATH) as fh:
            for line in fh:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    key, val = line.split("=", 1)
                    creds[key.strip()] = val.strip()
    except FileNotFoundError:
        pass
    for key in ("GARMIN_EMAIL", "GARMIN_PASSWORD"):
        if os.environ.get(key):
            creds[key] = os.environ[key]
    return creds


# ---------------------------------------------------------------- connection


def enable_verbose_logging(api) -> None:
    """Print every API request URL + status to stderr.

    The library opens a fresh requests session per call, so requests-level event
    hooks miss things. Every data endpoint flows through client._run_request(),
    which makes it the one place worth wrapping.
    """
    original = api.client._run_request

    def wrapped(method, path, **kwargs):
        sys.stderr.write(f"[verbose] {method.upper()} {path}\n")
        sys.stderr.flush()
        resp = original(method, path, **kwargs)
        sys.stderr.write(f"[verbose]   -> {getattr(resp, 'status_code', '?')}\n")
        sys.stderr.flush()
        return resp

    api.client._run_request = wrapped


def connect(verbose: bool = False, session_path: str | None = None):
    """Log in, reusing the persisted token store when possible."""
    from garminconnect import Garmin

    session = os.path.expanduser(session_path or SESSION_PATH)
    creds = load_credentials()
    email, password = creds.get("GARMIN_EMAIL"), creds.get("GARMIN_PASSWORD")
    if not email or not password:
        raise SystemExit("ERROR: set GARMIN_EMAIL and GARMIN_PASSWORD (env or ~/.garmin.env)")

    api = Garmin(email, password, is_cn=False)
    if verbose:
        enable_verbose_logging(api)

    if os.path.exists(session):
        try:
            api.client.load(session)
            api.login(tokenstore=session)
            return api
        except Exception as exc:  # stale/corrupt store -> one clean re-login
            sys.stderr.write(f"WARN session reuse failed ({exc}); fresh login\n")
            api = Garmin(email, password, is_cn=False)
            if verbose:
                enable_verbose_logging(api)

    api.login(tokenstore=session)
    return api


# ---------------------------------------------------------------- calendar


def week_start(day: date) -> date:
    """Monday of the week containing `day`."""
    return day - timedelta(days=day.weekday())


def week_bounds(day: date) -> tuple[date, date]:
    start = week_start(day)
    return start, start + timedelta(days=6)


def week_label(day: date) -> str:
    start, end = week_bounds(day)
    return f"KW{start.isocalendar()[1]:02d} {start:%Y-%m-%d}..{end:%Y-%m-%d}"


def stamp(day: date) -> str:
    """Date with weekday and ISO week — the thing to quote instead of guessing."""
    return f"{day:%Y-%m-%d} ({WD[day.weekday()]}, KW{day.isocalendar()[1]:02d})"


def resolve_today(today: str | None = None) -> date:
    return date.fromisoformat(today) if today else date.today()


# ---------------------------------------------------------------- activities


def norm_activity(raw: dict) -> dict:
    """Flatten a Garmin activity into the fields the reports actually use."""
    start = raw.get("startTimeLocal") or ""
    day = date.fromisoformat(start[:10]) if start[:10] else None
    speed = raw.get("averageSpeed") or raw.get("avgSpeed")  # m/s, not pace
    pace = round(1000 / speed / 60, 2) if speed else None
    return {
        "date": day.isoformat() if day else None,
        "weekday": WD[day.weekday()] if day else None,
        "iso_week": day.isocalendar()[1] if day else None,
        "start": start,
        "name": raw.get("activityName"),
        "type": (raw.get("activityType") or {}).get("typeKey"),
        "km": round((raw.get("distance") or 0) / 1000, 2),
        "minutes": round((raw.get("duration") or 0) / 60),
        "avg_hr": raw.get("averageHR"),
        "max_hr": raw.get("maxHR"),
        "pace_min_km": pace,
        "ascent_m": raw.get("elevationGain"),
    }


def fetch_activities(api, days: int = 28, end: date | None = None,
                     running_only: bool = True, everything: bool = False) -> list[dict]:
    """Activities over an explicit window, newest last.

    `days` is a parameter and not a constant for a reason: asking "km per week
    over the last 4 weeks" against a hardcoded 14-day pull silently answers a
    different question.
    """
    end = end or date.today()
    start = end - timedelta(days=days)
    acts = api.get_activities_by_date(
        start.isoformat(), end.isoformat(), None if everything else "running"
    ) or []
    out = []
    for raw in acts:
        item = norm_activity(raw)
        if running_only and not everything and item["type"] not in RUNNING_TYPES:
            continue
        if item["date"]:
            out.append(item)
    out.sort(key=lambda a: a["start"])
    return out


def km_by_week(activities: list[dict], weeks: int = 4, today: date | None = None) -> list[dict]:
    """Running kilometres grouped by Monday-start week, oldest first."""
    today = today or date.today()
    current = week_start(today)
    rows = []
    for offset in range(weeks - 1, -1, -1):
        start = current - timedelta(weeks=offset)
        end = start + timedelta(days=6)
        in_week = [
            a for a in activities
            if a.get("date") and start <= date.fromisoformat(a["date"]) <= end
        ]
        rows.append({
            "week_start": start.isoformat(),
            "week_end": end.isoformat(),
            "iso_week": start.isocalendar()[1],
            "runs": len(in_week),
            "km": round(sum(a["km"] for a in in_week), 1),
            "partial": start <= today <= end,
            "label": f"KW{start.isocalendar()[1]:02d} {start:%d.%m.}–{end:%d.%m.}",
        })
    return rows


# ---------------------------------------------------------------- health


def fetch_health(api, day: date) -> dict:
    """HRV (with the date it belongs to), sleep, VO2max, predictions, threshold."""
    iso = day.isoformat()
    out: dict = {"date": iso, "weekday": WD[day.weekday()], "iso_week": day.isocalendar()[1]}

    try:
        summary = (api.get_hrv_data(iso) or {}).get("hrvSummary") or {}
        baseline = summary.get("baseline") or {}
        out["hrv"] = {
            "date": summary.get("calendarDate", iso),
            "weekly_avg": summary.get("weeklyAvg"),
            "last_night": summary.get("lastNightAvg"),
            "status": summary.get("status"),
            "feedback": summary.get("feedbackPhrase"),
            # Garmin re-calibrates these after illness or a long break, so the
            # absolute number alone is not comparable across months.
            "balanced_low": baseline.get("balancedLow"),
            "balanced_high": baseline.get("balancedUpper"),
        }
    except Exception as exc:
        out["hrv"] = {"error": str(exc)}

    try:
        status = api.get_training_status(iso) or {}
        vo2 = status.get("mostRecentVO2Max") or {}
        generic = vo2.get("generic") or {}
        out["vo2max"] = generic.get("vo2MaxValue")
        out["vo2max_precise"] = vo2.get("vo2MaxPreciseValue") or generic.get("vo2MaxPreciseValue")
        out["training_status"] = status.get("trainingStatus")
        balance_map = (status.get("mostRecentTrainingLoadBalance") or {}).get(
            "metricsTrainingLoadBalanceDTOMap"
        ) or {}
        if balance_map:
            entry = next((v for v in balance_map.values() if v.get("primaryTrainingDevice")),
                         next(iter(balance_map.values())))
            out["load_balance"] = {
                "date": entry.get("calendarDate"),
                "aerobic_low": round(entry.get("monthlyLoadAerobicLow") or 0),
                "aerobic_low_target": [
                    entry.get("monthlyLoadAerobicLowTargetMin"),
                    entry.get("monthlyLoadAerobicLowTargetMax"),
                ],
                "aerobic_high": round(entry.get("monthlyLoadAerobicHigh") or 0),
                "aerobic_high_target": [
                    entry.get("monthlyLoadAerobicHighTargetMin"),
                    entry.get("monthlyLoadAerobicHighTargetMax"),
                ],
                "anaerobic": round(entry.get("monthlyLoadAnaerobic") or 0),
                "anaerobic_target": [
                    entry.get("monthlyLoadAnaerobicTargetMin"),
                    entry.get("monthlyLoadAnaerobicTargetMax"),
                ],
                "feedback": entry.get("trainingBalanceFeedbackPhrase"),
            }
    except Exception as exc:
        out["vo2max"] = {"error": str(exc)}

    try:
        pred = api.get_race_predictions() or {}
        out["race_predictions"] = {
            "5k": pred.get("time5K"),
            "10k": pred.get("time10K"),
            "half": pred.get("timeHalfMarathon"),
            "marathon": pred.get("timeMarathon"),
        }
    except Exception as exc:
        out["race_predictions"] = {"error": str(exc)}

    try:
        sleep = (api.get_sleep_data(iso) or {}).get("dailySleepDTO") or {}
        out["sleep"] = {
            "hours": round((sleep.get("sleepTimeSeconds") or 0) / 3600, 1),
            "score": ((sleep.get("sleepScores") or {}).get("overall") or {}).get("value"),
        }
    except Exception as exc:
        out["sleep"] = {"error": str(exc)}

    try:
        thr = (api.get_lactate_threshold() or {}).get("speed_and_heart_rate") or {}
        speed = thr.get("speed")
        # Garmin's unit for this field is unreliable: some payloads use m/s,
        # some are off by a decade. Only derive a pace inside a plausible
        # running range (2:30–11:00/km), otherwise report the raw speed.
        plausible = speed and 1.5 <= speed <= 6.7
        out["lactate_threshold"] = {
            "hr": thr.get("heartRate"),
            "pace_min_km": round(1000 / speed / 60, 2) if plausible else None,
            "raw_speed": speed,
            "date": (thr.get("calendarDate") or "")[:10],
        }
    except Exception as exc:
        out["lactate_threshold"] = {"error": str(exc)}

    return out


# ---------------------------------------------------------------- formatting


def fmt_pace(pace: float | None) -> str:
    """5.99 -> '5:59/km'."""
    if not pace:
        return "–"
    minutes = int(pace)
    seconds = round((pace - minutes) * 60)
    if seconds == 60:
        minutes, seconds = minutes + 1, 0
    return f"{minutes}:{seconds:02d}/km"


def fmt_duration(seconds: int | None) -> str:
    if not seconds:
        return "–"
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
