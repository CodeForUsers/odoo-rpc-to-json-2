# JSON/2 API for Odoo 17.0

JSON/2 REST API and JSON-RPC 2.0 compatibility layer for **Odoo 17.0 Community**.

[![Tests](https://github.com/CodeForUsers/odoo-rpc-to-json-2/actions/workflows/test.yml/badge.svg?branch=17.0)](https://github.com/CodeForUsers/odoo-rpc-to-json-2/actions/workflows/test.yml?query=branch%3A17.0)
[![Odoo](https://img.shields.io/badge/Odoo-17.0-875A7B.svg)](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/17.0)
[![License: LGPL v3](https://img.shields.io/badge/License-LGPL%20v3-blue.svg)](LICENSE)
[![Website](https://img.shields.io/badge/website-carreres.es-0f766e.svg)](https://carreres.es)

> **Warning:** upgrading from 2.1.0 keeps existing API keys, but clients written for 2.1.0 fail until they send the 2.2.0 contract. See [Migrating from 2.1.0](#migrating-from-210).

The REST contract follows Odoo 19 `/json/2`: `ids`, `context`, method kwargs, `vals_list` for `create`, and list responses for recordsets. This module is **not** a byte-for-byte copy of Odoo 19. It adds API keys with restrictions, rate limits, audit logs and authenticated documentation. Password authentication on `/jsonrpc2` is **disabled by default**.

Use the branch that matches your Odoo series:

| Odoo | Branch | Module version |
|---|---|---|
| 16.0 | [16.0](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/16.0) | `16.0.18.2.2.0` |
| 17.0 | [17.0](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/17.0) | `17.0.18.2.2` |
| 18.0 | [18.0](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/18.0) | `18.0.2.2.0` |

Marketing version: **2.2.0**. Odoo 17 rejects versions with more than three numbers after the series, so the technical version is `17.0.18.2.2`.

---

## Features

| Feature | Details |
|---|---|
| REST endpoint | `POST /json/2/<model>/<method>` |
| JSON-RPC 2.0 | `POST /jsonrpc2` with `api_key` in `params` |
| Bearer auth | `Authorization: Bearer <api_key>` (scheme is case-insensitive) |
| Database selection | `request.db`, or `X-Odoo-Database` / `params.db` only if the name is allowed by dbfilter |
| Key storage | SHA-256 hashes, never plaintext |
| Model / method restrictions | Per key; methods cannot expand the global public ORM allowlist |
| Technical models | `ir.*`, `jsonrpc2.*`, `bus.*` and infrastructure models are denied unless listed on the key |
| IP allowlist | CIDR supported; client IP is `remote_addr` only |
| Rate limiting | Counted per API key |
| CORS | Only origins listed in `jsonrpc2.cors_origins` (empty = no CORS headers) |
| Docs | Authenticated routes under `/jsonrpc2/` |
| Audit logs | Duration, IP, user, API key, daily cleanup cron |

---

## Installation

1. Place `odoo_rpc_to_json_2` on the Odoo 17 addons path.
2. Update the app list and install **JSON/2 API**.
3. Internal users receive the JSON-RPC 2.0 User group. Managers can administer all keys.

No extra Python packages are required. The module depends only on `base`.

---

## Migrating from 2.1.0

Upgrade the module so Odoo runs the `17.0.18.2.2` migration. Integrators must adapt to these contract changes:

- `create` requires `vals_list` (a list of objects). A flat field dict is rejected.
- Recordset results are always a list of ids.
- JSON-RPC password authentication is disabled unless `jsonrpc2.allow_password_auth` is set to `True` or `1`.
- ORM methods are restricted to the global public allowlist. Technical models (`ir.*`, `jsonrpc2.*`, `bus.*` and infrastructure models) are denied unless listed on the key.
- Documentation moved to authenticated `/jsonrpc2/...` routes and requires a Bearer API key.
- `POST /json/2` requires `Content-Type: application/json` (optional charset). A missing or non-JSON Content-Type returns HTTP 415.
- Existing API keys keep working. No key rotation is required.

---

## Generate an API key

1. Open **JSON-RPC 2.0 › Generate API Key**.
2. Non-managers can only create keys for themselves. The key form `user_id` is read-only.
3. Copy the key immediately. It is shown once.

Optional system parameters:

- `jsonrpc2.allow_password_auth`: set to `True` or `1` to allow `/jsonrpc2` login/password. Disabled by default.
- `jsonrpc2.cors_origins`: comma-separated allowed browser origins.
- `jsonrpc2.log_retention_days`: audit log retention (default 30).

---

## REST: `POST /json/2/<model>/<method>`

Headers:

| Header | Value |
|---|---|
| `Content-Type` | `application/json` |
| `Authorization` | `Bearer <YOUR_API_KEY>` |
| `X-Odoo-Database` | allowed database name, required when several databases are exposed |

Odoo loads addon routes only after it has selected a database. On a multi-db instance, use a hostname `dbfilter` (`%d` / `%h`), a monodb deployment, or an existing session. `X-Odoo-Database` is then checked against that filtered list.

Body object:

- `ids`: list of integers (default `[]`)
- `context`: object (default `{}`). `su` and `uid` are ignored.
- remaining keys are method kwargs

`create` requires `vals_list` (list of objects). A flat field dict is rejected.

Recordset results are **always** returned as a list of ids.

HTTP codes: 200, 400 invalid JSON, 401 auth, 403 forbidden/private, 404 missing model/method, 415 missing or non-JSON Content-Type, 422 user/validation/bind errors, 429 rate limit.

### search_read

```bash
curl -X POST https://your-odoo.com/json/2/res.partner/search_read \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer jrpc2_your_key_here" \
  -H "X-Odoo-Database: your_db" \
  -d '{
    "domain": [["is_company", "=", true]],
    "fields": ["name", "email"],
    "limit": 5,
    "context": {}
  }'
```

### create

```bash
curl -X POST https://your-odoo.com/json/2/res.partner/create \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer jrpc2_your_key_here" \
  -H "X-Odoo-Database: your_db" \
  -d '{
    "vals_list": [{"name": "Integration Partner S.L.", "email": "api@integration.com"}],
    "context": {}
  }'
```

### write

```bash
curl -X POST https://your-odoo.com/json/2/res.partner/write \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer jrpc2_your_key_here" \
  -d '{"ids": [42], "vals": {"phone": "+34 600 000 000"}}'
```

Unmatched `/json/2` paths return a JSON 404: `Did you mean POST /json/2/<model>/<method>?`

Native `res.users.apikeys` with scope `rpc` are accepted after module `jrpc2_` keys. Module key restrictions (IP, models, methods, rate limit) apply only to module keys.

---

## JSON-RPC 2.0: `POST /jsonrpc2`

Send `api_key` inside `params`. `@api.model` methods receive `args` as-is, so `search_read` with `"args": [[]]` works. Record methods require a list of ids as `args[0]`.

```bash
curl -X POST https://your-odoo.com/jsonrpc2 \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "method": "call",
    "id": 1,
    "params": {
      "db": "your_db",
      "api_key": "jrpc2_your_key_here",
      "model": "res.partner",
      "method": "search_read",
      "args": [[]],
      "kwargs": {"fields": ["name"], "limit": 5}
    }
  }'
```

Batch requests are limited to 50 items.

---

## Documentation endpoints

These routes require a valid Bearer API key:

- `GET /jsonrpc2/docs` — local HTML page, no CDN
- `GET /jsonrpc2/schema/<model>`
- `GET /jsonrpc2/models`
- `GET /jsonrpc2/openapi.json`
- `GET /jsonrpc2/postman_collection.json`

---

## Tests

```bash
odoo-bin -d your_test_db -i odoo_rpc_to_json_2 --test-enable --stop-after-init --workers=0
```

---

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

---

## License

LGPL-3. See [LICENSE](LICENSE).

Maintainer: David Carreres Gómez ([carreres.es](https://carreres.es), <david@carreres.es>)
