# Public Nearby Places rollout

The Next.js property detail page uses an explicit category selection (no automatic paid lookups). The new public GET endpoint only accepts the five existing categories and approved, available listings. Exact property coordinates remain server-side; Google Maps directions contain the destination only. The existing authenticated Android endpoint is unchanged.

## Enablement (owner-controlled)
- Deploy with `LEIA_PUBLIC_NEARBY_ENABLED=false` first.
- Use a separate server-only `LEIA_PUBLIC_GOOGLE_PLACES_API_KEY` restricted to Places API and the production server where supported. Never put it in the web or mobile bundle.
- Configure Google Cloud provider-side quotas and budget alerts before enablement. Alerts are not a hard spending cap.
- Set `LEIA_PUBLIC_NEARBY_DAILY_LIMIT=100` (allowed range 1–1000); each public request uses at most one Places request. This is a rolling 24-hour quota window beginning with the first counted request, not a midnight reset or a currency cap. Per-IP 8/minute and 25/day, global 15/minute. Quotas use the existing shared PostgreSQL limiter and fail closed. This controls public requests only, not the separate authenticated Places key.
- Verify trusted ingress forwards actual client IP and strips untrusted forwarding headers. Enable the feature in the API service and redeploy only after approval.
- Use synthetic/mocked responses for CI; do not call paid APIs from automation.

## Acceptance on approved properties
Check mobile and desktop category selection, names, address, Google attribution, destination links, missing pin, empty category, timeout, quota exceeded, upstream error and withdrawn property. Confirm private coordinates and keys are never sent to browsers. Verify Google Cloud quota/attribution configuration and confirm the public website against all three real listings after explicit production approval. Exact walking distances and conversational nearby search are not part of this first public release.
