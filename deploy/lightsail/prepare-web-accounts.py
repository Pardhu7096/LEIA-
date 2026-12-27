"""Generate a separate Caddy candidate from the live December configuration."""
from pathlib import Path

live = Path("Caddyfile.privacy-final").read_text()
web, boundary, api = live.partition("\napi.leiahomes.in {")
marker = "    @website {"
old = "reverse_proxy leia-web-dec31-test:3000"
if not boundary or web.count(marker) != 1 or web.count(old) != 3:
    raise SystemExit("Unexpected December routing. Review the web routes before staging.")

routes = """    @accountPages {
        method GET HEAD
        path /sign-in /sign-in/ /sign-up /sign-up/ /profile /profile/
    }
    handle @accountPages {
        reverse_proxy leia-web-accounts:3000
    }

    @webSession {
        method POST
        host leiahomes.in
        path /auth/register /auth/login /auth/refresh /auth/logout
        header Origin https://leiahomes.in
        header X-LEIA-CSRF 1
    }
    handle @webSession {
        header Cache-Control "no-store"
        reverse_proxy api:8000
    }

    @webProfile {
        method GET
        host leiahomes.in
        path /auth/me
        header X-LEIA-CSRF 1
    }
    handle @webProfile {
        header Cache-Control "no-store"
        reverse_proxy api:8000
    }

"""
web = web.replace(old, "reverse_proxy leia-web-accounts:3000")
web = web.replace(marker, routes + marker)
with Path("Caddyfile.accounts").open("x") as output:
    output.write(web + boundary + api)
