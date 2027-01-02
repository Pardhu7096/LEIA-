# Render, review and download workflow (migration 016)

Approved listing → queued marketing job → local render worker → private MP4 →
admin preview → approve or reject → download. Posting stays manual (Metricool).

Code: `backend/studio_worker.py`, `backend/studio_review.py`,
`backend/studio_storage.py`, `backend/studio_render/pipeline.py`,
`backend/studio_render/storage_keys.py`, Studio UI in `backend/studio_web/`.
Tests: `backend/tests/test_studio_worker.py`.

## Job states

| From | To | Trigger | Retry budget (`attempts`) |
|---|---|---|---|
| `queued` | `processing` | worker claim (new render attempt) | +1 |
| `processing` | `awaiting_review` | fenced completion after verified upload | unchanged |
| `processing` | `queued` | transient failure or expired lease, while `attempts < max_attempts` (backoff 60 s × 4ⁿ⁻¹, max 30 min, +0–20 % jitter) | unchanged |
| `processing` | `failed` | permanent failure (script, media, voice, QC) or retry budget used up | unchanged |
| `awaiting_review` | `approved` | render approved; or a replacement rejected while an earlier approved render stays current | unchanged |
| `awaiting_review` | `queued` | reject and regenerate | reset to 0 |
| `awaiting_review` | `cancelled` | reject with nothing approved | – |
| `approved` | `queued` | regenerate (approved render stays current) | reset to 0 |
| `failed` | `queued` | admin retry | reset to 0 |

`attempt_no` on renders keeps counting across cycles (unique per job);
`attempts` on the job is only the current cycle's retry budget.
`publishing`/`published` stay unused: approval is not publishing.

## Worker guarantees

- **Atomic claim.** `SELECT … FOR UPDATE SKIP LOCKED` on the oldest due queued job;
  in the same transaction the job becomes `processing`, gets
  `current_attempt_id` (the fence), `locked_by` and `locked_until = now() + lease`
  (default 120 s), and a `marketing_renders` row is created. A job whose listing is
  no longer approved, available and at the job's version is cancelled instead.
- **Fence.** Heartbeat (every lease/4), key recording, completion and failure
  require `current_attempt_id = attempt AND status = 'processing' AND
  locked_until > now()`. An expired lease therefore blocks completion even
  before the reaper runs, and a stale worker cannot commit after another
  worker reclaimed the job.
- **Reaper.** Expired leases: the attempt becomes `abandoned`, the job is
  requeued with backoff, or `failed` once `attempts >= max_attempts`.
- **Upload order.** Render → QC must pass → record `object_key` on the attempt
  (ownership known) → upload `renders/{job_id}/{attempt_id}.mp4` and `.srt` →
  read the object back and compare SHA-256 and size → fenced commit
  (`succeeded`, `pending_review`, job `awaiting_review`).
- **Crash after upload, before commit:** the attempt stays `running` with its key;
  the lease expires; the reaper abandons it; the next attempt uses a new key;
  cleanup deletes the abandoned object.
- **Renderable at claim.** A job is cancelled instead of rendered when its listing is
  no longer approved and available, is at a newer version, or its approved snapshot
  has no photos or walkthrough (or names media that was since removed). Add the
  media, resubmit and re-approve: the new version gets its own job.
- **Re-checked at commit.** Completion re-checks the listing under the job lock. If it
  was withdrawn, edited or lost media during the render, the attempt fails
  permanently (`Listing changed during render`) and never becomes reviewable, so an
  outdated version cannot reach approval. Approval and links check again.
- **Cleanup** (`python studio_worker.py --cleanup`) deletes only: objects of
  `abandoned`/`failed` attempts finished more than 1 h ago; `rejected`/`superseded`
  renders reviewed more than 30 days ago (row kept, `purged_at` set); unknown
  keys older than 24 h. It never deletes `running` attempts or renders that are
  `pending_review` or `approved`.

## Review rules

