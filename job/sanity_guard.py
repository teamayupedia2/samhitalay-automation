"""Imported by every job: names each Sanity request (tag) and stops a scheduled job at its request limit.
Only the metered api.sanity.io counts. Change a limit with the SANITY_MAX_REQUESTS setting (0 = no limit)."""
import atexit
import os
import sys
from pathlib import Path

import requests

JOB = Path(sys.argv[0]).stem or "python"
LIMITS = {"teeka_daily": 300, "sanity_ai_daily": 500, "translate_daily": 500, "enrich_daily": 500}
LIMIT = int(os.environ.get("SANITY_MAX_REQUESTS") or LIMITS.get(JOB, 0))
count = 0
_send = requests.Session.request


def _request(self, method, url, *args, **kwargs):
    global count
    if ".sanity.io/" in str(url) and ("/data/query/" in str(url) or "/data/mutate/" in str(url)):
        if ".api.sanity.io/" in str(url):
            if LIMIT and count >= LIMIT:
                print(f"Stopping: {JOB} reached its limit of {LIMIT} Sanity requests. The next run continues.", file=sys.stderr)
                raise SystemExit(0)
            count += 1
        url = f"{url}{'&' if '?' in str(url) else '?'}tag=samhitalay.{JOB}"
    return _send(self, method, url, *args, **kwargs)


requests.Session.request = _request
atexit.register(lambda: count and print(f"Sanity API requests by {JOB}: {count}", file=sys.stderr))
