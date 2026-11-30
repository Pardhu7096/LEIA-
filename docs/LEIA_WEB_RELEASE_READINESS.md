# LEIA Web release readiness for the builder pilot

**Decision: hold public launch pending the release gates below.** The feature checkpoint is ready for review. Production and staging systems have not been changed.

## Customer journey audit

| Step | Desktop and mobile finding | Release implication |
| --- | --- | --- |
| 1. Homepage | Locality search and property-type links have a clear entry point. The mobile layout places the search before decorative art. At 320 px the original hero clipped its heading and search control. The release checkpoint constrains the grid and scales the heading at narrow widths. | Confirm the approved LEIA logo and favicon before branded promotion. |
| 2. Search and filters | Desktop shows filters beside the results. Mobile stacks the filters and cards. Area, budget, sort, and locality values survive in the URL. Empty searches offer a reset. | The shared API caps the result set at 30. Inventory beyond that requires a separate pagination decision. |
| 3. Property details and gallery | The overview, locality, price and consultation action remain readable at small widths. Photo-free listings show the missing-photo state. The audited listing still shows unrelated cover and gallery media. | Replace or remove the mismatched assets through the approved media workflow before a public pilot. |
| 4. Consultation | The mobile form stacks the fields. The consent label has a larger touch area. The submit state exposes pending status, and a rejected phone keeps the other fields available for correction. | Receipt is acknowledged in the browser. Arrange the consultation manually. |
| 5. Agent follow-up | The property enquiry list shows persisted requests to the owner and admins. It is opened and refreshed by staff. | Assign responsibility for checking the queue and following up. There is no email, SMS, push, or calendar notification. |

The responsive audit covers layout, navigability, forms, rendered semantics, and states in the isolated browser preview. It does not establish full assistive-technology compliance or production performance. Consultations may encounter Render cold starts. Measure live latency on the approved hosting plan before broader promotion. Next.js may return HTTP 200 for a missing detail page once it has streamed its loading shell. The page renders a not-found state with `noindex`, and FastAPI returns HTTP 404.

