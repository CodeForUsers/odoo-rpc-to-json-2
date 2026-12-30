# Changelog

All notable changes to `odoo-rpc-to-json-2` are documented in this file.

## [2.2.0] - 2026-12-30

Marketing version `2.2.0`. On Odoo 17 the technical module version is `17.0.18.2.2`. Every series uses the same technical suffix `18.2.2`. Odoo 17 rejects versions with more than three numbers after the series.

### Breaking changes (migrating from 2.1.0)

- `create` requires `vals_list`.
- Recordset results are always returned as a list of ids.
- JSON-RPC password authentication is disabled unless `jsonrpc2.allow_password_auth` is enabled.
- A global ORM allowlist applies, and technical models are denied unless listed on the key.
- Documentation moved to authenticated `/jsonrpc2/...` routes and requires a Bearer API key.
- `POST /json/2` requires `Content-Type: application/json`. Missing or other media types return HTTP 415.
- Existing API keys keep working.

### Added

- REST contract aligned with Odoo 19 `/json/2`: body with `ids`, `context` and kwargs; `create` requires `vals_list`; recordsets are always returned as a list of ids.
- Global allowlist of public ORM methods (`get_public_method` plus the module list). A key can only restrict that list.
- Optional acceptance of native `res.users.apikeys` with scope `rpc`, in addition to module `jrpc2_` keys.
- Per-key rate-limit counters, `api_key_id` on logs, and authenticated documentation routes under `/jsonrpc2/`.
- CI workflow for the 17.0 branch.
- Upgrade warning on the Apps description, module manifest, authenticated docs page and README.
- Migration `migrations/17.0.18.2.2/end-migrate.py` assigns the JSON-RPC user group to existing internal users.

### Changed

- Odoo 17 views use `invisible` expressions instead of `attrs`. Tree views and `view_mode` `tree,form` are kept.
- Key `create` uses `@api.model_create_multi`.
- Password authentication uses `res.users.authenticate(db, login, password, user_agent_env)` and is disabled by default.
- `base.group_user` implies the JSON-RPC user group. The user group no longer implies `base.group_user`.
- CORS is sent only for origins listed in `jsonrpc2.cors_origins`.
- Database selection is limited to names allowed by dbfilter. `list_dbs(force=True)` is not used.
- Client IP is taken only from `remote_addr`.
- `UserError` and `ValidationError` on REST return 422.
- Unmatched `/json/2` routes return a JSON 404.

### Security

- No `cr.commit()` on the authentication path. `last_used` is updated at most once per minute.
- Inactive users are rejected after the key or password is validated.
- Technical models are denied unless the key lists them explicitly.
- Client context cannot enable `su` or change `uid`.
- Logs are read-only. Managers see all logs; users see only their own.
- `key_hash` is restricted to `base.group_system`.
- Rate-limit increments use `SELECT ... FOR UPDATE` (`consume_rate_limit`).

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
