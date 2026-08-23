# garmin-daily

Daily Garmin Connect running briefing. Pulls HRV, VO2max, training status,
race predictions, recent activities and sleep, prints a compact JSON report.

## Setup

    pip install garminconnect

Set credentials (never commit these):

    export GARMIN_EMAIL=you@example.com
    export GARMIN_PASSWORD=yourpassword

Optionally override paths:

    export GARMIN_ENV=~/.garmin.env
    export GARMIN_SESSION_PATH=~/.garmin_session.json
    export GARMIN_VENV=/path/to/venv/site-packages

## Run

    python garmin_daily.py

The Garmin session is persisted so re-runs reuse the token store instead of
re-logging-in (which triggers rate limits).

## Cron example

    # daily 07:00
    0 7 * * * cd ~/src/garmin-daily && python garmin_daily.py