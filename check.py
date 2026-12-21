#!/usr/bin/env python3
"""Checks every SlateOS service once and folds the result into
data/status.json, which the status page reads.

Run by GitHub Actions every 5 minutes (.github/workflows/check.yml), so the
status page keeps working when the SlateOS laptop is off."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("STATUS_DATA") or os.path.join(HERE, "data", "status.json")
# a file naming a service id makes that service report down: for testing the page
FAKE = os.environ.get("STATUS_FAKE_OUTAGE_FILE", "")
INTERVAL_MIN = float(os.environ.get("STATUS_INTERVAL_MINUTES", "5"))
SLOW_MS = 4000          # slower than this counts as degraded
KEEP_DAYS = 90
KEEP_RECENT = int(os.environ.get("STATUS_KEEP_RECENT", 24 * 12))  # ~24 h of 5-minute checks
UA = "SlateOS-Status/1.0 (+https://status.slateinside.com)"

# id, name, group, description, url, method, must_contain
SERVICES = [
    ("website", "Website", "Website",
     "www.slateinside.com", "https://www.slateinside.com/", "GET", "SlateOS"),
    ("download-page", "Download page", "Website",
     "The page where you get SlateOS", "https://www.slateinside.com/en/download/", "GET", "slate-1.0"),
    ("iso", "SlateOS download", "Downloads",
     "The SlateOS 1.0 install file", "https://dl.slateinside.com/iso/1.0/slate-1.0-amd64.iso", "HEAD", None),
    ("updates", "Update server", "Downloads",
     "Where SlateOS gets its updates", "https://dl.slateinside.com/apt/dists/resolute/InRelease", "GET", "Origin:"),
    ("updates-mirror", "Backup update server", "Downloads",
     "Used automatically if the main one is down",
     "https://slate-inside.github.io/packages/dists/resolute/InRelease", "GET", "Origin:"),
    ("account", "Slate Account", "Accounts",
     "Sign-in, profiles and the account website", "https://account.slateinside.com/healthz", "GET", None),
    ("discord", "Discord community", "Community",
     "The Slate Inside server", "https://discord.com/api/v10/invites/adxWFNK3PQ", "GET", "Slate Inside"),
]


def probe(url, method, must):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": UA, "Cache-Control": "no-cache"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(400_000) if method == "GET" else b""
            ms = int((time.monotonic() - t0) * 1000)
            if r.status >= 400:
                return "down", ms, f"HTTP {r.status}"
            if must and must.encode() not in body:
                return "down", ms, "unexpected content"
            return ("degraded" if ms > SLOW_MS else "up"), ms, f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return "down", int((time.monotonic() - t0) * 1000), f"HTTP {e.code}"
    except Exception as e:  # timeouts, DNS, TLS
        return "down", int((time.monotonic() - t0) * 1000), type(e).__name__


def check(url, method, must):
    status, ms, note = probe(url, method, must)
    if status == "down":            # one retry, so a blip isn't an outage
        time.sleep(5)
        status, ms, note = probe(url, method, must)
    return status, ms, note


def main():
    return run()


def run():
    try:
        with open(DATA) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {"services": [], "incidents": []}
    old = {s["id"]: s for s in data.get("services", [])}
    incidents = data.get("incidents", [])
    now = datetime.now(timezone.utc).replace(microsecond=0)
    stamp = now.isoformat().replace("+00:00", "Z")
    day = now.strftime("%Y-%m-%d")

    fake = set()
    if FAKE and os.path.exists(FAKE):
        fake = set(open(FAKE).read().split())
    with ThreadPoolExecutor(len(SERVICES)) as pool:
        results = list(pool.map(lambda s: ("down", 0, "Test outage") if s[0] in fake else check(*s[4:7]), SERVICES))

    out = []
    for (sid, name, group, desc, url, method, must), (status, ms, note) in zip(SERVICES, results):
        prev = old.get(sid, {})
        days = prev.get("days", {})
        ok, total, ms_sum = days.get(day, [0, 0, 0])
        days[day] = [ok + (status != "down"), total + 1, ms_sum + (ms if status != "down" else 0)]
        days = dict(sorted(days.items())[-KEEP_DAYS:])
        recent = (prev.get("recent", []) + [[stamp, ms, status]])[-KEEP_RECENT:]
        changed = prev.get("status") != status
        since = stamp if changed or "since" not in prev else prev["since"]

        # incidents: open one when a service leaves "up", close it when it's back
        open_inc = next((i for i in incidents if i["service"] == sid and not i.get("end")), None)
        if status != "up" and not open_inc:
            incidents.append({"service": sid, "name": name, "status": status, "start": stamp, "note": note})
        elif status != "up" and open_inc and status == "down":
            open_inc["status"] = "down"
        elif status == "up" and open_inc:
            open_inc["end"] = stamp

        out.append({"id": sid, "name": name, "group": group, "description": desc,
                    "status": status, "ms": ms, "note": note, "since": since,
                    "days": days, "recent": recent})
        print(f"{status:9} {ms:6} ms  {name}  ({note})")

    data = {"updated": stamp, "interval_minutes": INTERVAL_MIN, "services": out, "incidents": incidents[-60:]}
    os.makedirs(os.path.dirname(DATA), exist_ok=True)
    with open(DATA + ".tmp", "w") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(DATA + ".tmp", DATA)
    return data


if __name__ == "__main__":
    main()