| Action | Who | Conditions |
|---|---|---|
| List renders | admin; agent for own listings | – |
| Preview / download link | admin: `pending_review` or `approved`; agent: own listing, `approved` only | listing still approved, available and at the render's version; snapshot photos and walkthrough still exist; agent's verified phone unchanged |
| Approve | admin | job `awaiting_review`, matching job `version`, QC passed, same eligibility checks; `replace: true` required if another render is approved for this listing version |
| Reject (optionally regenerate) | admin | job `awaiting_review`, matching `version` |
| Regenerate | admin | job `approved` |

- Repeat approval of an approved render returns 200 with `changed: false`.
- A partial unique index allows at most one `approved` render per
  `(property_id, property_version)`; the job row lock serialises approvals.
- While a replacement is pending, the previously approved render stays
  approved, previewable and downloadable. Approving the replacement with
  `replace: true` marks the old one `superseded` in the same transaction.
- Downloads of placeholder renders are named `INTERNAL-TEST-…mp4`.

## Publication safeguard (migration 022)

A reel is publishable only when **all** of these hold. Otherwise every frame carries
the red `INTERNAL TEST · NOT FOR PUBLICATION` banner, QC stores `publishable: false`
with the reason in `publication_block`, and the download is named `INTERNAL-TEST-…`.

1. An admin confirmed this exact listing version in `/studio/` (**Publication check**):
   real property, authentic photos and video, facts checked, and how. There is no default,
   and CRM approval does not count. A new listing version needs a new confirmation.
2. Nothing marks the data as fictional. These can never be confirmed: pipeline fixtures; a
   database whose name contains demo, test, synthetic, sandbox, fixture or preview; words
   such as TEST, demo, sample or fictional in the title, address, place, project, builder or
   agent name (a real listing with such a word must be renamed and approved again);
   dummy phone numbers; listings or confirmations by accounts on reserved e-mail domains.
3. The logo is not a placeholder, the voice is not silent and QC passed.

The logo and footage can only make a reel less publishable, never more. The check runs
before rendering, again when the render is committed, and on every list, approval, link
and local download. Withdrawing a confirmation blocks existing reels made without the
banner at once (an R2 link already issued lasts up to 5 minutes). Before migration 022
is applied, nothing is publishable. The `studio_render` command line never makes a
publishable reel.

The safeguard relies on an honest confirmation: it cannot tell that a believable
invented listing is false if an admin confirms it.

| Endpoint (admin) | Effect |
|---|---|
| `GET /staff/marketing/jobs/{id}/verification` | current state and reason |
| `PUT /staff/marketing/jobs/{id}/verification` | confirm; all three statements must be `true`, plus `evidence` |
| `DELETE /staff/marketing/jobs/{id}/verification` | withdraw |

After confirming, render again: a reel made before keeps its banner.

Every reel that is not publishable has the banner, and QC records `banner`. Reels made before
this safeguard have no such record. Older placeholder reels still open as internal tests. Any
other older reel cannot be approved, opened or downloaded, even if the listing is confirmed
later: render it again. Repeating an approval re-checks the listing. Withdrawing waits for an
approval in progress (and the other way round), and afterwards no new link is issued. Files
already downloaded cannot be recalled.

## Link lifetime

Links last **5 minutes** (`LINK_TTL_SECONDS = 300`), are generated only after the
eligibility checks, and are never cached (`Cache-Control: no-store`).

- **R2 (S3) presigned URLs cannot be revoked:** a link issued before a listing is
  withdrawn keeps working for at most 5 minutes after issue. Rotating the R2
  access key is the emergency kill switch.
- **Local storage links** (`/studio-files/{token}`, HMAC-signed) re-check
  eligibility on every request, so they stop working immediately on withdrawal.

## Metrics and logs

