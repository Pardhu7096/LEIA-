# LEIA launch readiness — January 2027 (Visakhapatnam)

Prepared 2026-12-13 on local branch `release/launch-2027-01`. Nothing was pushed, merged, deployed or published. No real customer data and no paid API was used.

## 1. Branch and lineage

| Item | Value |
|---|---|
| Branch | `release/launch-2027-01` (local only, worktree `D:\LEIA-launch`) |
| Base | `release/rc-2026-12-05-final` @ `3ff386d` |
| Merged | `codex/leia-dec08-stabilization` @ `ecd4be7` (Whole Home web tours, release safeguards), `fix/owner-os-v1-business-date` @ `61c8049` (Owner OS read-only summary) |
| Launch fixes | `8e48f4a` (this audit) |
| `main` | 130 commits behind the RC. Nothing in the release lineage has been merged to `main`. |

The two follow-on branches touched disjoint files and merged cleanly.

## 2. Architecture (as verified in code)

```
 Customers (web)        Customers (Android)       Agents/Admin (Agent CRM, Android + /agent web export)
        │                       │                                   │
        ▼                       ▼                                   ▼
  ┌──────────── Caddy (TLS, HSTS, Studio/marketing deny, release-ready gate) ─────────────┐
  │  web host → Next.js 16 (SSR, consultation relay)    api host → FastAPI (1 Uvicorn)     │
  └──────────────────────────────────────────────────────────────────────────────────────┘
                                         │
                       PostgreSQL 16 (private network; listings, users, sessions,
                       enquiries, photos and 360° panoramas stored as BYTEA)
                                         │
     Nightly encrypted pg_dump → off-site bucket     DynamoDB deletion ledger (ap-south-1)
     Owner OS → GET /internal/owner-os/v1/summary (hashed service token, aggregates only)
```

All four containers run on one Lightsail Mumbai 2 GB host (`deploy/lightsail/compose.yaml`). Paid AI, Digital Studio and Google Places stay disabled by configuration.

## 3. Test evidence (this audit, exact tree `8e48f4a`)

Backend tests ran against a throwaway PostgreSQL 18 cluster on loopback port 56781, with one fresh database per group, matching `crm-checks.yml`. They never used `backend/.env` or staging.

| Suite | Result |
|---|---|
| CRM + customer sessions | 110 passed |
| Account deletion + ledger | 14 passed |
| Digital Studio web/render | 34 passed, 2 skipped (FFmpeg not installed locally) |
| Marketing jobs | 21 passed |
| Studio worker | 31 passed, 1 skipped (FFmpeg) |
| Chat filters, facing, 100-question search eval | 260 passed |
| Hybrid search / AI guard / DB pool | 12 / 9 / 11 passed |
| Migration 014, builder fields, reopen lifecycle | 1 / 8 / 16 passed |
| Owner OS summary contract | 48 passed |
| **Backend total** | **575 passed, 3 skipped, 0 failed** |
| Agent CRM app | typecheck + lint clean; 63 tests passed |
| Customer app | typecheck + lint clean; 36 tests passed |
| Website | lint + typecheck clean; 11 tests passed (incl. 3 new); production build OK |
| Android config gate | `check_android_config.py` passed (2 apps, 293 files) |
| Fresh migration | 21 applied, newest `020_deletion_ledger.sql` (matches runbook) |

### Synthetic end-to-end workflow (live API + production web build, loopback)

The API script passed all 32 checks. Its 4 website checks first failed because of a harness mistake: the internal API origin is pinned to `http://api:8000`. After correcting it, I re-verified those 4 checks by hand. A follow-up script passed 5 of 5 CRM and availability checks, and the deletion check passed separately.

Builder created → Agent draft (Visakhapatnam, MVP Colony) → edit → 3 room photos → Whole Home 360° → 2 room 360° → non-2:1 panorama rejected → agent cannot approve → submit → still hidden → Admin approves → in public browse, price filter works, detail hides owner phone, gallery and room tours public → website lists and renders it with 360° and consultation form → **enquiry submitted through the real website form** → Agent sees it in CRM, other Agent gets 404, Admin sees it → Admin marks sold → removed from browse → customer account deletion 204, login afterwards 401. RBAC: customer refused from staff login and CRM (403); other agent cannot read draft (404).

