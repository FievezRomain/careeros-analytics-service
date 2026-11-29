# CareerOS Analytics Service

Produce privacy-conscious aggregates and operational metrics for the job-search journey.

## Scope

- **Owns:** Minimized lifecycle observations and derived reporting data.
- **Inputs:** Owned recommendation events, minimized application status events and authorized funnel queries.
- **Outputs:** Aggregated indicators without raw CV or application content.
- **Dependencies:** versioned events from operational services.

## Safety baseline

This public repository must never contain secrets, real resumes, real applications or personal data. External communication and application submission always require explicit user approval.

## Documentation

See [docs/overview.md](docs/overview.md) and the central [CareerOS workspace](https://github.com/FievezRomain/careeros-workspace).

## Local development

```powershell
uv sync --locked --all-groups
Copy-Item .env.example .env
uv run uvicorn careeros_analytics.bootstrap:create --factory --no-access-log
```

Configure a dedicated Analytics PostgreSQL database and the trusted OpenID
Connect issuer. Startup applies and verifies the owned schema. Run
`uv run pytest` locally or set `TEST_ANALYTICS_DATABASE_URL` to a disposable
PostgreSQL database ending in `_test` to exercise the production adapter.

## License

Apache-2.0.