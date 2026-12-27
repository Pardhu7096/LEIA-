#!/usr/bin/env bash
# Run from a fresh clone. No port publishing, live reload, or production file edits.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
root=$PWD
prod=$HOME/leia-production
edge=leia-production-edge-1
sudo docker exec leia-production-api-1 python -c '
import os, sys
origins = os.getenv("LEIA_AUTH_ORIGINS","").split(",")
if "https://leiahomes.in" not in [s.strip() for s in origins] or os.getenv("COOKIE_SECURE","").lower() != "true":
    sys.exit("Verify web origin and secure cookie settings before staging.")
print("API origin and secure cookies OK")
'
temp=$(mktemp -d)
trap 'rm -f "$temp/web.env" "$temp/Caddyfile.accounts" "$temp/Caddyfile.privacy-final"; rmdir "$temp"' EXIT
cp "$prod/Caddyfile.privacy-final" "$temp/"
(cd "$temp" && python3 "$root/deploy/lightsail/prepare-web-accounts.py")
sudo docker exec -i "$edge" caddy validate --config - --adapter caddyfile < "$temp/Caddyfile.accounts"
sudo docker exec leia-web-dec31-test node -e '
for (const key of ["LEIA_API_ORIGIN","LEIA_INTERNAL_API_ORIGIN","LEIA_WEB_PUBLIC_SEARCH","LEIA_PUBLIC_CONTACT_PHONE","LEIA_PRIVACY_CONTACT","LEIA_PUBLIC_CONSULTATIONS_ENABLED"]) {
  const value=process.env[key];
  if (!value || /[\r\n]/.test(value)) throw Error("Check "+key);
  console.log(key+"="+value);
}' > "$temp/web.env"
sudo docker build -f deploy/lightsail/web.Dockerfile -t leia-web:accounts .
sudo docker run -d --name leia-web-accounts --network leia-production_ingress --memory=448m --env-file "$temp/web.env" leia-web:accounts
for attempt in {1..20}; do
  if sudo docker exec "$edge" wget -qO /dev/null http://leia-web-accounts:3000/sign-in; then break; fi
  sleep 1
done
for path in / /sign-in /sign-up /profile /properties /account-deletion; do
  sudo docker exec "$edge" wget -qO /dev/null "http://leia-web-accounts:3000$path"
  echo "$path OK"
done
cmp "$temp/Caddyfile.privacy-final" "$prod/Caddyfile.privacy-final"
(set -C; cat "$temp/Caddyfile.accounts" > "$prod/Caddyfile.accounts")
echo "Accounts staged. Public website unchanged."
