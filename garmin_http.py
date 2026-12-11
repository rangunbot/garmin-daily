#!/usr/bin/env python3
"""Render the Emacs REST Client collection with a live Garmin token.

restclient-mode cannot do OAuth, so somebody has to pour the bearer token into
the file. That is this: same token store as garmintool.py (~/.garmin_session.json),
refreshed if needed, written into the variables block of
`restclient/garmin.http`.

  python garmin_http.py render                 # -> ~/.garmin.http (0600)
  python garmin_http.py render --out /tmp/g.http
  python garmin_http.py render --today 2026-12-11
  python garmin_http.py check                  # token expiry + one test call
  python garmin_http.py token                  # the bearer token, for pasting
  python garmin_http.py curl                   # curl commands instead

The token is a DI OAuth2 JWT valid for roughly 24 hours, so a rendered file has
a shelf life. 401 means re-render. The rendered file is a secret: it is written
0600, and `render` refuses to put it inside the repo.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import stat
import subprocess
import sys
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TEMPLATE = os.path.join(HERE, "restclient", "garmin.http")
DEFAULT_OUT = os.path.expanduser("~/.garmin.http")

# Variable names the template defines; the renderer rewrites exactly these.
VARS = ("host", "user", "token", "today", "week_ago", "activity_id")
VAR_LINE = re.compile(r"^:(?P<name>[a-z_]+)\s*=.*$", re.MULTILINE)


# ------------------------------------------------------------------ token bits


def jwt_expiry(token: str) -> datetime | None:
    """Read `exp` out of the token. The payload is base64, not encrypted.

    Printing the expiry is not a leak; printing the token would be.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return None
    seg = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(seg))
        return datetime.fromtimestamp(payload["exp"])
    except Exception:
        return None


def live_session():
    """Log in via the shared plumbing and make sure the token is not stale."""
    import garmin_core as gc

    api = gc.connect()
    # Cheap authenticated call: _run_request refreshes the token when it is
    # about to expire, so after this the token in memory is usable.
    api.client.connectapi("/userprofile-service/userprofile/user-settings")
    token = api.client.di_token
    if not token:
        raise SystemExit("ERROR: login produced no DI token")
    return token, api.display_name


# --------------------------------------------------------------------- render


def is_inside_repo(path: str) -> bool:
    directory = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.exists(os.path.join(directory, ".git")):
            return True
        parent = os.path.dirname(directory)
        if parent == directory:
            return False
        directory = parent


def fill(template: str, values: dict[str, str]) -> str:
    """Rewrite the `:name = value` lines, leaving everything else alone."""
    def sub(match: re.Match) -> str:
        name = match.group("name")
        if name in values:
            return f":{name} = {values[name]}"
        return match.group(0)

    rendered = VAR_LINE.sub(sub, template)
    missing = [n for n in values if f":{n} =" not in rendered]
    if missing:
        raise SystemExit(f"ERROR: template lacks variables: {', '.join(missing)}")
    return rendered


def cmd_render(args) -> int:
    today = date.fromisoformat(args.today) if args.today else date.today()
    out = os.path.abspath(os.path.expanduser(args.out))

    if is_inside_repo(out) and not args.force:
        raise SystemExit(
            f"ERROR: refusing to write a token into the repo ({out}); "
            "use --out ~/.garmin.http or --force"
        )

    token, user = live_session()
    with open(TEMPLATE) as fh:
        template = fh.read()

    rendered = fill(template, {
        "host": args.host,
        "user": user,
        "token": token,
        "today": today.isoformat(),
        "week_ago": (today - timedelta(days=7)).isoformat(),
        "activity_id": str(args.activity_id),
    })

    with open(out, "w") as fh:
        fh.write(rendered)
    os.chmod(out, stat.S_IRUSR | stat.S_IWUSR)

    expiry = jwt_expiry(token)
    print(f"rendered {out} ({len(rendered)} bytes, mode 600)")
    print(f"user     {user}")
    if expiry:
        left = expiry - datetime.now()
        print(f"token    valid until {expiry:%Y-%m-%d %H:%M} "
              f"({int(left.total_seconds() // 60)} min left)")
    print("open it in Emacs: C-x C-f, then M-x restclient-mode (or use garmin-restclient.el)")
    return 0


def cmd_check(args) -> int:
    token, user = live_session()
    expiry = jwt_expiry(token)
    print(f"user  {user}")
    if expiry:
        left = (expiry - datetime.now()).total_seconds() / 60
        print(f"token valid until {expiry:%Y-%m-%d %H:%M} ({int(left)} min left)")
    import requests

    resp = requests.get(
        f"{args.host}/userprofile-service/userprofile/user-settings",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        timeout=20,
    )
    print(f"test call  -> {resp.status_code} "
          f"{'ok' if resp.status_code == 200 else 'TOKEN DEAD, re-render'}")
    return 0 if resp.status_code == 200 else 1


def cmd_token(args) -> int:
    token, _ = live_session()
    print(token)
    return 0


CURL_CALLS = (
    ("hrv", "/hrv-service/hrv/{today}"),
    ("trainingstatus", "/metrics-service/metrics/trainingstatus/aggregated/{today}"),
    ("activities", "/activitylist-service/activities/search/activities"
                   "?startDate={week_ago}&endDate={today}&start=0&limit=5&activityType=running"),
    ("racepredictions", "/metrics-service/metrics/racepredictions/latest/{user}"),
)


def cmd_curl(args) -> int:
    token, user = live_session()
    today = date.fromisoformat(args.today) if args.today else date.today()
    values = {
        "user": user,
        "today": today.isoformat(),
        "week_ago": (today - timedelta(days=7)).isoformat(),
    }
    print("# bearer token expires in ~24h; re-run this to refresh")
    for name, path in CURL_CALLS:
        url = args.host + path.format(**values)
        print(f"\n# {name}\ncurl -sS -H 'Authorization: Bearer $GARMIN_TOKEN' "
              f"-H 'Accept: application/json' \\\n  '{url}'")
    print("\n# then: export GARMIN_TOKEN='<python garmin_http.py token>'")
    return 0


# ----------------------------------------------------------------------- main


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="https://connectapi.garmin.com")
    sub = parser.add_subparsers(dest="command")

    p_render = sub.add_parser("render", help="write a .http file with a fresh token")
    p_render.add_argument("--out", default=DEFAULT_OUT)
    p_render.add_argument("--today", default=None, help="YYYY-MM-DD reference date")
    p_render.add_argument("--activity-id", type=int, default=0)
    p_render.add_argument("--force", action="store_true",
                          help="allow writing inside a git repo")
    p_render.set_defaults(func=cmd_render)

    p_check = sub.add_parser("check", help="token expiry and a live test call")
    p_check.set_defaults(func=cmd_check)

    p_token = sub.add_parser("token", help="print the bearer token")
    p_token.set_defaults(func=cmd_token)

    p_curl = sub.add_parser("curl", help="print curl commands")
    p_curl.add_argument("--today", default=None)
    p_curl.set_defaults(func=cmd_curl)

    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        args = parser.parse_args(["render", *(argv or [])])
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
