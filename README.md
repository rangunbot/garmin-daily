# garmin-daily

Pull data straight out of Garmin Connect: runs, weekly volume, HRV, training
load balance. No scraping, no browser, no exported ZIP files — just the
undocumented API the Garmin app itself uses, via
[`garminconnect`](https://pypi.org/project/garminconnect/).

Two entry points:

- `garmintool.py` — the toolkit, for looking at things.
- `garmin_daily.py` — one JSON blob per day, for a scheduler.

## Why this exists

Garmin Connect is a good watch and a mediocre report. The web UI shows you
today; it does not answer "how many kilometres per Monday-start week" or
"is my anaerobic load below target this month". That is what this does.

## Install

Python 3.10+, and a venv:

```sh
python3 -m venv ~/venvs/garmin
~/venvs/garmin/bin/pip install garminconnect
```

Credentials, never in the repo:

```sh
cat > ~/.garmin.env <<'EOF'
GARMIN_EMAIL=you@example.com
GARMIN_PASSWORD=...
EOF
chmod 600 ~/.garmin.env
```

Alternatively set `GARMIN_EMAIL` / `GARMIN_PASSWORD` in the environment. Point
`GARMIN_ENV` at a different dotenv file if you keep secrets elsewhere.

The first login may ask for an MFA code. After that the token store at
`~/.garmin_session.json` (override: `GARMIN_SESSION_PATH`) is reused. Do not
delete it casually: repeated fresh logins get you rate-limited fast.

## Usage

```sh
PY=~/venvs/garmin/bin/python

$PY garmintool.py activities --days 28      # every run, with date + weekday + ISO week
$PY garmintool.py activities --all-types    # cycling, HIIT, fishing — the whole load
$PY garmintool.py weekly --weeks 6          # km per Monday-start week
$PY garmintool.py health                    # HRV, sleep, VO2max, predictions, LTHR
$PY garmintool.py load                      # training load balance vs Garmin targets
```

Add `--json` to any subcommand for machine-readable output, `--verbose` (global,
before the subcommand) to log every API request URL and status to stderr, and
`--today YYYY-MM-DD` to pin the reference date.

Daily briefing, JSON on stdout:

```sh
$PY garmin_daily.py
```

Example weekly output:

```
as of 2026-12-11 (Fri, KW50) · Monday-start weeks
KW45 02.11.–08.11.     0.0 km  0 run(s)  [full]
KW46 09.11.–15.11.     7.3 km  2 run(s)  [full]
KW50 07.12.–13.12.     8.1 km  1 run(s)  [running]
```

## Design notes

Three rules, all of them learned by getting them wrong:

**Every output line carries its date.** Date, weekday and ISO week, stamped on
each row. Reading "the long run was Sunday" off a list without dates is how you
end up reasoning about the wrong week — and a tool that invites that mistake is
a broken tool. Same reason there is a `--today` override: the reference date
should be an argument, not an assumption.

**The window is a parameter, not a constant.** `weekly --weeks 6` fetches six
weeks plus slack. An earlier version answered "km per week over four weeks" out
of a hardcoded 14-day pull, which is a confident answer to a question nobody
asked. Weeks are Monday-start; the current week is marked `[running]` and left
out of the average.

**Running-only hides the load.** `activities` filters on Garmin `typeKey`
(`running`, `trail_running`, …). That is right for pace analysis and misleading
for fatigue: a week with 8 km of running and 90 km of cycling plus two HIIT
sessions is not a light week, and Garmin's load balance knows it even when the
run list does not. Use `--all-types` before drawing conclusions about training.

Smaller ones, worth knowing before touching the code:

- Pace is derived from `averageSpeed` (m/s). Garmin does not reliably send a
  pace field, even though some payloads pretend to.
- `hrvSummary` is a dict in `garminconnect` 0.3.x, not a list, and arrives
  incomplete often enough that every field access needs a fallback.
- Garmin re-calibrates the HRV baseline after illness or a long break, so a
  weekly average is only comparable across months together with
  `balancedLow`/`balancedUpper`.
- The lactate-threshold endpoint's `speed` field has no trustworthy unit; a pace
  is only printed when the value falls inside a plausible running range.
- Load balance lives inside `get_training_status()` under
  `mostRecentTrainingLoadBalance.metricsTrainingLoadBalanceDTOMap` — per device,
  keyed by device id, with `primaryTrainingDevice` marking the one to read.

## Scheduling

`garmin_daily.py` prints JSON and nothing else, so cron or a scheduler can pipe
it wherever. Example crontab line:

```
0 7 * * * GARMIN_ENV=/home/you/.garmin.env /home/you/venvs/garmin/bin/python /home/you/src/garmin-daily/garmin_daily.py
```

Keep it to one run a day. Garmin's rate limiting is real, and it does not care
that your job was cheap.

## License

Do what you want with it.