The public gallery for **sri venkateswara nilayam** lists two different media IDs labelled **Bathroom 1**. The public bytes for `86ed3c06-575b-4d2f-b2c3-3843f2743eb3` match the Leela’s Kitchen screenshot. The other Bathroom 1 entry `c8301a95-bfd5-4bf8-9b8d-24ea3a0be662` is also served as the listing cover. This is a stored media association. Public metadata does not establish who uploaded the assets or whether they were originally test data. [Public gallery response](https://leia-backend-staging.onrender.com/properties/1ac062ed-c4fe-4fc0-b2e7-e90f5b0e1a02/gallery)

## Enquiry security and operational limits

The public website uses a Next.js Server Action. For direct Vercel ingress, the action reads the platform-managed `x-vercel-forwarded-for` address and signs a pseudonymous source, timestamp, property UUID, and SHA-256 of the exact request body. The backend checks the HMAC and two-minute freshness before consuming a visitor quota. The unsigned endpoint has no shared anonymous fallback. Local preview mode requires explicitly enabling it and using loopback on both sides. A hosted topology without a verified client address cannot accept enquiries. [Vercel managed request headers](https://vercel.com/docs/headers/request-headers)

Distinct ingress addresses use distinct source buckets. Visitors behind the same NAT can still share the address-level quota. The service additionally limits the normalized phone number, caps the body, rejects a filled honeypot, and validates consent and property availability. The HMAC secret stays on the two servers. The raw IP, customer fields, and signature do not belong in application logs. The public success response is empty. Inspect ingress infrastructure logging separately before launch, especially where third-party retention is involved.

The PostgreSQL request UUID supports exact retries. A transaction lock suppresses concurrent submissions for the same property and phone within 15 minutes. Existing staff authentication and SQL property ownership govern CRM reads. Consent is stored with the enquiry. An acknowledgement identifies receipt and explains manual follow-up. There is no appointment availability or confirmation path.

## Migration and Studio compatibility

Migration `015_property_enquiries.sql` adds one table, a property foreign key, and two indexes. It grants the existing `leia_app` role only SELECT and INSERT on that table. A disposable upgrade from 014 preserved property, media, and Studio job IDs. Running the migration again left a single tracking row.

The Studio Reel commit `501e5d9ebe1cfdd5320c53169105094e40decd66` adds an offline renderer and its tests and does not add a competing migration. A read-only three-way Git comparison from the shared `d7f531b` base showed no path conflicts. The existing Studio API, marketing and media suites are included in release validation. No Studio worktree edits or merges were made.

## Validation evidence

- 426 backend tests passed across all repository suites. The PostgreSQL integration suites used fresh disposable PostgreSQL 18 databases. The existing GitHub workflow remains configured for PostgreSQL 16 and Python 3.12.
- The separate Studio Reel snapshot passed all 32 offline tests, including the real FFmpeg render. Paid services and live databases were disconnected.
- The three frontend projects passed ESLint and TypeScript checks. The Next.js production build passed. Unit tests passed for the web relay (4), Agent CRM (57), and Customer App (27).
- The web production npm audit returned zero advisories. This check covers the npm production dependency graph at audit time.
- Browser captures covered the mobile homepage and consultation, desktop listing results and gallery, and the before-and-after 320 px clipping check. Final interaction and layout checks used 320, 375, 768, and 1440 px. Keyboard activation moved focus to the consultation section. The website showed no browser console errors during the final check.
- Two synthetic browser submissions were acknowledged, persisted exactly once with consent, and returned by authorised CRM reads. The checked public responses and local logs contained no synthetic contact values. Controlled HTTP 503 responses showed loading followed by retry, and the missing detail page emitted `noindex`.
- A warm loopback sample completed the home, browse, and detail HTML responses in 5, 129, and 106 ms respectively, excluding browser rendering and media. This is a local smoke measurement.
- The upstream gallery read timed out once at 50 seconds and succeeded on retry. The retry and missing-state experience matters on the approved hosting plan. Full production latency, automated notification delivery, and multi-network hosted ingress were outside local validation.

## Release gates

1. Correct the two media assets and verify the pilot listings, prices, photos, and official branding with the listing owners. Do this through a separately approved change.
2. Approve the hosted topology. The tested design assumes direct Vercel ingress for Next.js and HTTPS to FastAPI. If an intervening proxy is required, verify a trusted client-address mechanism before enabling enquiries.
3. Name the CRM follow-up owner and agree the review cadence, lead retention, authorized access, and incident handling. Confirm that manual follow-up is acceptable for the pilot.
4. Approve the site origin and review indexing, maps disclosure, and the final production latency budget. Exact property pins remain private under the existing contract.

## Deployment sequence after approval

1. Pin the approved Git SHA and record the live backend, CRM bundle, and website versions. Back up the staging PostgreSQL database and verify restoration into an isolated target.
2. Verify migrations through 014 and the expected migration checksum. Apply 015 with database-owner credentials on the approved target. Check that the migration record exists and that the app role has the expected SELECT and INSERT privileges.
3. Provision a separate random `LEIA_ENQUIRY_RELAY_SECRET` of at least 32 bytes in the backend and web secret stores for that environment. Keep `LEIA_ENQUIRY_LOCAL_PREVIEW` off in hosted environments. Confirm managed Vercel system headers are available and set the server-only `LEIA_API_ORIGIN` to the approved HTTPS origin.
4. Release FastAPI and the existing Agent CRM web bundle first. Check health, public search/detail, staff sign-in, existing mobile API contracts, and owner/admin reads. Verify unsigned intake fails.
5. Release Next.js after the backend and CRM are healthy. In the approved environment, run a synthetic enquiry through the website, confirm receipt and an authorized CRM view, verify unauthorized denial and retry deduplication, and remove synthetic records only through the approved procedure. Before inviting pilot users, compare source quotas from two independent ingress addresses and observe error and latency rates.

## Rollback plan

1. Pause new enquiries by taking the website offline or reverting to an approved browse-only web version. Keep the signed backend and CRM reads available when they are healthy so staff can follow up on accepted requests.
2. If the backend must roll back too, record the count and latest timestamp of accepted enquiries through authorized access. Revert the backend and CRM bundle to the last compatible approved versions. Confirm existing search, detail and mobile contracts. Restore staff access to preserved leads through an approved recovery path if the older bundle lacks the panel.
3. Leave migration 015 and its rows in place. The prior application can coexist with the additive table. Dropping the table would lose enquiries. Reserve database restore for actual corruption and reconcile post-backup records as a separate operation.
4. If the relay key may have leaked, keep intake paused, rotate both sides together, and rerun the signed, unsigned and two-source quota checks before reopening.

## Interview preparation

- **Boundary.** The public client sends contact data to Next.js. FastAPI holds authoritative validation and persistence. Separate public and staff responses prevent accidental contact disclosure.
- **Fairness and security.** Derive the source from trusted ingress, sign it with the request body and property ID, reject stale or forged assertions, and rate-limit per source and phone. This avoids trusting arbitrary forwarded headers while keeping the raw address out of the database.
- **Durability.** Tie idempotency to a database key, and serialize the recent-duplicate check to avoid a race. The browser can safely retry an uncertain response.
- **Authorization.** The existing bearer session determines staff identity. The query checks property ownership or admin role each time, independent of which controls the CRM shows.
- **Testing.** Verify the relay in unit tests, exercise consent, persistence, races, and ownership against real disposable PostgreSQL, and submit synthetic records through the actual browser path. Separately test upgrade compatibility and report production-only checks as release gates.