With consultations held and `LEIA_PUBLIC_CONTACT_PHONE` set, the website shows a `tel:` "Call LEIA" link and no form.

## 4. Issues found and classification

| # | Issue | Class | Status |
|---|---|---|---|
| 1 | On Lightsail the website enquiry relay had no trusted ingress mode. It threw `No trusted enquiry ingress`, and compose hard-coded consultations to `false`, so website leads could never be enabled in production. | P1 | **Fixed** (`8e48f4a`): Caddy sets `X-LEIA-Client-IP`. Relay trusts it only with `LEIA_ENQUIRY_INGRESS=caddy`. The flag and secret come from the env file, default held. |
| 2 | While consultations were held, a website property page had no contact path at all (no form, no phone). | P1 | **Fixed**: optional E.164 `LEIA_PUBLIC_CONTACT_PHONE` shows Call LEIA. |
| 3 | Production compose never passed the Owner OS settings, so the endpoint would always return 503. | P1 (integration) | **Fixed**: pass-through, disabled while unset. |
| 4 | No lead pipeline in CRM: no status (new/contacted/visit booked/closed), follow-up date or visit record. Enquiries are a per-property read-only list with a call button. | P2 | Open. Use the manual lead sheet in §7 for launch. |
| 5 | Customer Android app has no enquiry form, only a fixed tap-to-call number (`ContactLEIA.tsx`). Calls leave no CRM record. | P2 | Open. Log calls in the lead sheet. |
| 6 | No property video upload. Video exists only in Digital Studio reels, which are disabled. | P2 | Open. Photos + 360° cover onboarding. |
| 7 | Google Maps: website uses a free "View area on Google Maps" search link. Lat/long is captured in CRM. Nearby Places needs a paid key and returns 503 without one. | P2 | Acceptable for launch. |
| 8 | Media are stored in PostgreSQL. Backups and the 384 MiB DB container grow with photos and panoramas. | P2 | Monitor disk and backup size. Measure with real media in the capacity gate. |
| 9 | Physical-device Android, real-host capacity, restore drill, privacy inbox and Play listing are unverified. | P1 gates | Owner actions, §6. |

No P0 was found. Property onboarding works end to end in code and in the synthetic run.

## 5. Readiness matrix

| Feature | Status |
|---|---|
| FastAPI + PostgreSQL, migrations | Ready (tests + fresh migration) |
| Website browse, filters, detail, 360° tours | Ready (build + E2E) |
| Customer Android app | Code ready (tests). Signed build and device test pending. |
| Agent CRM | Code ready (tests + E2E via API). Signed build and device test pending. |
| Property create/edit/submit/approve/reopen/availability | Ready |
| Photos, Whole Home and room 360° | Ready |
| Video upload | Not built (P2) |
| Google Maps | Link only. Paid features off. |
| Website enquiries → CRM | Ready after fix; off until owner enables |
| Follow-up / visit tracking | Manual (P2) |
| Auth, RBAC, refresh sessions | Ready (tests + E2E) |
| Account deletion, deletion ledger | Ready in code. Production ledger/IAM pending. |
| Backups and recovery | Procedure ready. Restore drill on real host pending. |
| Digital Studio | Tests pass. Disabled and denied at ingress for launch. |
| Owner OS read-only | Ready (48 contract tests). Needs token hash in env. |

## 6. Owner actions (only you can do these)

