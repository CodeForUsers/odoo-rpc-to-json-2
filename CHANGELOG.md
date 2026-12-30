# Changelog

All notable changes to `odoo-rpc-to-json-2` are documented in this file.

## [2.2.0] - 2026-12-30

Marketing version `2.2.0`. On Odoo 16 the technical module version is `16.0.18.2.2`, so an existing install of `18.0.2.1.0` is treated as an upgrade. Every series uses the same technical suffix `18.2.2`.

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
- Global ORM allowlist combined with `get_public_method`. Keys can only restrict methods.
- Per-key rate-limit counters, independent from the audit log.
- `api_key_id` on `jsonrpc2.api.log`.
- Optional acceptance of native `res.users.apikeys` when that model exists.
- Authenticated documentation routes under `/jsonrpc2/` (`docs`, `schema`, `models`, `openapi.json`, `postman_collection.json`).
- JSON 404 catch-all for unmatched `/json/2` paths.
- CI workflow for the 16.0 branch.
- Upgrade warning on the Apps description, module manifest, authenticated docs page and README.

### Changed

- Database selection uses `request.db` and the filtered database list. `list_dbs(force=True)` is no longer used.
- Client IP is taken only from `remote_addr`.
- CORS is disabled by default; allowed origins come from `jsonrpc2.cors_origins`.
- Password authentication on `/jsonrpc2` is disabled unless `jsonrpc2.allow_password_auth` is enabled.
- Rate-limit increments use `SELECT ... FOR UPDATE`.
- `last_used` is updated at most once every 60 seconds, without an explicit `cr.commit()` on the authentication path.
- `base.group_user` implies the JSON-RPC user group. The JSON-RPC group no longer implies `base.group_user`.

### Security

- Technical models (`ir.*`, `jsonrpc2.*`, `bus.*` and infrastructure models) are denied unless listed on the key and allowed by ACL.
- Client context cannot enable `su` or change `uid`.
- Inactive users receive a generic 401.
- `key_hash` is restricted to `base.group_system`.
- A non-manager can only generate keys for themselves and cannot reassign `user_id`.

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
