# CareerOS Analytics Service â€” service overview

## Responsibility

Produce privacy-conscious aggregates and operational metrics for the job-search journey.

## Data ownership

Owner-scoped lifecycle observations and derived reporting data.

## Interfaces

- Inputs: Minimized lifecycle events and authorized reporting queries.
- Outputs: Aggregated indicators without raw CV or application content.
- Dependencies: versioned events from operational services.

## V1-041 lifecycle ingestion

Trusted relays send structured event JSON to
`PUT /v1/internal/lifecycle-events/{eventId}`. Use an owner-bound bearer
whose subject and tenant match the envelope. Matching requires
`analytics:recommendations:ingest` and Application requires
`analytics:applications:ingest`. Grant these scopes only to trusted relay
identities acting for the owner. Propagate the event correlation as
`X-Correlation-ID`.

Forward existing `com.careeros.recommendation.created.v1` events from the
Matching outbox using each original event ID. Analytics retains the
recommendation and opportunity version references and discards snapshot
references and optional source fields after projection.

For application events, project from the authorized Application status
history at the relay boundary.

| Envelope field | Source |
| --- | --- |
| `id` and the request path | `transitionId` |
| `time` | `reportedAt` |
| `correlationid` | `correlationId` |
| `data` | Owner and tenant references, `applicationId`, `phase`, `position`, `previousStatus`, `status` and a correction reference when present |

Use type `com.careeros.application.status-recorded.v1` and source
`urn:careeros:application-service`. The closed Application projection
rejects notes, message content and reporting identities.

A successful commit returns 204. An identical effective fact returns 204
with `Idempotency-Replayed: true`. Conflicting reuse of an ID or a position
within the same application returns 409. Corrections retain their referenced
transition and sequence even if they arrive first. The relay can advance
its checkpoint after acknowledgment. Retry 503 or a transport failure with
the same ID and payload, with bounded backoff. Route permanent errors and
exhausted retries for authorized inspection using only the event ID,
correlation and failure code.

Configure the dedicated `ANALYTICS_DATABASE_URL` and trusted OIDC settings.
Apply migration 0001 before readiness. Keep the ledger while its reporting
data is retained to preserve replay identity. The migration runner's
`downgrade` removes the Analytics ledger and its observations.
Logs carry only service, correlation and response status.

## Reporting example

For one authorized user journey, the service can derive a funnel such as: 42 jobs analyzed, 12 shortlisted, 5 resumes validated, 3 applications submitted and 1 interview recorded. It stores the metric dimensions and aggregate counts, not the raw resume or application text.

## Contract rules

- APIs and events are versioned.
- Consumers must be idempotent where retries are possible.
- Correlation identifiers are propagated without logging sensitive payloads.
- Authorization and ownership are checked at the service boundary.

## Non-goals

This service does not absorb responsibilities owned by another CareerOS service. Cross-service workflows are coordinated through explicit contracts rather than shared databases.

## Security and privacy

Persist the minimum data required, record provenance, define retention, redact logs and use synthetic examples in this public repository.