1. Approve the release SHA. After review, push `release/launch-2027-01` and let GitHub CI run `crm-checks`, `android-config` and `lightsail-checks` on it.
2. Approve the AWS budget and buy the Lightsail Mumbai 2 GB instance with a static IP. Create the DynamoDB ledger table, IAM credentials, off-site backup bucket, billing alert and MFA.
3. Choose and buy domains (site and API). Set DNS records.
4. Create the secrets in `/etc/leia/production.env`: JWT secret, DB passwords, ledger key and, if enabling enquiries, a ≥32-byte `LEIA_ENQUIRY_RELAY_SECRET`. Decide on `LEIA_PUBLIC_CONTACT_PHONE` and `LEIA_PUBLIC_CONSULTATIONS_ENABLED`.
5. Set up a monitored privacy inbox and publish the privacy policy URL.
6. Staff the LEIA phone line, currently +91 8374952855 in the Customer app. Confirm who answers and when.
7. Generate an Owner OS token, then put only its SHA-256 hash in `OWNER_OS_TOKEN_SHA256`.
8. Android: confirm the highest versionCode in Play Console (currently 4 in both apps), approve a bump, build signed APK/AAB, install on physical devices and test.
9. Google Play Console: Data safety, account-deletion URL, reviewer access account. Check whether the 12-tester/14-day rule applies to your account; if so, start now.
10. Approve each real listing individually (checklist in `PROPERTY_ONBOARDING_CHECKLIST.md`).

## 7. Launch-time lead process (manual, until a CRM pipeline exists)

Keep one restricted sheet with these columns: date, source (website form / phone / walk-in), property ID, customer name, phone, assigned agent, first-contact time, status (New → Contacted → Visit booked → Visited → Negotiating → Closed/Lost), visit date, notes. Agents check CRM enquiries at least twice daily. Target first call within 2 business hours.

## 8. Official launch plan

| When | Step |
|---|---|
| Dec 15–19 | Owner reviews this branch. Push it and get green CI. Approve budget and domains. Start Play closed testing if the 14-day rule applies. |
| Dec 20–23 | Provision Lightsail, DNS, ledger, backup bucket (Phase 3 runbook §2 steps 1–5). Deploy the exact SHA with consultations held and ingress restricted. |
| Dec 24–27 | On-host gates: 15-minute capacity run from India, restore drill, alert test, deletion via website and app, Owner OS poll. Install signed APKs on devices. |
| Dec 28–31 | Onboard 3–5 real Visakhapatnam listings through the checklist on restricted access. Rehearse a test enquiry → CRM → call → visit. Sign off. |
| Jan 2027, week 1 | Enable consultations and the public phone. Open port 443 publicly. Daily review of leads, errors, backups and disk. |
| Week 2 onward | Add listings steadily. Decide on P2 items (CRM lead status, in-app enquiry) from real usage. |

## 9. Production deployment sequence

Follow `PHASE_3_OWNER_RELEASE_RUNBOOK.md` §2. The new env values are documented in `deploy/lightsail/.env.example`. In order:

1. Build images off-host for the exact SHA.
2. Transfer images and verify checksums.
3. Start the DB, create the `leia_app` role, run `migrate` (expect 22 migrations, newest `021`).
4. `up -d --no-build`.
5. Run the smoke checks: `/health`, `/properties`, `/agent/`, `/account-deletion`, Studio denied.
6. Run the capacity and recovery gates.
7. Open ingress.

## 10. Rollback plan

1. Close public 443 in the Lightsail firewall.
2. Keep volumes and the DB.
3. Re-run `up -d --no-build` with the previous approved image pair (all migrations are additive).
4. Website enquiries only: set `LEIA_PUBLIC_CONSULTATIONS_ENABLED=false` and recreate web and api. No image change is needed.
5. For data loss, use the offline restore in `FINAL_DELETION_RECOVERY.md`, then revoke sessions and rotate the JWT secret.
6. Re-verify, then reopen ingress.

## 11. Estimated monthly operating cost (confirm at checkout)

| Item | Estimate |
|---|---|
| Lightsail Mumbai 2 GB, static IP included while attached | $12 ≈ ₹1,117 |
| Tax (illustrative 18%) | ≈ ₹200 |
| Off-site encrypted backups (small bucket), DynamoDB on-demand ledger | ≈ ₹50–250 |
| Domain(s) | ≈ ₹70–150/month amortized |
| **Working envelope** | **≈ ₹1,500–1,850/month**, under the ₹2,000 cap |
| One-time | Google Play developer account $25 (if not already paid) |
| Not included | Paid Maps/Places, paid AI, Studio workers, 4 GB upgrade ($24 ≈ ₹2,233 before tax) |
