# Owner OS read-only summary endpoint

LEIA exposes four aggregate counts to Owner OS, the owner's monitoring console. The design follows
the Leela's Kitchen Owner OS integration (same token handling, rotation, rate limit, provenance and
privacy rules). The Owner OS side of the contract is `docs/integrations/leia-contract.md` in the
Owner OS repository.

| Piece | Location |
|---|---|
| Route, auth, limits, queries | `backend/owner_os_summary.py`, mounted in `backend/main.py` |
| Tests | `backend/tests/test_owner_os_summary.py` |

## Endpoint

`GET /internal/owner-os/v1/summary` (not in the OpenAPI schema)

```json
{
  "contract_version": "1.0",
  "system_id": "leia",
  "generated_at": "2026-12-07T00:19:31Z",
  "business_date": "2026-12-07",
  "timezone": "Asia/Kolkata",
  "health": {"status": "healthy", "components": {"database": "healthy"}},
  "properties": {"total": 12, "approved": 7, "approved_available": 4},
  "enquiries": {"today_total": 5},
  "data_environment": "synthetic"
}
```

| Field | SQL |
|---|---|
| `properties.total` | `count(*)` over `public.properties` (every status and availability) |
| `properties.approved` | `status = 'approved'` |
| `properties.approved_available` | `status = 'approved' AND availability = 'available'`, the same "published" rule LEIA uses for customer search |
| `enquiries.today_total` | `public.property_enquiries` with `created_at` in `[00:00, 24:00)` of the current Asia/Kolkata day |

Only counts, statuses and a date leave LEIA. No property, enquiry, user or row identifier, name,
phone number, email, owner detail, message or location is read into the response.

## Security

- **Dedicated credential.** `OWNER_OS_TOKEN_SHA256` holds SHA-256 hashes (hex) of the service tokens,
  never the tokens: `primary:<64 hex>` or two comma-separated entries during rotation. The presented
  token is hashed and compared with every entry using `hmac.compare_digest`, without early exit.
  Staff and customer JWTs do not match, and the service token is not a JWT, so `get_current_user`
  rejects it on every other route.
- **Fails closed.** Missing, malformed, duplicate or more than two entries, or an unknown
  `OWNER_OS_DATA_ENVIRONMENT`, return `503` for every request. The rest of the API is unaffected.
- **HTTPS.** Plain HTTP is refused (`403`) unless both the client and the requested host are loopback
  (local development). Behind a TLS proxy, `X-Forwarded-Proto: https` is honoured, so production must
  sit behind a proxy that sets it and does not pass a client-supplied value through.
- **Rate limit.** 60 requests per minute per token id through the shared database limiter
  (`rate_limits.consume`), `429` with `Retry-After`. If the limiter store is unavailable the endpoint
  answers `503` rather than serving unlimited.
- **Bounded database work.** One `READ ONLY` transaction with `SET LOCAL statement_timeout = '2s'`:
  one `count(*) FILTER` statement over `properties` and one count over `property_enquiries` inside a
  savepoint. A timed-out or failed properties count returns `503` (`Retry-After: 5`). A failed
  enquiry count omits `enquiries` and reports `health.status = "degraded"`; it is never sent as zero.
- **Response hygiene.** `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, GET only
  (other methods `405`). Errors are `{"error": {"code", "message"}}` with fixed messages.
- **Logs.** One JSON line per request on `leia.owner_os`: method, path, status, latency and token id.
  Never the `Authorization` header, a token or a hash.

## Configuration

| Variable | Meaning |
|---|---|
| `OWNER_OS_TOKEN_SHA256` | `id:hash[,id:hash]`. Unset = endpoint disabled (503) |
| `OWNER_OS_DATA_ENVIRONMENT` | `synthetic`, `staging` or `production`. Echoed as `data_environment`; Owner OS shows LIVE only for `production` and UNVERIFIED when absent |

Generate a token and its hash locally (Python):

```python
import hashlib, secrets
token = secrets.token_urlsafe(32)                       # give to Owner OS as LEIA_SERVICE_TOKEN
print(token, "primary:" + hashlib.sha256(token.encode()).hexdigest())   # hash goes to LEIA
```

Rotation: add `next:<new hash>` beside the current entry and restart LEIA, switch Owner OS to the new
token, then remove the old entry and restart LEIA again. The old token then gets `401`.

## Query performance and the deferred enquiry index

`property_enquiries` has no index that starts with `created_at` (its two indexes start with
`property_id`). The deferred-index decision stands: no migration was added. The cost was measured on
a disposable local PostgreSQL 18 database with invented rows, enquiries spread evenly over all
properties and about 1,000 days. Figures are server-side execution times (`EXPLAIN ANALYZE`, median
of 15 runs, warm cache), so they exclude connection setup.

| Properties | Enquiries (all time) | Properties count | Today's enquiry count | Enquiry plan |
|---:|---:|---:|---:|---|
| 1,000 | 10,000 | 0.2 ms | 1.9 ms | sequential scan |
| 10,000 | 100,000 | 2.2 ms | 14.5 ms | sequential scan |
| 50,000 | 1,000,000 | 15.9 ms | 221 ms | parallel sequential scan |
| 100,000 | 3,000,000 | 32.3 ms | 722 ms | parallel sequential scan (some reads from disk) |
| 100,000 | 3,000,000, with a `created_at` index (perf database only) | 33.8 ms | 0.2 ms | index-only scan |

What this means:

- The enquiry count is a sequential scan, so its cost grows with the **total** number of enquiries
  ever stored, not with today's. The properties count uses the existing `(status, availability)` index
  and stays cheap.
- At today's volume (hundreds to a few thousand enquiries) both queries take a few milliseconds.
  With Owner OS's 30-second cache that is about two scans a minute per console.
- The 2-second statement timeout is reached only far beyond the measured sizes. If it ever is, the
  endpoint stays up: `enquiries` is omitted and health becomes degraded.
- **Scalability limit.** The enquiry count grows roughly linearly: about 0.24 ms per thousand stored
  enquiries here, so it would hit the 2-second timeout at around 8 million rows on this workstation,
  and sooner on a smaller instance or a cold cache. Plan the index before the table reaches about
  1 million rows (about 0.2 s here), or as soon as the endpoint's latency becomes visible. Add it (in a separate, reviewed migration,
  built with `CREATE INDEX CONCURRENTLY` outside the migration transaction):
  `CREATE INDEX CONCURRENTLY property_enquiries_created_at ON public.property_enquiries (created_at);`

## Local verification (synthetic data only)

```powershell
cd D:\LEIA-OwnerOS\backend
# Disposable loopback PostgreSQL with an empty database named leia_owner_os_test
$env:TEST_DATABASE_URL = "postgresql://postgres@127.0.0.1:55432/leia_owner_os_test"
.venv\Scripts\python.exe -m pytest tests\test_owner_os_summary.py
```

The test module refuses any database not named `leia_owner_os_test`, any non-loopback host (via
`tests/conftest.py`) and any database that already has tables, and seeds only invented rows. The
Groq client is never called; tests set a placeholder `GROQ_API_KEY`.

## Production blockers

- Owner OS must be pointed only at a LEIA deployment configured with
  `OWNER_OS_DATA_ENVIRONMENT=production` before its figures may be presented as real.
- Tokens must be issued and stored through each side's secret store, never committed or pasted.
- The TLS proxy must set `X-Forwarded-Proto` and strip client-supplied copies.
- Decide on the `created_at` index before enquiry volume reaches the limit above.
