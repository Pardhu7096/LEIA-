"""Release acceptance: the website's origin is trusted, and concurrent uploads fit the API's memory limit.

Usage: python check_uploads.py docker compose   (synthetic CI stack only; runs after seed_benchmark.py)
"""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

API, WEB = "http://127.0.0.1:18080", "http://localhost:18080"
compose = sys.argv[1:]


def call(url, *, method="GET", body=None, **headers):
    try:
        with urlopen(Request(url, body, {k.replace("_", "-"): v for k, v in headers.items()}, method=method),
                     timeout=90) as reply:
            return reply.status, reply.headers, reply.read()
    except HTTPError as error:
        return error.code, error.headers, error.read()


def inside(service, *command, stdin=None):
    return subprocess.run([*compose, "exec", "-T", service, *command], input=stdin, check=True,
                          capture_output=True).stdout


def api_state():
    container = subprocess.check_output([*compose, "ps", "-q", "api"], text=True).strip()
    started = subprocess.check_output(["docker", "inspect", "-f", "{{.State.StartedAt}} {{.RestartCount}}", container],
                                      text=True).strip()
    # The API process's own highest memory use, and kernel kills (cgroup v2, then v1).
    peak, events = inside("api", "sh", "-c", "grep VmHWM /proc/1/status; cd /sys/fs/cgroup; "
                          "cat memory.events memory/memory.oom_control 2>/dev/null | grep '^oom_kill '").decode().splitlines()
    return started, int(events.split()[1]), int(peak.split()[1]) // 1024


# A visitor's browser asks permission first; without it Ask LEIA fails for everyone.
for origin, allowed in ((WEB, WEB), ("https://stranger.example", None)):
    _, headers, _ = call(API + "/guest-search", method="OPTIONS", Origin=origin,
                         Access_Control_Request_Method="POST", Access_Control_Request_Headers="content-type")
    assert headers.get("access-control-allow-origin") == allowed, (origin, dict(headers))
code, headers, _ = call(API + "/guest-search", method="POST", body=b'{"message":"3 BHK in Madhurawada"}',
                        Origin=WEB, Content_Type="application/json")
assert code == 200 and headers.get("access-control-allow-origin") == WEB
print("Website origin accepted, stranger refused")

# Synthetic staff account, created with the API image's own password hasher.
password = uuid4().hex
hashed = inside("api", "python", "-c", "import sys; from pwdlib import PasswordHash; "
                "print(PasswordHash.recommended().hash(sys.stdin.read()))", stdin=password.encode()).decode().strip()
inside("db", "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "leia", stdin=(
    "INSERT INTO public.users (name, email, password_hash, role) VALUES "
    f"('Synthetic uploader', 'uploader@example.com', '{hashed}', 'agent');").encode())
_, _, reply = call(API + "/auth/staff/login", method="POST", Content_Type="application/json",
                   body=json.dumps({"email": "uploader@example.com", "password": password}).encode())
auth = "Bearer " + json.loads(reply)["access_token"]


def picture(width, height, fmt):
    return inside("api", "python", "-c", f"""
import sys; from io import BytesIO; from PIL import Image
image = Image.effect_noise(({width} // 8, {height} // 8), 50).resize(({width}, {height})).convert('RGB')
out = BytesIO(); image.save(out, '{fmt}', quality=80, method=0); sys.stdout.buffer.write(out.getvalue())""")


drafts = []
for number in range(4):
    code, _, reply = call(API + "/staff/properties", method="POST", Authorization=auth, Content_Type="application/json",
                          body=json.dumps({"title": f"Upload check {number}", "property_type": "flat"}).encode())
    assert code == 201, reply
    drafts.append(json.loads(reply))

before = api_state()
cases = [("8192x4096 JPEG panorama", picture(8192, 4096, "JPEG"), "PUT", "panoramas/Hall%20%2F%20Living%20room"),
         ("5760x2880 WebP panorama", picture(5760, 2880, "WEBP"), "PUT", "panoramas/Kitchen"),
         ("4000x3000 JPEG photo", picture(4000, 3000, "JPEG"), "POST", "gallery")]
for name, data, method, path in cases:
    def upload(draft):
        extra = "&room=Hall" if path == "gallery" else ""
        code, _, reply = call(f"{API}/staff/properties/{draft['id']}/{path}?version={draft['version']}{extra}",
                              method=method, body=data, Authorization=auth, Content_Type="application/octet-stream")
        if code in (200, 201):
            draft["version"] = json.loads(reply)["version"]
        return code
    with ThreadPoolExecutor(5) as pool:
        web = pool.submit(call, WEB + "/properties")
        codes = list(pool.map(upload, drafts))
    assert all(code in (200, 201) for code in codes), (name, codes)
    assert web.result()[0] == 200, "The website failed during uploads"
    print(f"{name}: four at once -> {codes}")
after = api_state()
print(f"API memory peak {after[2]} MiB of 512, OOM kills {after[1]}")
assert after[0] == before[0], f"The API restarted: {before[0]} -> {after[0]}"
assert after[1] == before[1] == 0 and after[2] < 480
