"""Exercise the four constrained services over the CI loopback proxy."""

import json
import math
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4


API = "http://127.0.0.1:18080"
WEB = "http://localhost:18080"
compose = sys.argv[1:]


def fetch(url, *, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request(url, json.dumps(body).encode() if body is not None else None, headers), timeout=10) as reply:
        return reply.status, reply.read()


def status(url, expected, **kwargs):
    try:
        code, body = fetch(url, **kwargs)
    except HTTPError as error:
        code, body = error.code, error.read()
    if code != expected:
        raise RuntimeError(f"Unexpected HTTP {code}, expected {expected}, for {url}")
    return body


for _ in range(45):
    try:
        body = status(WEB + "/properties", 200)
        if b"Synthetic listing" in body:
            break
    except (OSError, RuntimeError, URLError):
        pass
    time.sleep(1)
else:
    raise RuntimeError("Public web never rendered the seeded listings")

assert b"Delete your LEIA Customer account" in status(WEB + "/account-deletion", 200)
status(API + "/agent/", 200)
status(API + "/studio/", 404)
status(API + "/staff/marketing/jobs", 404)
listing = UUID(int=100)
status(API + f"/properties/{listing}/enquiries", 503, body={})
detail = status(WEB + f"/properties/{listing}", 200)
assert b"Synthetic listing" in detail
assert b"Book a Consultation" not in detail and b'id="consultation"' not in detail
token = json.loads(status(API + "/auth/native/login", 200, body={
    "email": "benchmark@example.com", "password": "synthetic-ci-password",
}))["access_token"]
status(API + "/auth/me", 200, token=token)
conversations = [json.loads(status(API + "/conversations", 201, body={}, token=token))["id"]
                 for _ in range(8)]

samples = defaultdict(list)
errors = []


def request(index):
    item = index % 24
    routes = [("web", WEB + "/properties"), ("api", API + "/properties"),
              ("media", API + f"/property-media/{UUID(int=1000 + item * 10 + 3)}"),
              ("detail", WEB + f"/properties/{UUID(int=100 + item)}"),
              ("api", API + "/properties?location=Madhurawada")]
    kind, url = routes[index % len(routes)]
    started = time.monotonic()
    try:
        if index % 40 == 0:
            kind = "chat"
            result = json.loads(status(API + "/chat", 200, token=token, body={
                "message": "Show me 3 bhk flats in Madhurawada under 60 lakh",
                "conversation_id": conversations[index // 40],
            }))
            if not result.get("properties"):
                raise RuntimeError("Deterministic search did not return the synthetic listings")
            return kind, 1000 * (time.monotonic() - started), None
        body = status(url, 200)
        if kind == "media" and len(body) < 500_000:
            raise RuntimeError("Panorama body is unexpectedly small")
        if kind in {"web", "detail"} and b"Synthetic listing" not in body:
            raise RuntimeError("Expected synthetic listing content")
        return kind, 1000 * (time.monotonic() - started), None
    except (OSError, RuntimeError) as error:
        return kind, 0, str(error)


offset = 0
for rate, seconds in ((5, 25), (12, 15)):
    with ThreadPoolExecutor(max_workers=12) as pool:
        pending = []
        started = time.monotonic()
        for index in range(rate * seconds):
            time.sleep(max(0, started + index / rate - time.monotonic()))
            pending.append(pool.submit(request, offset + index))
        for completed in pending:
            kind, elapsed, error = completed.result()
            if error:
                errors.append(error)
            else:
                samples[kind].append(elapsed)
    offset += rate * seconds

limits = {"edge": 96, "web": 448, "api": 512, "db": 384}
memory = {}
for service, limit in limits.items():
    command = [*compose, "exec", "-T", service, "sh", "-c",
               "cat /sys/fs/cgroup/memory.peak; grep '^oom_kill ' /sys/fs/cgroup/memory.events"]
    peak, oom = subprocess.check_output(command, text=True).splitlines()
    memory[service] = {"peak_mib": round(int(peak) / 2**20, 1), "limit_mib": limit, "oom_kills": int(oom.split()[1])}

percentiles = {route: round(sorted(times)[math.ceil(.95 * len(times)) - 1], 1) for route, times in samples.items()}
print(json.dumps({"requests": sum(map(len, samples.values())), "errors": len(errors), "p95_ms": percentiles,
                  "container_memory": memory, "first_errors": errors[:5]}, indent=2))
if errors or len(percentiles) != 5 or max(percentiles.values()) > 1500 or any(
    item["oom_kills"] or item["peak_mib"] > item["limit_mib"] * .9 for item in memory.values()
):
    raise SystemExit("Candidate failed the pilot benchmark limits")

request_id = str(uuid4())
payload = {"email": "retire@example.com", "password": "synthetic-ci-password", "request_id": request_id, "confirmed": True}
status(API + "/auth/account-deletion", 204, body=payload)
status(API + "/auth/account-deletion", 204, body=payload)
status(API + "/auth/native/login", 401, body={"email": payload["email"], "password": payload["password"]})
print("Runtime database role verified: deletion, replay, and revoked credentials")
