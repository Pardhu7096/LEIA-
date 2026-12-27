"""The production Compose file must let the website's visitors reach the API (audit finding C1).

Reads the real deploy/lightsail/compose.yaml, fills in production-like hostnames, starts the API with
the resulting settings in a clean process and sends browser-style requests. No database needed.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
COMPOSE = BACKEND.parent / "deploy" / "lightsail" / "compose.yaml"
HOSTS = {"LEIA_WEB_HOST": "homes.example", "LEIA_API_HOST": "api.homes.example",
         "LEIA_API_ORIGIN": "https://api.homes.example"}
WEB, API = "https://homes.example", "https://api.homes.example"

PROBE = """
import json, sys
import dotenv
dotenv.load_dotenv = lambda *a, **k: False
import main
from fastapi.testclient import TestClient
http, out = TestClient(main.app), {}
for origin in json.loads(sys.argv[1]):
    ask = {"Origin": origin, "Access-Control-Request-Method": "POST",
           "Access-Control-Request-Headers": "content-type,authorization,x-leia-csrf"}
    out[origin] = {path: http.options(path, headers=ask).headers.get("access-control-allow-origin")
                   for path in ("/guest-search", "/chat", "/conversations", "/auth/login", "/auth/register")}
    # 401 = origin accepted, no session cookie; 403 = origin refused.
    reply = http.post("/auth/refresh", headers={"Origin": origin, "X-LEIA-CSRF": "1"})
    out[origin]["session"] = [reply.status_code, reply.headers.get("access-control-allow-credentials")]
print(json.dumps(out))
"""


def compose_value(name):
    section = COMPOSE.read_text(encoding="utf-8").split("\n  api:\n")[1].split("\n  db:\n")[0]
    match = re.search(rf"^      {name}: (.+)$", section, re.M)
    assert match, f"compose.yaml does not give the API {name}"
    return re.sub(r"\$\{(\w+)[^}]*\}", lambda variable: HOSTS[variable[1]], match[1])


def test_compose_trusts_exactly_the_two_configured_domains():
    assert compose_value("LEIA_WEB_ORIGIN") == WEB
    assert compose_value("LEIA_AUTH_ORIGINS").split(",") == [API, WEB]


def probe(*origins, **changes):
    env = {key: value for key, value in os.environ.items() if not key.startswith(("LEIA_", "DATABASE_"))}
    env |= {"LEIA_WEB_ORIGIN": compose_value("LEIA_WEB_ORIGIN"), "JWT_SECRET": "x" * 40, "GROQ_API_KEY": "unused",
            "LEIA_AUTH_ORIGINS": compose_value("LEIA_AUTH_ORIGINS"), "COOKIE_SECURE": "true", **changes}
    return subprocess.run([sys.executable, "-c", PROBE, json.dumps(origins)], cwd=BACKEND, env=env,
                          capture_output=True, text=True, timeout=60)


def test_website_visitors_can_search_and_sign_in_and_strangers_cannot():
    strangers = ["https://evil.example", "http://homes.example", "https://homes.example.evil.example",
                 "https://www.homes.example", "null"]
    result = probe(WEB, *strangers)
    assert result.returncode == 0, result.stderr[-800:]
    replies = json.loads(result.stdout.splitlines()[-1])
    website = replies[WEB]
    assert website.pop("session") == [401, "true"]
    assert set(website.values()) == {WEB}
    for origin in strangers:
        refused = replies[origin]
        assert refused.pop("session")[0] == 403, origin
        assert set(refused.values()) == {None}, origin


@pytest.mark.parametrize("bad", ["https://homes.example/", "http://homes.example", "*"])
def test_a_malformed_website_origin_stops_startup(bad):
    result = probe(WEB, LEIA_WEB_ORIGIN=bad, LEIA_AUTH_ORIGINS=f"{API},{bad}")
    assert result.returncode != 0 and "LEIA_WEB_ORIGIN" in result.stderr
