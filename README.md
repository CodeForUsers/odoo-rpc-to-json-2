# JSON/2 API for Odoo 18.0

JSON/2 REST API and JSON-RPC 2.0 compatibility layer for **Odoo 18.0 Community**.

[![Tests](https://github.com/CodeForUsers/odoo-rpc-to-json-2/actions/workflows/test.yml/badge.svg?branch=18.0)](https://github.com/CodeForUsers/odoo-rpc-to-json-2/actions/workflows/test.yml?query=branch%3A18.0)
[![Odoo](https://img.shields.io/badge/Odoo-18.0-875A7B.svg)](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/18.0)
[![License: LGPL v3](https://img.shields.io/badge/License-LGPL%20v3-blue.svg)](LICENSE)
[![Website](https://img.shields.io/badge/website-carreres.es-0f766e.svg)](https://carreres.es)

> **Warning:** upgrading from 2.1.0 keeps existing API keys, but clients written for 2.1.0 fail until they send the 2.2.0 contract. See [Migrating from 2.1.0](#migrating-from-210).

The REST contract follows Odoo 19 `/json/2`: `ids`, `context`, method kwargs, `vals_list` for `create`, and list responses for recordsets. This module is **not** a byte-for-byte copy of Odoo 19. It adds API-key restrictions, audit logs, rate limiting and documentation endpoints that Odoo 19 does not expose in the same way.

Use the branch that matches your Odoo series:

| Odoo | Branch | Module version |
|---|---|---|
| 16.0 | [16.0](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/16.0) | `16.0.18.2.2` |
| 17.0 | [17.0](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/17.0) | `17.0.18.2.2` |
| 18.0 | [18.0](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/18.0) | `18.0.18.2.2` |

Marketing version: **2.2.0**. Every branch uses the same technical suffix `18.2.2`. The default GitHub branch is `18.0`.

---

## Features

| Feature | Details |
|---|---|
| REST endpoint | `POST /json/2/<model>/<method>` |
| JSON-RPC 2.0 | `POST /jsonrpc2` with `api_key` in `params` |
| Bearer auth | `Authorization: Bearer <api_key>` |
| Multi-DB | Database names are accepted only when allowed by Odoo `dbfilter` |
| SHA-256 keys | Raw keys are shown once and stored as hashes |
| Model / method restrictions | Keys can only restrict the global ORM allowlist |
| IP allowlists | Compared against `request.httprequest.remote_addr` |
| Rate limiting | Counted per API key |
| CORS | Off by default; enable with `jsonrpc2.cors_origins` |
| Docs | `/jsonrpc2/docs`, `/jsonrpc2/schema/<model>`, `/jsonrpc2/models`, OpenAPI and Postman, all requiring a Bearer key |
| Password auth | Disabled unless `jsonrpc2.allow_password_auth` is `True` or `1` |

---

## Installation

1. Place `odoo_rpc_to_json_2` on the Odoo 18 addons path.
2. Update the app list and install **JSON/2 API**.
3. Internal users receive the JSON-RPC 2.0 User group. Managers can administer all keys.

No extra Python packages are required. On Odoo 18 the technical module version is `18.0.18.2.2`. Existing installs of `18.0.2.1.0` and `18.0.2.2.0` upgrade to this version.

---

## Migrating from 2.1.0

- `create` requires `vals_list` (a list of dictionaries). A flat `vals` object is rejected.
- Recordset results are always a JSON list of ids.
- JSON-RPC password authentication is disabled unless `jsonrpc2.allow_password_auth` is `True` or `1`.
- A global ORM allowlist applies to every call. Technical models (`ir.*`, `jsonrpc2.*`, `bus.*`, infrastructure) are denied by default. A key's `allowed_methods` can only restrict that allowlist.
- Documentation endpoints moved to `/jsonrpc2/...` and require a Bearer API key.
- `POST /json/2/<model>/<method>` requires `Content-Type: application/json` (optional charset is accepted). Missing or other media types return HTTP 415.
- Existing API keys keep working.

---

## Generate an API key

1. Open **JSON-RPC 2.0 › Generate API Key**.
2. Non-managers can only create keys for themselves. Managers may choose another user.
3. Optionally set expiry, allowed models, allowed methods, allowed IPs and rate limits.
4. Copy the key immediately. It is displayed once.

Archive a key to revoke it.

---

## REST: `/json/2/<model>/<method>`

Headers:

| Header | Value |
|---|---|
| `Content-Type` | `application/json` |
| `Authorization` | `Bearer <YOUR_API_KEY>` |
| `X-Odoo-Database` | `<your_db>` when several filtered databases exist |

Odoo loads addon routes only after it has selected a database. On a multi-db instance, use a hostname `dbfilter` (`%d` / `%h`), a monodb deployment, or an existing session. `X-Odoo-Database` is then checked against that filtered list.

The body is a JSON object:

- `ids`: list of integers, default `[]`
- `context`: object, default `{}`
- remaining keys are method kwargs

`@api.model` methods must not receive `ids`. `create` requires `vals_list` (a list of dictionaries).
If the ORM returns a recordset, the HTTP response is always a JSON list of ids.

### Search and read

```bash
curl -X POST https://your-odoo.com/json/2/res.partner/search_read \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer jrpc2_your_key_here" \
  -H "X-Odoo-Database: your_db" \
  -d '{
    "domain": [["is_company", "=", true]],
    "fields": ["name", "email", "phone"],
    "limit": 5,
    "context": {}
  }'
```

### Create

```bash
curl -X POST https://your-odoo.com/json/2/res.partner/create \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer jrpc2_your_key_here" \
  -H "X-Odoo-Database: your_db" \
  -d '{
    "vals_list": [
      {"name": "Integration Partner S.L.", "email": "api@integration.com", "is_company": true}
    ],
    "context": {}
  }'
```

### Write

```bash
curl -X POST https://your-odoo.com/json/2/res.partner/write \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer jrpc2_your_key_here" \
  -H "X-Odoo-Database: your_db" \
  -d '{
    "ids": [42],
    "vals": {"phone": "+34 600 000 000"}
  }'
```

### Unlink

```bash
curl -X POST https://your-odoo.com/json/2/res.partner/unlink \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer jrpc2_your_key_here" \
  -H "X-Odoo-Database: your_db" \
  -d '{"ids": [42]}'
```

Typical HTTP codes: `200` success, `400` invalid JSON, `401` auth failure, `403` ACL / allowlist / IP, `404` missing model or method, `415` missing or non-JSON Content-Type, `422` validation or bad arguments, `429` rate limit.

Unmatched `/json/2` paths return a JSON 404.

---

## JSON-RPC 2.0: `/jsonrpc2`

Send the API key in `params.api_key`. Password authentication is disabled by default.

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

`@api.model` methods receive `args` as-is, so `search_read` with `"args": [[]]` is valid.
Record methods require a list of ids as `args[0]`. Batch requests are limited to 50 items.

---

## Documentation endpoints

These routes require a valid Bearer API key:

- `GET /jsonrpc2/docs`
- `GET /jsonrpc2/schema/<model>`
- `GET /jsonrpc2/models`
- `GET /jsonrpc2/openapi.json`
- `GET /jsonrpc2/postman_collection.json`

---

## Security notes

- Database names from `X-Odoo-Database` or JSON-RPC `params.db` are accepted only if they pass Odoo database filtering. The module never calls `list_dbs(force=True)`.
- If `list_db` is disabled, error messages do not enumerate database names.
- The ORM allowlist is global. A key's `allowed_methods` can only shrink that list.
- Models named `ir.*`, `jsonrpc2.*`, `bus.*` and infrastructure models are denied unless the key explicitly lists them and the user has ACL.
- Client context cannot set `uid` or enable superuser mode.
- CORS headers are omitted unless the request `Origin` is listed in `jsonrpc2.cors_origins`.
- Inactive users are rejected with a generic 401.

System parameters:

| Parameter | Default | Purpose |
|---|---|---|
| `jsonrpc2.allow_password_auth` | `False` | Enable login/password on `/jsonrpc2` |
| `jsonrpc2.cors_origins` | empty | Comma-separated allowed CORS origins |
| `jsonrpc2.log_retention_days` | `30` | Audit log retention |

---

## Tests

```bash
./odoo-bin -d your_test_db -i odoo_rpc_to_json_2 --test-enable --stop-after-init --workers=0
```

---

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

---

## License

LGPL-3. See [LICENSE](LICENSE).

Maintainer: David Carreres Gómez ([carreres.es](https://carreres.es), <david@carreres.es>)
