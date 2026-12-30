# Changelog

All notable changes to `odoo-rpc-to-json-2` are documented in this file.

## [2.2.0] - 2026-12-30

Marketing version `2.2.0`. On Odoo 18 the technical module version is `18.0.18.2.2`, which upgrades existing installs of `18.0.2.1.0` and `18.0.2.2.0`. Every series uses the same technical suffix `18.2.2`.

### Breaking changes (migrating from 2.1.0)

- `create` requires `vals_list`.
- Recordset results are always returned as a list of ids.
- JSON-RPC password authentication is disabled unless `jsonrpc2.allow_password_auth` is enabled.
- A global ORM allowlist applies, and technical models are denied by default.
- Documentation moved to authenticated `/jsonrpc2/...` routes and requires a Bearer API key.
- `POST /json/2` requires `Content-Type: application/json` (optional charset is accepted). Missing or other media types return HTTP 415.
- Existing API keys keep working.

### Added

- REST contract aligned with Odoo 19: body with `ids`, `context` and kwargs; `create` requires `vals_list`; recordsets are always serialized as a list of ids.
- Database resolution through `dbfilter` / `request.db`, without `list_dbs(force=True)`.
- Global ORM allowlist based on `get_public_method`. Keys can only restrict methods.
- Per-key rate-limit counters, independent from the audit log and incremented atomically with `SELECT ... FOR UPDATE`.
- Migration `migrations/18.0.18.2.2/end-migrate.py` assigns the JSON-RPC 2.0 User group to internal users.
- `api_key_id` on `jsonrpc2.api.log`.
- Optional acceptance of native `res.users.apikeys` when that model exists.
- System parameters `jsonrpc2.allow_password_auth` (disabled by default) and `jsonrpc2.cors_origins`.
- Documentation endpoints under `/jsonrpc2/*`, protected with Bearer authentication.
- CI workflow for the 18.0 branch.
- Upgrade warning on the Apps description, module manifest, authenticated docs page and README.

### Changed

- Odoo 18 views use `invisible` expressions, `<list>` views and `view_mode` `list,form`.
- Key `create` uses `@api.model_create_multi`.
- Password authentication on Odoo 18 uses `authenticate(db, credential, user_agent_env)`.
- `base.group_user` implies the JSON-RPC user group. The JSON-RPC group no longer implies internal user.
- Manager logs are read-only. Each user sees only their own logs.
- `last_used` is updated at most once every 60 seconds, without `cr.commit()` on the authentication path.
- Documentation, OpenAPI, Postman and the static description reflect the current contract and security model.

### Removed

- CORS `*` and Swagger loaded from a CDN.
- Cron call counter, which no longer exists on Odoo 18.
- Password authentication enabled by default.

## [1.0.1] - 2026-05-23

### Added

- Module description and texts available in English and Spanish, aligned with the `/json/2` and `/jsonrpc2` endpoints and the implemented security model.

### Fixed

- Minor code, view and documentation corrections with no public API or data-model changes.

## [1.0.0] - 2026-05-22

### Added

- First stable release of `odoo_rpc_to_json_2`.
- REST endpoint `POST /json/2/<model>/<method>` with Bearer authentication and optional `X-Odoo-Database`.
- JSON-RPC 2.0 endpoint `POST /jsonrpc2`.
- SHA-256 API keys, expiry, private-method blocking, admin UI, audit logs and JSON error responses.
- README with `curl` examples for `/json/2` and `/jsonrpc2`.