`GET /staff/marketing/studio/metrics` (admin): queue depth (due and total),
processing, awaiting review, failed, oldest queued age, 7-day succeeded/failed
counts, failure rate, p50/p95 render time, narration characters and estimated
rupees this month. The worker writes one JSON line per event to stdout
(`claimed`, `heartbeat_lost`, `upload_verified`, `completed`, `failed`,
`reaped`, `stale_attempt`, `cleanup`) with ids, counts and timings only.

## Local fixture demo (disposable database, local storage)

Prerequisites: FFmpeg and fonts as in [REEL_MVP.md](REEL_MVP.md), PostgreSQL 18
binaries, Git Bash. Nothing here touches staging or R2.

**Ports.** On the LEIA computer, 55432 and 55433 belong to Owner OS (55433 is its live
database). Never use them here; `studio_demo.py` and `studio_worker.py` refuse both. If step 1 reports that
55650 is in use, stop and pick another free port for every command below.

```bash
# 1. Disposable PostgreSQL on 127.0.0.1:55650 (trust auth, scratch folder)
BIN="/c/Program Files/PostgreSQL/18/bin"; PG=/d/LEIA-studio-tools/pg-demo
# Run this line alone first. Continue only if it says "no response".
"$BIN/pg_isready.exe" -h 127.0.0.1 -p 55650
"$BIN/initdb.exe" -D $PG -U postgres -A trust -E UTF8 --no-locale
"$BIN/pg_ctl.exe" -D $PG -o "-p 55650 -c listen_addresses=127.0.0.1" -l $PG.log start
"$BIN/psql.exe" -h 127.0.0.1 -p 55650 -U postgres -c "CREATE DATABASE leia_studio_demo;"

# 2. Environment (local only)
cd /d/LEIA-studio/backend
export DATABASE_URL=postgresql://postgres@127.0.0.1:55650/leia_studio_demo \
  STUDIO_STORAGE=local STUDIO_LOCAL_STORAGE_DIR=D:/LEIA-studio-tools/demo/storage \
  JWT_SECRET=local-demo-jwt-secret-not-for-production-0123456789 GROQ_API_KEY=local-demo-not-real \
  LEIA_DB_POOL_ENABLED=0 \
  LEIA_FFMPEG_DIR=D:/LEIA-studio-tools/ffmpeg-9.1-essentials_build/bin LEIA_STUDIO_FONTS=D:/LEIA-studio-tools/fonts \
  STUDIO_LOGO_PATH=D:/LEIA-studio-tools/demo/assets/test-logo-NOT-OFFICIAL.png \
  STUDIO_VOICE=recorded STUDIO_RECORDED_DIR=D:/LEIA-studio-tools/demo/voice
PY=/d/LEIA/backend/.venv/Scripts/python.exe

# 3. Placeholder assets, seed + approve the fictional listing (queues a job), render it
$PY -m studio_render test-assets --out D:/LEIA-studio-tools/demo/assets
$PY studio_demo.py --assets D:/LEIA-studio-tools/demo/assets \
  --recorded-from D:/LEIA-studio-tools/test-run/recorded-TEST-english --recorded-root D:/LEIA-studio-tools/demo/voice
$PY studio_worker.py --once

# 4. Serve the API and Studio on an allowed local origin, then open http://127.0.0.1:8000/studio/
$PY -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Sign in with the demo admin from `studio_demo.py`. Use `STUDIO_VOICE=silent`
(and omit the recorded flags) if no test recordings exist. Port 8000 is used
because `auth.ALLOWED_ORIGINS` already allows `http://127.0.0.1:8000`.

## Targeted runs and dry run

```bash
python studio_worker.py --dry-run --job-id <job uuid>       # read-only report, exit 0 = would claim
python studio_worker.py --dry-run --property-id <listing uuid>
python studio_worker.py --once --job-id <job uuid>          # render exactly this job, if eligible
python studio_worker.py --reap --job-id <job uuid>          # recover only this job's expired lease
```

