# JSON/2 API for Odoo 16.0

JSON/2 REST API and JSON-RPC 2.0 compatibility layer for **Odoo 16.0 Community**.

[![Tests](https://github.com/CodeForUsers/odoo-rpc-to-json-2/actions/workflows/test.yml/badge.svg?branch=16.0)](https://github.com/CodeForUsers/odoo-rpc-to-json-2/actions/workflows/test.yml?query=branch%3A16.0)
[![Odoo](https://img.shields.io/badge/Odoo-16.0-875A7B.svg)](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/16.0)
[![License: LGPL v3](https://img.shields.io/badge/License-LGPL%20v3-blue.svg)](LICENSE)
[![Website](https://img.shields.io/badge/website-carreres.es-0f766e.svg)](https://carreres.es)

> **Warning:** upgrading from 2.1.0 keeps existing API keys, but clients written for 2.1.0 fail until they send the 2.2.0 contract. See [Migrating from 2.1.0](#migrating-from-210).

The REST contract follows Odoo 19 `/json/2`: `ids`, `context`, method kwargs, `vals_list` for `create`, and list responses for recordsets. This module is **not** a byte-for-byte copy of Odoo 19. It adds API keys with restrictions, rate limits, audit logs and authenticated documentation.

Use the branch that matches your Odoo series:

| Odoo | Branch | Module version |
|---|---|---|
| 16.0 | [16.0](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/16.0) | `16.0.18.2.2` |
| 17.0 | [17.0](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/17.0) | `17.0.18.2.2` |
| 18.0 | [18.0](https://github.com/CodeForUsers/odoo-rpc-to-json-2/tree/18.0) | `18.0.18.2.2` |

Marketing version: **2.2.0**. Every branch uses the same technical suffix `18.2.2`.

---

## Features

| Feature | Details |
|---|---|
| REST endpoint | `POST /json/2/<model>/<method>` |
| JSON-RPC 2.0 | `POST /jsonrpc2` with `api_key` in `params` |
| Bearer auth | `Authorization: Bearer <api_key>` |
| Database selection | `request.db`, then the filtered database list; `X-Odoo-Database` only if allowed |
| API keys | SHA-256 hashes, shown once at creation. Native `res.users.apikeys` with scope `rpc` are accepted when that model exists |
| Restrictions | Models, methods, IP/CIDR, per-key rate limits |
| Password auth | Disabled unless `jsonrpc2.allow_password_auth` is true |
| CORS | Off by default; set `jsonrpc2.cors_origins` |
| Docs | Authenticated routes under `/jsonrpc2/` |
| Audit | Request logs with daily cleanup |

---

## Installation

1. Place `odoo_rpc_to_json_2` on the Odoo 16.0 addons path.
2. Update the Apps list and install **JSON/2 API**.
3. The module version is `16.0.18.2.2` so Odoo 16 treats this release as an upgrade from the previously shipped `18.0.2.1.0`.

No extra Python packages are required. The module depends only on `base`.

---

## Migrating from 2.1.0

- `create` requires `vals_list` (a list of objects). A flat field dict is rejected.
- Recordset results are always returned as a list of ids.
- JSON-RPC password authentication is disabled unless `jsonrpc2.allow_password_auth` is enabled.
- Only methods in the global ORM allowlist can be called. Technical models (`ir.*`, `jsonrpc2.*`, `bus.*` and infrastructure models) are denied unless listed on the key and allowed by ACL.
- Documentation moved to authenticated `/jsonrpc2/...` routes and requires `Authorization: Bearer <api_key>`.
- `POST /json/2` requires `Content-Type: application/json` (optional charset is accepted). Missing or other media types return HTTP 415.
- Existing API keys keep working.

---

## Generate an API key

1. Open **JSON-RPC 2.0 › Generate API Key**.
2. Non-managers can only create keys for themselves.
3. Copy the key immediately. It is stored only as a hash.

---

## REST `/json/2/` (Odoo 19 contract)

Headers:

| Header | Value |
|---|---|
| `Content-Type` | `application/json` |
| `Authorization` | `Bearer <YOUR_API_KEY>` |
| `X-Odoo-Database` | `<your_db>` when the instance exposes more than one database |

Odoo loads addon routes only after it has selected a database. On a multi-db instance, use a hostname `dbfilter` (`%d` / `%h`), a monodb deployment, or an existing session. `X-Odoo-Database` is then checked against that filtered list.

`Content-Type` must be `application/json`. A missing or different media type returns HTTP 415.

The body is a JSON object:

- `ids`: list of integers, default `[]`
- `context`: object, default `{}`
- remaining keys are method kwargs

`create` requires `vals_list` (a list of objects). A flat field dict is rejected.

Recordset results are always returned as a list of ids.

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
    "vals_list": [{"name": "Integration Partner", "email": "api@example.com"}],
    "context": {}
  }'
```

### write

```bash
curl -X POST https://your-odoo.com/json/2/res.partner/write \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer jrpc2_your_key_here" \
  -H "X-Odoo-Database: your_db" \
  -d '{
    "ids": [42],
    "vals": {"phone": "+34 600 000 000"},
    "context": {}
  }'
```

Unmatched `/json/2` paths return a JSON 404.

---

## JSON-RPC `/jsonrpc2`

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

- Only methods in the global ORM allowlist can be called, and `get_public_method` must accept them.
- A key can restrict models and methods; it cannot expand the global allowlist.
- Models starting with `ir.`, `jsonrpc2.` or `bus.`, plus infrastructure models such as `res.users.apikeys`, are denied unless listed on the key and allowed by ACL.
- Client IP is taken from `remote_addr`. Forwarded headers are ignored.
- Inactive users cannot authenticate.
- Password authentication stays off until `jsonrpc2.allow_password_auth` is enabled.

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
