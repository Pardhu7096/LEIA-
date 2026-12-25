# LEIA Lightsail production preparation

For the final candidate, follow the [Phase 3 owner runbook](./PHASE_3_OWNER_RELEASE_RUNBOOK.md) and the [final deletion recovery procedure](./FINAL_DELETION_RECOVERY.md). This document records the Phase 2 architecture and historical acceptance evidence.

This runbook requires owner approval before provisioning, applying production migrations, deploying, restoring over live data, or releasing traffic. The GitHub workflow uses only disposable containers and synthetic data. It has no deployment step.

## Budget and capacity

Use one Mumbai Linux instance with 2 vCPU, 2 GB RAM and public IPv4 as the initial option. The listed Lightsail bundle is $12/month, about ₹1,117 at ₹93.0431/USD. With an illustrative 18% tax and ₹500 reserved for FX, backups, domain and usage, the working envelope is about ₹1,817/month. Confirm the actual invoice and existing commitments before purchase. Mumbai has half the advertised general transfer allowance, about 1.5 TB for this bundle. No Studio worker, paid AI, load balancer, managed database, or new paid preview service is in this estimate. Use hard provider quotas and budget alerts for any approved Maps traffic. The 4 GB public IPv4 bundle is $24/month, about ₹2,233 before tax. If the smaller host fails its acceptance gates, reduce measured load or approve a higher budget before launch. [Lightsail pricing](https://aws.amazon.com/lightsail/pricing/) · [Regional transfer](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-faq-data-transfer-allowance.html) · [RBI exchange rates](https://www.rbi.org.in/home.aspx)

| Service | Limit | Runtime settings |
|---|---:|---|
| Caddy | 96 MiB | TLS and routing, Go memory target 64 MiB |
| Next.js | 448 MiB | Standalone production image, 320 MiB V8 old-space cap |
| FastAPI | 512 MiB | One Uvicorn worker, five PG connections, paid AI and Studio queue disabled |
| PostgreSQL | 384 MiB | 64 MiB shared buffers, 20 maximum connections, private network |
| Linux, Docker and operational headroom | 608 MiB | Based on the 2,048 MiB nominal total before host overhead |

The candidate workflow pins containers to two shared runner cores and exercises synthetic browse, details, list API, authenticated deterministic chat and roughly 1 MB panorama reads at 5 requests/sec and 12 requests/sec. It checks CRM reachability, login, the deletion page and the production-role deletion API. The acceptance criteria are zero unexpected responses or OOM kills, service peaks below 90% of each limit and route p95 at or below 1,500 ms. A hosted CI runner does not reproduce Mumbai disk, CPU credits, real TLS, real data or network paths. Before traffic, repeat a 15-minute mixed workload from India on the approved host, including concurrent login and deterministic chat, media and a scheduled backup. Require at least 256 MiB `MemAvailable` during bursts, no new swap-in or OOM, sustained p95 within the budget and a successful restore rehearsal. Keep the site private if these gates fail.

## Provisioning and release

1. Record the approved release SHA, previous approved image IDs and APK/API compatibility. Build both images off the 2 GB production host using `docker compose build api web` with the intended `LEIA_API_ORIGIN` for the Agent export. Record image IDs, export the two images with `docker save`, checksum the archive and load the verified archive on the host. Build and release are separate actions.
2. Provision the approved Mumbai host and encrypted off-host backup destination. Limit SSH to operator IPs, expose TCP 80/443 and allow Caddy TLS. Keep the Docker socket and PostgreSQL private. Pin base-image digests in the approved image record, apply host security updates, and set bounded Docker log rotation (for example 10 MB × 3 files). Configure DNS for distinct site and API names and use a monitored TLS contact. Preserve the existing Render preview, its current branch and its private settings.
3. From `deploy/lightsail`, create a root-readable `.env.production` using `.env.example`. Use separate random DB owner/runtime passwords and JWT secret, conservative connection limits, secure cookies, and the verified privacy support inbox. Keep `.env.production` out of Git, chat, logs and shell history. Configure the owner URL for `postgres` and the runtime URL for `leia_app`. The latter must have no role administration or database ownership privileges.
4. Start PostgreSQL alone with `docker compose --env-file .env.production up -d --wait db`. In an interactive owner `psql` session create `leia_app LOGIN` and set its password using `\password leia_app`. Create the runtime role before migrations so the migration grants are applied. On an imported database compare actual grants to the tested clean-cluster role, including the narrow erasure-function grant from `019`. Verify the database name and migration ledger before `docker compose --env-file .env.production run --rm migrate`. Use a fresh backup before any approved migration to an existing database.
5. Start the stamped images with `docker compose --env-file .env.production up -d --no-build`. Only Caddy publishes ports. Verify TLS, `GET /health`, database-backed `/properties`, `/agent/`, the public deletion link, and denial of `/studio/`, `/studio-files/*` and `/staff/marketing/*`. Smoke sessions and account deletion with approved disposable test identities. Keep Studio routes denied at ingress and its worker absent. Stage and confirm alarms before public traffic. The current enquiry relay still requires a reviewed trusted-ingress mode for this topology. Keep submissions held until that mode and CRM receipt pass an approved test.

## Encrypted backups and restore

The final candidate uses the nightly encrypted PostgreSQL backup and the original DynamoDB deletion ledger. Follow the [final recovery procedure](./FINAL_DELETION_RECOVERY.md) for scheduler setup, retention, IAM, atomic offline replay and startup verification. The older Phase 2 periodic export and stdin replay were retired. Production uses the current recovery gate and approval record.

## Deletion requests and privacy support

The final candidate confirms the password, records the deletion in the off-host ledger, then commits local erasure before acknowledging the request. The operation removes sessions and saved conversations. The API keeps a 24-hour response-replay window tied to the original request receipt. Follow the [privacy checklist](./PRIVACY_AND_PLAY_CHECKLIST.md) for verified disclosures and retention.

Assign an operator to the monitored privacy inbox before publication. The public page directs customers there for account access problems or independently submitted property enquiries. Verify ownership through an already recorded contact channel or established account recovery evidence. Never ask for a password or infer ownership from an email address supplied on an unverified enquiry. Reconcile only the verified requester's specific enquiry records, obtain the required data approval, and retain only the minimum audit proof and any approved legal or business record. Keep credentials and account details out of tickets. If verification is inconclusive, preserve the record and escalate to the privacy owner.

## Monitoring and rollback

Alert an assigned operator on three consecutive failed public/DB-backed probes, HTTP 5xx above 1% for 5 minutes, sustained p95 over 1.5 seconds, less than 256 MiB available RAM, any container restart/OOM, low disk, and stale or failed remote backups. Inspect `docker compose ps`, container `memory.events`, `docker stats --no-stream`, `free -m`, `df -h`, PostgreSQL pool waits, CPU credits and archive timestamps. Keep request bodies, credentials, deletion receipts and precise client identifiers out of logs and alerts.

Stop traffic before rolling back if privacy, authentication, or media visibility regresses. Use the last approved compatible image pair, retaining volumes and applied additive migrations. Require the replacement images to enforce the durable deletion ledger and block authentication for deleted accounts. Keep traffic closed if no compatible pair is available. For database recovery use the [final offline restore procedure](./FINAL_DELETION_RECOVERY.md). Recheck login, photos, listing counts, Studio denial and the approved public and API routes before opening traffic.