- `--job-id` / `--property-id` restrict claiming and reaping to that job or listing.
  Other jobs are never locked, cancelled or modified. A targeted `--once` that finds
  nothing claimable prints the dry-run report and exits 2.
- Against a non-local database: untargeted `--once`/`--reap` and every `--loop` are
  refused; `--allow-remote-database` is still required.
- `--dry-run` runs in a `READ ONLY` transaction without row locks. It never reaps,
  claims, cancels, uploads, deletes or calls a voice provider. It checks: migration
  016 applied; the job the run would pick (same order and rules as a claim); jobs
  it would cancel and why; listing approved, available and at the job's version;
  snapshot media present and still stored; walkthrough objects exist (storage
  existence check only, so it does not need `--allow-remote-storage`); logo, fonts
  and voice settings (paid voice needs `STUDIO_ALLOW_PAID=1`). Warnings (non-blocking):
  placeholder logo, silent narration, no or changed agent phone, an approved render
  that a new one would have to replace. Output holds ids, statuses and counts only.

## Migrations 015 and 016

`015_property_enquiries.sql` (LEIA Web, branch `feature/leia-web-mvp`) creates
`property_enquiries`; `016_marketing_renders.sql` adds `marketing_jobs.current_attempt_id`
and `marketing_renders`. They share no objects (both only reference
`properties`/`users`). Checked on disposable PostgreSQL 18:

- 015 → 016 and 016 → 015 (Studio first, Web later) produce identical schemas
  (`pg_dump -s` diff empty); a tracked rerun is a no-op.
- `migrate_crm.py` applies pending files by name in one transaction under an
  advisory lock and records each name, so applying them on different days is safe.
  015 has no `IF NOT EXISTS`; it relies on that tracking (never run it by hand twice).
- Staging has no `leia_app` role; both grant blocks are skipped there.
- Keep the release order 015 then 016 anyway.

## Rollback and recovery

| Situation | Action |
|---|---|
| Worker crashed mid-render | Wait for the lease (120 s), then `--reap --job-id <id>`; the job is requeued with backoff or failed at the retry limit. The orphaned object is removed by cleanup. |
| Job `failed` (transient: storage, network, FFmpeg) | Fix the cause, then admin **Retry** in `/studio/` (new retry budget). |
| Job cancelled: no photos or walkthrough | Add media in the Agent CRM, resubmit and re-approve. The new version gets a new job; check it with `--dry-run --property-id`. |
| Job failed: `Listing changed during render` | Nothing to retry; the newer approved version has (or gets, via **Reconcile**) its own job. |
| Agent's verified phone changed after approval | Renders of that snapshot cannot be previewed or approved. Re-approve the listing (new version) to capture the new phone. Known gap: regenerate reuses the old snapshot. |
| Wrong render approved | **Regenerate**, then approve the new render with `replace` (old one becomes `superseded`). |
| Leaked or unwanted R2 link | Links last 5 minutes and cannot be revoked; rotate the R2 access key in an emergency. |
| Orphaned or expired objects | `--cleanup` (with `--allow-remote-storage` for R2). Never deletes running, pending-review or approved renders. |
| Job failed: `Listing confirmation withdrawn during render` | Confirm the listing again if it is real, then **Retry**. Without a confirmation, Retry makes an internal test reel. |
| Code rollback | Stop all workers first, then redeploy the previous API commit. Tables from 016 and 022 can stay: older code ignores them. **Code from before migration 022 has no publication safeguard:** it would approve, open and render unverified listings without the banner. Keep the workers stopped and `/studio/`, `/studio-files/` and `/staff/marketing/` blocked at the proxy until the safeguard is back. |
| Schema rollback of 016 (loses render history) | Stop workers and take a backup, then run the SQL below as the owner. R2 objects under `renders/` are not removed; list and delete them separately. Re-applying 016 afterwards is supported. |

