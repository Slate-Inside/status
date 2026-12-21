#!/usr/bin/env python3
"""Live checker: runs check.py every 30 seconds on the SlateOS server and
publishes the result as https://dl.slateinside.com/status/live.js, which the
status page loads first. If this machine is off, the page falls back to the
5-minute checks GitHub runs (data/status.json in this repo), so it never goes
dark.

Keys come from the environment (R2_ACCOUNT_ID, R2_ACCESS_KEY_ID,
R2_SECRET_ACCESS_KEY, R2_BUCKET); see slateos-status-live.service."""
import datetime
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get("STATUS_STATE_DIR", "/var/lib/slate-status")
os.environ.setdefault("STATUS_DATA", os.path.join(STATE, "status.json"))
os.environ.setdefault("STATUS_FAKE_OUTAGE_FILE", os.path.join(STATE, "fake-outage"))
os.environ.setdefault("STATUS_INTERVAL_MINUTES", "0.5")
os.environ.setdefault("STATUS_KEEP_RECENT", "288")
sys.path.insert(0, HERE)
import check  # noqa: E402

EVERY = 30
OBJECT = "status/live.js"


def put(body: bytes):
    acc, key, secret, bucket = (os.environ[k] for k in
                                ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"))
    host = f"{acc}.r2.cloudflarestorage.com"
    now = datetime.datetime.now(datetime.timezone.utc)
    amz, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    payload = hashlib.sha256(body).hexdigest()
    headers = {"cache-control": "no-store, max-age=0", "content-type": "text/javascript; charset=utf-8",
               "host": host, "x-amz-content-sha256": payload, "x-amz-date": amz}
    names = sorted(headers)
    canonical = "\n".join(["PUT", f"/{bucket}/{OBJECT}", "",
                           "".join(f"{h}:{headers[h]}\n" for h in names), ";".join(names), payload])
    scope = f"{day}/auto/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = ("AWS4" + secret).encode()
    for part in (day, "auto", "s3", "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = (f"AWS4-HMAC-SHA256 Credential={key}/{scope}, "
                                f"SignedHeaders={';'.join(names)}, Signature={sig}")
    req = urllib.request.Request(f"https://{host}/{bucket}/{OBJECT}", data=body, method="PUT",
                                 headers={h: v for h, v in headers.items() if h != "host"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def seed():
    """Start from GitHub's history so the bars don't reset."""
    if os.path.exists(os.environ["STATUS_DATA"]):
        return
    os.makedirs(STATE, exist_ok=True)
    try:
        with urllib.request.urlopen("https://status.slateinside.com/data/status.json", timeout=20) as r:
            with open(os.environ["STATUS_DATA"], "wb") as f:
                f.write(r.read())
    except Exception as e:
        print("no history to start from:", e)


def main():
    seed()
    while True:
        t0 = time.monotonic()
        try:
            data = check.run()
            js = "window.SLATE_STATUS=" + json.dumps(data, separators=(",", ":")) + ";"
            put(js.encode())
        except Exception as e:  # keep going; the page falls back to GitHub
            print("check/upload failed:", e, flush=True)
        time.sleep(max(1, EVERY - (time.monotonic() - t0)))


if __name__ == "__main__":
    main()
