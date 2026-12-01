# Hayaa public-read endpoint design

## Intent

Let a Cleanplex instance read community consensus claims without linking an
account or signing requests, while keeping writes, identity, quotas and abuse
controls on the service. The endpoint ships in the Hayaa service (the separate
`cleanplex-sync` service), not in this repository; this document is the contract
the client will consume.

## Goals

- Anonymous `POST /api/v1/public/pull` with the same content-key/version request
  shape as the signed `/api/v1/pull`.
- Return only consensus-safe claims: `accepted` and `clean`, never `candidate`,
  `disputed`, `rejected`, submitter ids or raw votes.
- Keep delta behaviour: one version per title, unchanged titles omitted.
- Rate-limit by client address and cap request size/keys; no enumeration and no
  write paths.
- Let Cleanplex run in read-only community mode with no sign-in, and switch back
  to signed mode for pushes and verification later.

## Non-goals

- No anonymous writes, votes, verification or media descriptors.
- No user accounts, emails or submitter identities in the response.
- No catalogue browsing endpoint; callers must already know a content key.

## Request

```http
POST /api/v1/public/pull
Content-Type: application/json
User-Agent: Cleanplex/<version>

{
  "have": {
    "<content_key>": "<version held, or empty for none>",
    ...
  }
}
```

Limits: at most 500 keys, 256 KB body. The key is the same content key the
signed pull uses; the value is the last version the client holds.

## Response

Same envelope as `/api/v1/pull`, with private fields removed:

```json
{
  "views": {
    "<same content_key>": {
      "version": "4",
      "claims": [
        {
          "claim_id": "opaque-id",
          "start": 123.4,
          "end": 130.0,
          "labels": ["FEMALE_BREAST_EXPOSED"],
          "category": "nudity",
          "severity": "high",
          "status": "accepted",
          "basis": "both",
          "machine": {"nudenet": 0.97, "siglip": 0.91}
        }
      ],
      "complete": true
    }
  }
}
```

- `status` is always `accepted`; a title with `clean: true` has no claims and at
  least two clean scans.
- No `submitted_by`, vote counts, device labels or internal ids beyond
  `claim_id` (needed so the client can keep local overrides).
- Claims are ordered by `start`.

## Abuse and privacy controls

- Token bucket per client IP: 60 requests/minute, 10,000 title keys/day.
- Reject bodies over 500 titles or 256 KB with `413`/`422`.
- Return `429` with `Retry-After` when limited; never retry internally.
- No endpoint lists titles or maps content keys to public ids.
- Content keys are opaque hashes; a caller who has the same file can compute
  one, which is accepted because it reveals no title, path or account.
- Access logs keep only method, path, status and timing; no bodies.

## Service implementation (separate repo)

1. Add an unauthenticated route next to the signed pull route, reusing the
   consensus query and response serializer.
2. Filter to `status == accepted` and `clean` titles; drop supporter/rejecter
   fields in the public serializer.
3. Add the IP token bucket (middleware or route dependency) and size caps.
4. Add an OpenAPI entry and a health check; deploy behind the same TLS host.
5. Keep the signed `/api/v1/pull` unchanged so linked instances lose nothing.

## Client implementation (this repo)

1. `hayaa.py`: add `public_pull(pairs)` using a plain `httpx.AsyncClient`, the
   same content-key map and response validator as the signed path, with a
   `Cleanplex/<version>` User-Agent and a bounded timeout.
2. `hayaa_sync`: add `hayaa_public_read` setting (default `1` in this fork).
   When set, pull through `public_pull` and skip push/verify/outbox work; when
   unset and linked, use the existing signed path.
3. Store public claims in `hayaa_claims` exactly like signed claims; the apply
   matrix, local overrides and verifier stay unchanged.
4. UI: show “Community: read-only · last pull …” with no sign-in prompt. A link
   to the Hayaa account page remains optional for users who want to contribute.
5. Add tests with an `httpx.MockTransport` for the public envelope, invalid
   ranges, oversized payloads and a `429` response.

## Rollout

- Deploy the service endpoint first; it is additive.
- Ship the client behind `hayaa_public_read=1`; if the endpoint returns `404`,
  log once and fall back to the linked path (or cache-only when unlinked).
- No upstream GitHub issue or PR is part of this design.