```sql
BEGIN;
SELECT pg_advisory_xact_lock(72180411);  -- same lock as migrate_crm.py
UPDATE public.marketing_jobs SET status = 'queued', locked_by = NULL, locked_until = NULL,
       next_attempt_at = NULL, version = version + 1, updated_at = clock_timestamp()
 WHERE status = 'processing';
DROP TABLE IF EXISTS public.marketing_renders;
ALTER TABLE public.marketing_jobs DROP COLUMN IF EXISTS current_attempt_id;
DELETE FROM public.crm_schema_migrations WHERE name = '016_marketing_renders.sql';
COMMIT;
```

Tested on a disposable database: rollback leaves 015 intact, and re-running
`migrate_crm.py` restores an identical schema.

## Tests

```bash
"$BIN/psql.exe" -h 127.0.0.1 -p 55650 -U postgres -c "CREATE DATABASE leia_studio_worker_test;"
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:55650/leia_studio_worker_test \
  $PY -m pytest tests/test_studio_worker.py -q
```

Covers targeted claims that leave other jobs untouched, concurrent targeted claims,
no duplicate render on rerun, media-less and outdated-version jobs, a listing edited
during render, the read-only dry run (data unchanged, `READ ONLY` transaction, no
writes or locks), the CLI guards, concurrent claims, expired-lease completion before reaping, stale
completion after reclaim, crash after upload, cleanup, bounded and permanent
retries, withdrawn listings, permissions, preview/download links, repeat and
concurrent approval, replacement, reject/regenerate budgets, eligibility
re-checks and metrics, plus one real FFmpeg render when `LEIA_FFMPEG_DIR` and
`LEIA_STUDIO_FONTS` are set.

## Studio environments

`/studio/` shows a banner and prefixes the tab title from
`GET /staff/marketing/studio/environment` (public; label only, never the host):

| Server | Banner |
|---|---|
| Local database whose name contains `demo` (`studio_demo.py`) | striped amber **LOCAL DEMO: fictional data on this computer. Not staging.** |
| Any other local database | **LOCAL: … Not staging.** |
| Render with `STUDIO_ENVIRONMENT=staging` | green **STAGING: real listings.** |
| Remote database without the variable | **Shared server: environment not labelled** |

A local database is always labelled local, whatever `STUDIO_ENVIRONMENT` says.
The local demo lives at `http://127.0.0.1:8000/studio/`; the real Studio is
`https://leia-backend-staging.onrender.com/studio/`.

## Staging release plan (each step needs approval)

1. **Merge order.** PR `feature/leia-web-mvp` (migration 015) into `staging/render-leia`
   first, then this branch (016). Both merge without conflicts; both add routers in
   `backend/main.py` on separate lines.
2. **Pre-deploy checks** on disposable databases: `test_crm`, `test_marketing_jobs`,
   `test_studio_worker`, `test_ai_guard`, `test_db_pool`, `test_migration_014`, and
   the full suite.
3. **Backup**, then apply migrations: `pg_dump` of staging, then
   `python migrate_crm.py --owner <owner>` against staging. It applies 015 and 016
   in one transaction under the advisory lock.
4. **Render settings:** add `STUDIO_ENVIRONMENT=staging`; keep `STUDIO_S3_BUCKET`,
   `STUDIO_S3_ENDPOINT_URL` and the R2 key as they are.
5. **Deploy** and confirm with the cookie fingerprint check; then
   `GET /staff/marketing/studio/metrics` returns 401 (not 404) and `/studio/` shows
   the green STAGING banner.
6. **Worker access:** a `leia_studio_worker` database role (read listings, media,
   walkthroughs and users' verified phone; read/write the Studio tables) and an R2
   token limited to the Studio bucket, kept outside the repo.
7. **Dry run, then one job:** `--dry-run --job-id … --allow-remote-database`, then
   `--once --job-id … --allow-remote-database --allow-remote-storage` with the
   official logo and approved narration.

Rollback: [Rollback and recovery](#rollback-and-recovery). The code can be rolled
back without touching the schema.
