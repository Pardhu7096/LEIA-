# LEIA Phase 3 owner release runbook

Reviewed baseline `28a7d2d757a2ab12e3432e8f808c3ee5e32abc89` on `release/rc-2026-12-05-phase2`. Scope is release preparation and critical findings. The commands below are for separately approved execution. Keep Digital Studio disabled and public consultations held throughout the initial launch.

The final branch implements the two holds reviewed here. The historical findings and baseline tests below record Phase 3's starting point. For the live journal, IAM, recovery and acceptance use the [final deletion recovery procedure](./FINAL_DELETION_RECOVERY.md), which supersedes the periodic journal instructions.

## Release gates and evidence

| Gate | Status and evidence |
|---|---|
| Exact candidate checks | Independently accepted in Phase 2. [Regression](https://github.com/Pardhu7096/LEIA-/actions/runs/47562413940), [Android configuration](https://github.com/Pardhu7096/LEIA-/actions/runs/47562413838), [synthetic capacity and recovery](https://github.com/Pardhu7096/LEIA-/actions/runs/47562413876). Rerun on any subsequent release commit, including an Android version bump. |
| Account deletion | Reviewed source and migration plus accepted synthetic coverage. Release gate remains for the privacy inbox, the final public URL, and browser and physical-device acceptance. See the independent review below. |
| Backup recovery | **Release blocker.** The separate-host recovery evidence establishes replay of the supplied journal. There is no proof in the candidate that the archive covers every acknowledged deletion after loss of the primary. Require the fail-closed recovery control below and rehearse it before public release. |
| Public consultation hold | **Release blocker for public property-detail pages.** The page renders an interactive enquiry form while the Lightsail relay refuses submissions. Approve a narrow hold that suppresses the form and keeps the relay closed, or keep the affected pages private. |
| Real inventory and revenue handoff | Pending owner verification. Admit only individually approved listings with matched media, confirmed availability, and a tested call or staffed contact process. The Customer app has an existing tap-to-call path in `frontend/src/components/ContactLEIA.tsx`. Confirm routing, ownership and response before publishing. |
| Hosting and Android distribution | Pending owner approval and environment acceptance. Keep the current Render preview private. Sign and distribute only in the approved channels after the package, version, signer, device and policy gates. |

## 1. Budget and hosting approval

Use one Mumbai `ap-south-1` Lightsail Linux public-IPv4 2 GB bundle, 2 vCPU, with one attached static IPv4. The listed $12/month is about ₹1,117 at ₹93.0431 per USD. With illustrative 18% tax and ₹500 reserved for off-site backup, domain, exchange-rate and usage variation, the working envelope is about **₹1,818/month**. ₹2,000 remains a hard owner budget. Confirm the actual checkout total, tax treatment, exchange rate, existing charges and backup pricing before purchase. Mumbai gets about 1.5 TB included transfer for this bundle. Keep paid AI, Studio workers, paid Maps, new paid previews, managed databases and load balancers out of the initial budget. The $24 public-IPv4 4 GB tier is about **₹2,233 before tax**. If the 2 GB host fails, hold public release until it passes with measured load reductions or an owner-approved budget revision. [Lightsail pricing](https://aws.amazon.com/lightsail/pricing/) · [Regional transfer](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-faq-data-transfer-allowance.html) · [RBI](https://www.rbi.org.in/home.aspx) · [R2 pricing](https://developers.cloudflare.com/r2/pricing/)

Nominal Compose ceilings are Caddy 96 MiB, Next.js 448 MiB, FastAPI 512 MiB, PostgreSQL 384 MiB, leaving 608 MiB before host overhead. The accepted synthetic run issued 305 requests with zero unexpected errors or OOM kills at 5 and 12 req/s. PostgreSQL peaked at about 242 MiB. On the real Mumbai host, run at least 15 minutes from India over TLS with 5 then 12 req/s mixes of browse, details, login, authenticated deterministic chat, Agent CRM and representative 360° reads. Include simultaneous backup and monitor CPU credits, disk, per-container memory and `MemAvailable`. Require p95 at or below 1.5 seconds, no unexpected responses, service peaks below 90% of their limits, at least 256 MiB `MemAvailable`, and no new swap-in, restart or OOM. Capture raw results and timestamps. Keep traffic restricted on failure. Study large media and upload time separately using consented representative files or synthetic versions. [Capacity workflow](https://github.com/Pardhu7096/LEIA-/actions/runs/47562413876)

## 2. Build, provision and cut over

1. Owner approves the app and API hostnames, exact SHA, AWS account/region, budget and operations owners. Use a clean AMD64 Linux build machine with pinned toolchain and the production public API origin, which is baked into the Agent web export. Confirm no existing DNS or instance collision. Record rollback image IDs and database compatibility. Archive exact source and build off the 2 GB host.

```bash
set -euo pipefail
: "${LEIA_APPROVED_SHA:?Set the full approved final release SHA}"
sha="$LEIA_APPROVED_SHA"
git cat-file -e "$sha^{commit}"
stage=$(mktemp -d)
mkdir "$stage/source" "$stage/handoff"
git archive --format=tar "$sha" > "$stage/handoff/leia-source.tar"
tar -xf "$stage/handoff/leia-source.tar" -C "$stage/source"
cd "$stage/source/deploy/lightsail"
# Set these to the approved public names and monitored addresses.
: "${LEIA_WEB_HOST:?}" "${LEIA_API_HOST:?}" "${LEIA_TLS_EMAIL:?}" "${LEIA_PRIVACY_CONTACT:?}"
export LEIA_RELEASE_SHA="$sha" LEIA_API_ORIGIN="https://$LEIA_API_HOST"
export LEIA_WEB_HOST LEIA_API_HOST LEIA_TLS_EMAIL LEIA_PRIVACY_CONTACT
# Compose requires nonempty placeholders for a build. These values are never deployed.
export LEIA_JWT_SECRET=build-only LEIA_POSTGRES_PASSWORD=build-only
export LEIA_RUNTIME_DATABASE_URL=build-only LEIA_OWNER_DATABASE_URL=build-only
export LEIA_DELETION_LEDGER_TABLE=build-only LEIA_DELETION_LEDGER_REGION=ap-south-1
export LEIA_DELETION_LEDGER_TABLE_ID=build-only LEIA_DELETION_LEDGER_STREAM=build-only
export LEIA_DELETION_LEDGER_KEY=build-only LEIA_LEDGER_CREDENTIALS_FILE=/dev/null
docker compose pull edge db
docker compose build --pull api web
docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}}' \
  caddy:2-alpine postgres:16-bookworm "leia-api:$sha" "leia-web:$sha" > "$stage/handoff/IMAGE-IDS"
docker image inspect --format '{{join .RepoTags " "}} {{json .RepoDigests}}' \
  caddy:2-alpine postgres:16-bookworm > "$stage/handoff/UPSTREAM-DIGESTS"
docker save -o "$stage/handoff/leia-images.tar" \
  caddy:2-alpine postgres:16-bookworm "leia-api:$sha" "leia-web:$sha"
cd "$stage/handoff"
sha256sum leia-source.tar leia-images.tar IMAGE-IDS UPSTREAM-DIGESTS > SHA256SUMS
```

Record resolved base-image digests from build provenance for the approval record. Require all four runtime images to be Linux AMD64. Deliver the manifest through an authenticated owner-controlled channel and transfer the archives over SSH with verified host key. For a revised SHA, repeat the build with the approved full SHA. Use the exact same approved SHA in the source, env file, loaded image tags and acceptance record. [Docker Compose migration command reference](https://docs.docker.com/reference/cli/docker/compose/run/)

2. After purchase approval, create the Mumbai Ubuntu 24.04 LTS AMD64 instance if available in the console, attach the static IPv4, and verify account and instance identity. Update the OS and install Docker Engine and Compose v2 from Docker's Ubuntu apt repository. Use a key-only SSH operator user restricted to approved source `/32` addresses. Give access to the Docker socket only to trusted operators. Require AWS root/IAM MFA and a billing alert visible to the owner. Set bounded Docker logs for new containers, for example JSON-file logs at 10 MB × 3, and monitor the SSD. [Docker installation](https://docs.docker.com/engine/install/ubuntu/) · [Static IP](https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-static-ip-addresses-in-amazon-lightsail.html)

3. Set separate DNS A records for the site and API to the approved static IPv4, initially with a short TTL such as 300 seconds. Remove or omit AAAA for the IPv4-only launch and record old records and TTL for rollback. Check CAA if issuance is restricted. In Lightsail allow TCP 22 only from approved operator CIDRs and TCP 443 only from approved acceptance clients until cutover. Allow public TCP 80 only for the ACME challenge and HTTPS redirect. Verify plain HTTP serves no application data. If the certificate cannot issue while 443 is restricted, stop and seek approval for a private issuance approach. Disable unused IPv6 ingress. Do not expose 3000, 8000, 5432 or Caddy admin 2019. Validate the cloud firewall and actual listeners separately, as Docker published ports can bypass Ubuntu host firewall rules. Keep the Render preview service and DNS separate. [Lightsail firewall](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-editing-firewall-rules.html) · [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)

4. On the approved host, verify the transferred manifest and images before installing the exact source. Use a stable Compose project name across releases to preserve named volumes. Create `/etc/leia/production.env` as root-owned mode `0600` using a private editor. Keep the deployment shell root-controlled. Disable Compose config and shell tracing in shared logs to avoid printing values. Keep the production env outside the source archive and enable only these launch settings.

| Setting | Approved production value |
|---|---|
| `LEIA_RELEASE_SHA` | Exact full approved SHA matching the loaded images. |
| `LEIA_WEB_HOST`, `LEIA_API_HOST`, `LEIA_API_ORIGIN` | Distinct plain hostnames for the first two. Exact `https://` API origin for the last. |
| `LEIA_TLS_EMAIL`, `LEIA_PRIVACY_CONTACT` | Monitored contacts, with privacy inbox access restricted to approved handlers. |
| `LEIA_JWT_SECRET`, `LEIA_POSTGRES_PASSWORD` | Separate high-entropy random values from the approved secret store. |
| `LEIA_OWNER_DATABASE_URL`, `LEIA_RUNTIME_DATABASE_URL` | `postgresql://postgres:<encoded-owner-password>@db:5432/leia` and `postgresql://leia_app:<encoded-runtime-password>@db:5432/leia`. Use a different high-entropy runtime password. |
| `LEIA_COOKIE_SECURE` | `true`. |
| Deletion ledger | Set the table, region, actual table ID, stream UUID, HMAC key and read-only runtime credential path per the [final recovery procedure](./FINAL_DELETION_RECOVERY.md). |
| Consultation and Studio | No relay secret or preview flag. Keep Compose paid AI and marketing disabled, no paid provider keys or workers, and the Caddy Studio/marketing deny routes. |

```bash
set -euo pipefail
: "${LEIA_HANDOFF_DIR:?Set directory holding the verified handoff}"
cd "$LEIA_HANDOFF_DIR"
sha256sum --check SHA256SUMS
: "${LEIA_APPROVED_SHA:?Set the full approved final release SHA}"
sha="$LEIA_APPROVED_SHA"
install -d -m 0750 /opt/leia/releases
mkdir "/opt/leia/releases/$sha"
tar -xf leia-source.tar -C "/opt/leia/releases/$sha"
docker load -i leia-images.tar
docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}}' \
  caddy:2-alpine postgres:16-bookworm "leia-api:$sha" "leia-web:$sha" | diff - IMAGE-IDS
cd "/opt/leia/releases/$sha/deploy/lightsail"
dc=(docker compose --project-name leia --env-file /etc/leia/production.env)
"${dc[@]}" config --quiet
"${dc[@]}" up -d --wait --no-build --pull never db
"${dc[@]}" exec db psql -X -v ON_ERROR_STOP=1 -U postgres -d leia
```

In the fresh database owner session verify `current_database()` is `leia` and confirm the session is on the approved private cluster. Run `CREATE ROLE leia_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;` once, then `\password leia_app` with the exact runtime credential. Exit with `\q`. For an existing database, stop and get separate migration approval with a backup and grant review. Keep the runtime role out of ownership and privileged memberships. The migration role is authorized for this one operation.

```bash
"${dc[@]}" run --rm --pull never migrate
"${dc[@]}" exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d leia \
  -c 'SELECT count(*) AS applied, max(name) AS newest FROM public.crm_schema_migrations;'
"${dc[@]}" exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d leia \
  -c "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolreplication FROM pg_roles WHERE rolname='leia_app';"
"${dc[@]}" up -d --no-build --pull never
"${dc[@]}" ps
docker stats --no-stream
```

5. Expect 21 applied migrations on a clean database, ending with `020_deletion_ledger.sql`. Compare grants to the tested role and check that the DB has no sample inventory or unexpected staff. From an approved client verify both proper TLS chains, canonical host/redirect behavior, HSTS, `/health`, `/properties`, `/agent/`, the public deletion route `/account-deletion`, and that Studio and marketing deny paths return 404. Check unauthenticated CRM access, Customer/Agent/Admin role boundaries, real upload/download and publication state, separate browser deletion and a dry-run privacy inbox ticket. Use disposable synthetic identities on the approved restricted environment. Avoid creating fixtures in live production without specific approval.

6. Run the capacity and recovery gates below. Use minimal external probes for site and API availability, a DB-backed browse probe, certificate expiry, 5xx, p95, low memory/disk, restarts, CPU credits and archive age. Alert on three failed probes, 5xx above 1% over five minutes, sustained p95 over 1.5 seconds, less than 256 MiB freeable memory, any OOM/restart, disk above 80%, a failed upload, journal older than 20 minutes or full dump older than 26 hours. Prove alerts reach a named primary and backup. Keep bodies, credentials, deletion receipts and client identifiers out of logs and alerts. Open public 443 only after the owner signs the evidence and consultation/Studio holds. Watch the first release and revert ingress on any privacy or visibility failure.

7. For rollback close public ingress first. Preserve the current DB and volumes and prefer the last approved, migration-compatible image pair. Rebuild or reload from approved artifacts with the stable project name. For a rollback to pre-Phase 2 hold deletion routes, revoke refresh sessions and rotate JWT before clients can reconnect, since older auth lacks the tombstone filter. Verify old credentials and tokens fail and that public inventory, public contact and Studio deny behavior still match. Hold or revert DNS only with owner approval. A restore uses an offline cluster and the deletion coverage gate below.

Phase 2 observed the existing [Render web preview](https://leia-web-preview.onrender.com/) at `401` with `noindex`. A fresh Phase 3 request could not connect from the audit environment. Before cutover, the owner should compare the authenticated dashboard deployment SHA to `818727d`, verify the preview protection and visually test a property detail. Record a credential-free result. A private preview cannot serve as the Play public account-deletion URL.

## 3. Historical deletion and recovery findings at the baseline

**Account deletion.** The API verifies the current password for a Customer, locks the account row, applies persistent request limits, and atomically writes the deletion receipt and erases or anonymizes associated records. Receipt reuse is scoped to a high-entropy request identifier and bounded to 24 hours. The database procedure is migration-owned and runtime execution is granted narrowly. Access requires an active user and refresh sessions are removed. Review evidence lives in `backend/account_deletion.py`, `backend/migrations/019_customer_account_deletion.sql`, the auth/session modules and `web/src/app/account-deletion`. No critical authorization bypass was identified within this source review and accepted synthetic scope. Physical clients, the public link and actual mailbox handling still require acceptance. Retain minimal deletion audit data for the configured nightly purge threshold of 29 days and explain the resulting retention window and backup handling in the privacy notice.

**Critical recovery gap.** `backend/account_deletion.py` acknowledges immediately after the database transaction. `deploy/lightsail/backup.sh` exports a point-in-time off-site journal every 15 minutes. `backend/replay_customer_deletions.py` checks the database name and supplied records. A Phase 3 offline check with a stub connection confirmed that an empty journal returns zero for `leia_restore` and another database name is rejected. If the primary is lost after an acknowledged deletion and before the next archive, the latest available journal can be valid yet incomplete. Restoring an older dump under those conditions can bring deleted Customer records back into active service. The Phase 2 rehearsal of one replay followed by zero proves idempotency for the supplied archive, plus preservation of 24 unrelated synthetic properties. Completeness through the last acknowledged request still requires independent evidence.

**Archive integrity and custody.** The current `rclone --immutable` option and upload-time byte comparison provide client-side protections. They do not establish write-once storage or independently authenticated recovery provenance. Configure provider-enforced retention on the dump and journal prefixes, scope and test backup credentials against overwrite/delete on disposable objects, keep restore credentials and the age private key separate and offline, and verify a digest manifest anchored under access separate from the upload credential. Align minimum storage locks with the approved 14-day lifecycle and owner-approved privacy retention. Test key recovery with a second custodian and verify a restore requires both authenticated source metadata and decryption. [R2 bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/)

**Backup and restore acceptance procedure.** Confirm the budget for encrypted off-site storage and keep the age public recipient only on the host. Schedule full nightly and journal every 15 minutes. For the baseline script, which changes its working directory and invokes Compose itself, pin the same `COMPOSE_PROJECT_NAME=leia` and absolute `LEIA_BACKUP_ENV_FILE` in the restricted scheduler; set `LEIA_BACKUP_RECIPIENT`, `LEIA_BACKUP_REMOTE` and the approved `RCLONE_CONFIG`. Serialize scheduled runs with a common `flock` and alert on timeout instead of silently dropping backups. The full run also exports a journal and purges due audit rows. Execute and verify both modes on approved synthetic infrastructure first. Example scheduler invocations after loading the restricted environment are `flock -w 60 /run/lock/leia-backup.lock bash /opt/leia/releases/<sha>/deploy/lightsail/backup.sh full` and the same invocation with `journal`. Capture exit statuses and verify freshness independently.

1. Hold all old and restored ingress. Record the incident window and establish independent evidence that the chosen journals cover every acknowledged erasure after the dump through the last primary commit. If the original database is readable, freeze writes, authenticate its identity and export the final journal before replay. Otherwise require a separately durable and independently witnessed deletion record, or keep service offline while coverage is reconstructed. An empty journal requires the same evidence. Before opening public service approve and rehearse a fail-closed coverage gate with a missing-final-journal case. State who may authorize recovery. A fixed four-hour RTO cannot supersede this gate.
2. Use a separate offline PostgreSQL 16 cluster called `leia_restore`, no app, no published database port, and a verified isolated network. Confirm server and cluster identity as well as the DB name. Create the required roles and restore the checked dump with `pg_restore --exit-on-error`. Apply approved missing migrations offline. Verify ciphertext digests against trusted metadata, fully decrypt and check exit status into operator-only encrypted temporary storage before starting database replay. This prevents a failed or truncated decrypt from being mistaken for a complete input stream. Dispose of plaintext under the approved retention procedure.
3. Point the owner connection exclusively at the offline cluster. Run `python -m replay_customer_deletions < verified-deletions.jsonl` from the corresponding candidate backend in that isolated environment. Require expected reconciliation counts and a second replay of zero, check against the authoritative coverage evidence, and abort on role or audit conflicts. Run synthetic negative drills for missing and corrupted input. Compare unaffected properties, users, migration ledger, relevant grants and media before promotion. Use fresh secrets, invalidate all restored refresh sessions and rotate JWT. Verify erased identities still cannot authenticate and that authorized test identities and listings work before the owner reopens traffic. Target 24-hour ordinary data RPO and a measured 4-hour RTO when deletion coverage is established.

**Public consultation hold.** `web/src/components/property-detail.tsx` still renders the booking button and enquiry form, while `web/src/lib/consultation-action.ts` calls `web/src/lib/enquiry-relay.ts`, which rejects unconfigured and unsupported ingress. A visitor can enter personal data and receive a failed submission. Keep the relay unset and affected property pages private until the owner approves a narrowly scoped suppression of both controls and it passes regression. Test the hold with synthetic data and preserve the existing customer tap-to-call path if the owner verifies the destination. Keep consultations disabled for this release.

## 4. Privacy inbox and Google Play

1. Owner designates a monitored inbox and named primary/backup with MFA and restricted access. Test external receipt, replies and escalation from a separate mailbox with a disposable request. Log case identifier, verification method, due date and outcome, with minimal access and no raw credentials. Agree an internal acknowledgment SLA, escalation path and the signed retention schedule before public traffic.
2. Use the in-app Customer Profile delete path and the direct public `https://<web-host>/account-deletion` path. The browser must be able to initiate deletion without the app; verify HTTPS, mobile usability and verified completion. For lost access and separately submitted enquiries, verify using an already recorded channel or established account-recovery evidence. Never ask for a password, and never infer ownership from an unverified asserted email. Escalate inconclusive verification. Do not delete listing information or historic records merely because a similarly named user asks. Record lawful grounds and expiry for any retained linked data in the approved notice.
3. Owner reviews actual data inventory against permissions, network calls, SDKs, server storage, contact features, precise location use, deletion and backups. Publish the approved privacy policy at an accessible stable HTTPS URL with owner identity and contact. Complete Play Console **App content** privacy policy, **Data safety** and the account-deletion URL, plus reviewer **App access** with a disposable working customer account and navigation instructions. Check content rating, ads, target audiences and production-access requirements in the actual Console. Confirm target API 36 and 16 KB compatibility against current Console acceptance. If Google classifies the account as a newly created personal account requiring the production-access test, budget for the required 12 opted-in testers for 14 consecutive days and the approval lead time. Owner explicitly approves test-track upload and later Play submission as separate actions. [Account deletion](https://support.google.com/googleplay/android-developer/answer/13327111) · [Data safety](https://support.google.com/googleplay/android-developer/answer/10787469) · [App content and access](https://support.google.com/googleplay/android-developer/answer/9859455) · [Target API](https://support.google.com/googleplay/android-developer/answer/11926878) · [Personal account testing](https://support.google.com/googleplay/android-developer/answer/14151465) · [16 KB](https://developer.android.com/guide/practices/page-sizes)

## 5. Real-property onboarding for the owner's brother

1. Owner verifies his separate named account and approves provisioning with the Agent role only, using the established controlled role process and verifying the exact account ID and resulting role. Owner retains Admin publication authority. Test Agent access on restricted staging. Keep credentials separate and prospective owner contact details in the approved private record.
2. Collect evidence of owner or authorized representative permission, current availability, accurate category, locality, area and units, price and charges, facilities and verified RERA details where applicable. If material facts or rights are uncertain, hold the draft. Record a private contact, next availability check and consent reference. Omit personal identifiers, precise private locations, family photos, documents and private phone numbers from public media and text unless explicitly approved for publication.
3. Make a draft in Agent CRM. Upload a matched real cover photo, individual room images and the approved 2:1 equirectangular panoramas. Compare each file and label on the intended listing. Verify correct cover, bathrooms and room labels, each room tour and the Whole Home control on Android and desktop. Confirm orientation, failed-loader behavior and unusable-image fallback. Keep draft and unavailable records absent from public browse. Stage any legacy media corrections separately. The Phase 1/2 staging evidence flags Sri Venkateswara Nilayam for cover, bathroom and panorama review. Preserve existing records and avoid bulk-copying staging or demo inventory.
4. Owner approves a record of listing ID, availability timestamp, photos and status before using the existing publish control. Verify the public detail and keep a contact owner and last availability confirmation. Test the existing Customer tap-to-call link with the intended operator and verify that inquiries can be handled by the agreed call process with consultations held. Record outcomes with minimal personal data. For sold, withdrawn or unavailable inventory use the existing status controls and verify it disappears from public browse or is clearly unavailable as intended. Reopen only after availability and approval are confirmed again. The owner approves each live onboarding action.

## 6. Signed Android release

The baseline retains `versionCode 4` in `frontend/app.json` and `agent-app/app.json`. Preserve all vc4 baselines, keys, symbol files and hashes. Check the maximum version code across Play tracks for `com.leiarealestate.customer`, EAS history, device installs and previous artifacts for both packages. Approve a strictly greater code per app, using 5 only if 4 is still the maximum. Record the isolated version-bump commit and rerun exact-SHA CI. Follow the actual toolchain pins in `scripts/android/toolchain.json`. `docs/android/BUILD.md` has historical version notes, so use the tracked app manifests and Console inventory as the version sources.

On the authorized private Windows signing machine, input the approved full SHA, exact publication origin, existing key paths and aliases. Use a new private output root. Verify the Customer **upload** certificate against Play Console separately from the **app signing** certificate, and the Agent release certificate against the installed baseline. Compare SHA-256 without colons to `c1f7bfc158740aaca69492234ffa099003fce466f53d706129e7aefb0847ef14` (Customer upload) and `c62878de2733bd30035721109a6caa8d267724c2382d963afaec235e299a760a` (Agent). Run the wrapper dry runs before removing `-DryRun`. Passwords are interactive only. Stop on any nonzero tool exit or mismatch.

```powershell
$ErrorActionPreference = 'Stop'
$baseline = '28a7d2d757a2ab12e3432e8f808c3ee5e32abc89'
$sha = Read-Host 'Approved Android release SHA'
$origin = Read-Host 'Approved HTTPS API origin'
$out = Read-Host 'New private release output root'
$customerKey = Read-Host 'Existing Customer upload keystore path'
$customerAlias = Read-Host 'Existing Customer key alias'
$agentKey = Read-Host 'Existing Agent release keystore path'
$agentAlias = Read-Host 'Existing Agent key alias'
if ($sha -notmatch '^[0-9a-f]{40}$' -or $origin -notmatch '^https://[a-z0-9.-]+$' -or (Test-Path -LiteralPath $out)) { throw 'Invalid release input or output already exists.' }
git merge-base --is-ancestor $baseline $sha
if ($LASTEXITCODE -ne 0) { throw 'Release is not descended from the verified baseline.' }
if ((git rev-parse HEAD) -ne $sha -or (git status --porcelain)) { throw 'Use a clean signing checkout at the exact approved SHA.' }
python scripts/android/check_android_config.py
if ($LASTEXITCODE -ne 0) { throw 'Android configuration checks failed.' }
$repo = (Get-Location).Path
$common = @{ Commit = $sha; ApiUrl = $origin; OutputRoot = $out; RepoPath = $repo; Signing = 'release' }
$customer = @{ KeystorePath = $customerKey; KeyAlias = $customerAlias }
$agent = @{ KeystorePath = $agentKey; KeyAlias = $agentAlias }
.\scripts\android\build-customer.ps1 @common @customer -DryRun
.\scripts\android\build-agent.ps1 @common @agent -DryRun
# Execute only after signing approval and after both dry runs pass.
.\scripts\android\build-customer.ps1 @common @customer
.\scripts\android\build-agent.ps1 @common @agent
```

The wrappers produce signed APKs and an artifact manifest per app. From the new Customer manifest take `build.source_dir`. In that generated private copy only, inspect `android/app/build.gradle` and remove the release build type's debug signing assignment so the bundle generation yields an unsigned AAB. Leave the repository and verified APK untouched. Set Java/SDK/cache paths as pinned in `docs/android/BUILD.md`, export the same approved API origin, and run these commands in the same PowerShell session. Approve the exact new manifest and bundletool checksum before use.

```powershell
$manifestPath = Read-Host 'New Customer build-manifest.json path'
$manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
if ($manifest.source.commit -ne $sha -or $manifest.api_environment.url -ne $origin) { throw 'Customer manifest does not match the approved release.' }
$bundletool = Read-Host 'Checksum-verified bundletool JAR path'
$javaBin = Join-Path $env:JAVA_HOME 'bin'
$final = Join-Path (Split-Path -Parent $manifestPath) 'LEIA-Customer-release.aab'
if (Test-Path -LiteralPath $final) { throw 'AAB output already exists.' }
$previousOrigin = $env:EXPO_PUBLIC_API_URL
$env:EXPO_PUBLIC_API_URL = $origin
Push-Location (Join-Path $manifest.build.source_dir 'android')
try {
    & .\gradlew.bat ':app:bundleRelease' '--no-daemon' '--console=plain' '--max-workers=2' '-Pkotlin.compiler.execution.strategy=in-process' '-PreactNativeArchitectures=arm64-v8a'
    if ($LASTEXITCODE -ne 0) { throw 'Customer bundle creation failed.' }
    $unsigned = (Resolve-Path 'app/build/outputs/bundle/release/app-release.aab').Path
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::OpenRead($unsigned)
    try {
        if ($zip.Entries.FullName -match '^META-INF/(SIG-.*|[^/]+\.(SF|RSA|DSA|EC))$') { throw 'Unexpected existing bundle signature.' }
    } finally { $zip.Dispose() }
    & (Join-Path $javaBin 'jarsigner.exe') -keystore $customerKey -signedjar $final $unsigned $customerAlias
    if ($LASTEXITCODE -ne 0) { throw 'Customer upload signing failed.' }
} finally {
    Pop-Location
    $env:EXPO_PUBLIC_API_URL = $previousOrigin
}
& (Join-Path $javaBin 'jarsigner.exe') -verify -verbose -certs $final
if ($LASTEXITCODE -ne 0) { throw 'Customer bundle signature verification failed.' }
& (Join-Path $javaBin 'keytool.exe') -printcert -jarfile $final
if ($LASTEXITCODE -ne 0) { throw 'Customer bundle certificate inspection failed.' }
& (Join-Path $javaBin 'java.exe') -jar $bundletool validate "--bundle=$final"
if ($LASTEXITCODE -ne 0) { throw 'Bundletool validation failed.' }
& (Join-Path $javaBin 'java.exe') -jar $bundletool 'dump' 'manifest' "--bundle=$final"
if ($LASTEXITCODE -ne 0) { throw 'Bundle manifest inspection failed.' }
& (Join-Path $javaBin 'java.exe') -jar $bundletool 'dump' 'config' "--bundle=$final"
if ($LASTEXITCODE -ne 0) { throw 'Bundle alignment configuration inspection failed.' }
Get-FileHash -Algorithm SHA256 -LiteralPath $final
```

Verify manifest package/version, target SDK 36, min SDK 24, arm64-v8a, approved HTTPS origin in embedded JS, and `PAGE_ALIGNMENT_16K`. Check ELF alignment for all shipped native libraries. Test APK outputs using `.\scripts\android\inspect-apk.ps1 -Apk <approved-apk>`, SDK `apksigner verify --verbose --print-certs <approved-apk>` and `zipalign -c -P 16 4 <approved-apk>`. Compare expected signers, package, version and hash. Record those with the exact SHA, build inputs, mapping and native debugging symbols in protected artifacts. Test AAB splits with `bundletool build-apks --connected-device` and `install-apks` in an approved signing setup. A Play-signed install must be upgraded with a Play-delivered build signed by the same app-signing key. [Android bundletool](https://developer.android.com/tools/bundletool) · [Android 16 KB verification](https://developer.android.com/guide/practices/page-sizes)

## 7. Physical-device acceptance

Capture for each run app/package, artifact hash, SHA, versionCode, signer, distribution channel, installed previous version, API origin, Android version, ABI and page size. Use a supported older/smaller arm64 phone and a modern device actually running with 16 KB pages. Verify with `adb shell getconf PAGE_SIZE`, `adb shell getprop ro.product.cpu.abilist` and `adb shell dumpsys package <package>`. Test clean install and same-signer in-place upgrade on each applicable distribution channel. Preserve crash/ANR evidence with personal data and credentials removed.

| Scenario | Pass condition |
|---|---|
| Customer core | Register/log in, browse, open a real approved listing, inspect cover and all room tours, use Whole Home, use owner-verified call, reproduce basic chat, handle offline/slow reconnect and foreground location denial without crash or stale data. |
| Customer deletion | Cancel and try wrong password without deletion, then succeed with a disposable Customer. Test network response loss and approved same-receipt retry, simultaneous second-device session, blocked refresh and login, and clearing the first local session. Verify public browser request on a device with no app and unauthenticated deletion page access. Confirm staff accounts cannot be deleted through Customer flow. Verify a different user and unrelated property survive. |
| Agent and Admin | Clean login/upgrade, secure session recovery, role separation, GPS denial with manual fallback, draft photo and 360° upload, statuses and owner publication on approved synthetic staging. Verify agent cannot access owner-only routes, unauthorized records or Studio. |
| Public and held services | Public deletion entry accessible, no offered consultation form where released, no accepted public consultation, no Studio/marketing route or worker, no unauthorized draft or unavailable data exposure, and an inbox case reaches its operator. |
| Operations | Healthy TLS on both hostnames, expected alarms during synthetic failure, offline restore denial with missing journal, complete restore with approved coverage evidence, and no release crash or ANR. |

## 8. Owner sign-offs before opening traffic

- Approve the consultation UI hold and the deletion-journal completeness/recovery control or keep the affected services private. Assign an incident owner and second recovery custodian. Witness the missing-journal and complete restore drills.
- Approve the Mumbai invoice and off-site retention/backup destination within ₹2,000. Provide authorized AWS, DNS and backup operators. Approve provisioning, secret generation, DNS/TLS, restricted deployment, and later public ingress as separate steps.
- Set and staff the privacy inbox, approve the privacy policy/retention notice, confirm the Google Play account type and required declarations, and verify the existing Render preview as its authorized owner.
- Approve the brother's named Agent account, real listing/media rights and each initial live record. Confirm the staffed call path and responsibility for availability changes.
- Confirm version codes, upload and app signing identities, controlled access to existing keys, exact origins, and a build operator. Approve signed builds, physical installations, Play testing and eventual distribution separately. Retain both vc4 baselines.
- Sign the launch record with exact commits and image IDs, mobile hashes, migration ledger, Mumbai workload results, restore evidence, privacy and device outcomes, approved inventory, budget and rollback decision. Any unresolved gate keeps relevant traffic held.

## Phase 3 checks performed

- Exact baseline verified. The only worktree addition is this runbook.
- Three Bash and two PowerShell command blocks parsed without execution. Compose v2 validated the production configuration with placeholders and resolved `db`, `api`, `web`, `edge` and `migrate`. No containers were started.
- `python scripts/android/check_android_config.py` passed for both apps and scanned 277 tracked files. The migration directory contains 20 SQL files. Existing keystores were not accessed.
- A local stub test confirmed empty-journal replay behavior and the database name guard. The accepted Phase 2 CI runs above supply the integration evidence. Mumbai operation, authenticated Render dashboard access, signed release artifacts and physical devices remain approval and acceptance gates.
