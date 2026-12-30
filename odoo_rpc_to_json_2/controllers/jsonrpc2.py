# -*- coding: utf-8 -*-
"""HTTP controllers for JSON/2 REST and JSON-RPC 2.0."""

import json
import logging
import os

from odoo import api, http, SUPERUSER_ID
from odoo.exceptions import AccessError
from odoo.http import request, Response

from ..services import jsonrpc2_service as svc

_logger = logging.getLogger(__name__)

MAX_BODY_BYTES = int(os.environ.get('JSONRPC2_MAX_BODY_BYTES', 10 * 1024 * 1024))

JSON_CONTENT_TYPE = 'application/json; charset=utf-8'


def _is_debug_mode():
    try:
        return bool(request.session.debug)
    except (AttributeError, RuntimeError):
        return False


def _get_client_ip():
    """Return the client IP. Odoo proxy_mode already rewrites remote_addr."""
    return request.httprequest.remote_addr or ''


def _cors_headers():
    """Return CORS headers for an allowed Origin, or empty dict."""
    origin = request.httprequest.headers.get('Origin')
    if not origin:
        return {}
    db = getattr(request, 'db', None)
    if not db or not svc.ensure_database_allowed(db):
        db, _err = svc.resolve_database(
            request.httprequest.headers.get('X-Odoo-Database'))
        if not db:
            return {}
    try:
        registry = svc.open_registry(db)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            raw = env['ir.config_parameter'].sudo().get_param(
                'jsonrpc2.cors_origins', '') or ''
    except Exception:
        _logger.debug('Could not load CORS origins', exc_info=True)
        return {}

    allowed = {item.strip() for item in raw.split(',') if item.strip()}
    if origin not in allowed:
        return {}
    return {
        'Access-Control-Allow-Origin': origin,
        'Access-Control-Allow-Methods': 'POST, GET, OPTIONS',
        'Access-Control-Allow-Headers': 'Authorization, Content-Type, X-Odoo-Database, Accept',
        'Access-Control-Max-Age': '86400',
        'Vary': 'Origin',
    }


def _response_headers(extra=None):
    headers = {'Content-Type': JSON_CONTENT_TYPE}
    headers.update(_cors_headers())
    if extra:
        headers.update(extra)
    return headers


def _json_response(data, status=200):
    return Response(
        json.dumps(data, default=str, ensure_ascii=False),
        status=status,
        headers=_response_headers(),
    )


def _rest_error(status, exc_name, message, arguments, debug_tb=None):
    body = {
        'name': exc_name,
        'message': message,
        'arguments': arguments,
        'context': {},
    }
    if debug_tb:
        body['debug'] = debug_tb
    return _json_response(body, status=status)


def _json_content_type_ok():
    """Accept application/json with an optional charset parameter."""
    raw = request.httprequest.headers.get('Content-Type') or ''
    media_type = raw.split(';', 1)[0].strip().lower()
    return media_type == 'application/json'


def _read_json_body():
    content_length = request.httprequest.content_length
    if content_length and content_length > MAX_BODY_BYTES:
        return None, _rest_error(
            413, 'builtins.ValueError', 'Request body too large.', [])
    try:
        raw = request.httprequest.get_data(as_text=True)
        if len(raw.encode('utf-8')) > MAX_BODY_BYTES:
            return None, _rest_error(
                413, 'builtins.ValueError', 'Request body too large.', [])
        payload = json.loads(raw) if raw.strip() else {}
    except (ValueError, TypeError, UnicodeError) as exc:
        return None, _rest_error(
            400, 'builtins.ValueError',
            'Invalid JSON body: %s' % exc, [str(exc)])
    return payload, None


DOCS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Odoo JSON/2 API Documentation</title>
    <style>
        body { margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #fafafa; color: #111827; }
        .topbar { background: #111827; color: white; padding: 16px 24px; }
        .topbar h1 { margin: 0; font-size: 20px; }
        main { max-width: 960px; margin: 24px auto; padding: 0 16px 40px; }
        section { background: white; border-radius: 10px; padding: 20px; margin-bottom: 16px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }
        input, button { padding: 8px 12px; font-size: 14px; border: 1px solid #d1d5db; border-radius: 6px; }
        button { background: #2563eb; color: white; border: none; cursor: pointer; font-weight: 600; }
        pre { background: #111827; color: #e5e7eb; padding: 15px; border-radius: 8px; font-size: 12px; overflow: auto; white-space: pre-wrap; }
        code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
        a { color: #2563eb; }
    </style>
</head>
<body>
    <div class="topbar">
        <h1>Odoo JSON/2 API</h1>
    </div>
    <main>
        <section>
            <h2>Upgrade warning</h2>
            <p>Version 2.2.0 is not a drop-in replacement for 2.1.0. Existing API keys keep working, but clients written for 2.1.0 must send the new contract: <code>vals_list</code> on create, recordset results as a list of ids, password authentication disabled by default, ORM allowlist, authenticated <code>/jsonrpc2/...</code> docs, and <code>Content-Type: application/json</code> on <code>POST /json/2</code>.</p>
        </section>
        <section>
            <h2>Authentication</h2>
            <p>Send <code>Authorization: Bearer &lt;api_key&gt;</code> on every request.
            Optional header: <code>X-Odoo-Database</code>.</p>
            <p>Authenticated documentation endpoints:</p>
            <ul>
                <li><a href="/jsonrpc2/openapi.json">/jsonrpc2/openapi.json</a></li>
                <li><a href="/jsonrpc2/postman_collection.json">/jsonrpc2/postman_collection.json</a></li>
                <li><a href="/jsonrpc2/models">/jsonrpc2/models</a></li>
            </ul>
        </section>
        <section>
            <h2>REST contract</h2>
            <p><code>POST /json/2/&lt;model&gt;/&lt;method&gt;</code></p>
            <p>Body keys: <code>ids</code> (list of integers), <code>context</code> (object),
            remaining keys are method kwargs. <code>create</code> requires <code>vals_list</code>.
            Recordset results are always returned as a list of ids.</p>
        </section>
        <section>
            <h2>Model schema</h2>
            <div style="display: flex; gap: 10px; flex-wrap: wrap;">
                <input type="text" id="model-input" placeholder="Model (e.g. res.partner)" value="res.partner">
                <input type="password" id="api-key-input" placeholder="API Key" autocomplete="off">
                <input type="text" id="db-input" placeholder="Database (optional)">
                <button onclick="fetchSchema()">Inspect schema</button>
            </div>
            <pre id="schema-output">Authenticate with your API key to inspect a model.</pre>
        </section>
    </main>
    <script>
        async function fetchSchema() {
            const model = document.getElementById('model-input').value.trim();
            const apiKey = document.getElementById('api-key-input').value.trim();
            const db = document.getElementById('db-input').value.trim();
            const out = document.getElementById('schema-output');
            if (!model) { out.textContent = 'Please enter a model name'; return; }
            if (!apiKey) { out.textContent = 'API key is required'; return; }
            out.textContent = 'Fetching schema for ' + model + '...';
            const headers = { 'Authorization': 'Bearer ' + apiKey };
            if (db) headers['X-Odoo-Database'] = db;
            try {
                const res = await fetch('/jsonrpc2/schema/' + model, { headers: headers });
                const data = await res.json();
                out.textContent = JSON.stringify(data, null, 2);
            } catch (err) {
                out.textContent = 'Error: ' + err.message;
            }
        }
    </script>
</body>
</html>
"""


class JsonOdoo19Controller(http.Controller):
    """Odoo 19 compatible REST endpoint: POST /json/2/<model>/<method>."""

    @http.route(
        '/json/2/<string:model_name>/<string:method_name>',
        type='http',
        auth='none',
        methods=['POST', 'OPTIONS'],
        csrf=False,
        save_session=False,
    )
    def json2_endpoint(self, model_name, method_name, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_response_headers())

        if not _json_content_type_ok():
            return _rest_error(
                415, 'werkzeug.exceptions.UnsupportedMediaType',
                'Content-Type must be application/json.', [])

        client_ip = _get_client_ip()
        params, error_response = _read_json_body()
        if error_response:
            return error_response
        if not isinstance(params, dict):
            return _rest_error(
                400, 'builtins.ValueError',
                'Request body must be a JSON object.', [])

        db, uid, api_key_id, auth_err = svc.authenticate_from_headers(
            request.httprequest.headers,
            client_ip=client_ip,
            model_name=model_name,
            method_name=method_name,
        )
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return _rest_error(http_code, exc_name, err_msg, [err_msg])

        debug = _is_debug_mode()
        result, exc_info = svc.execute_orm(
            db, uid, model_name, method_name, params, client_ip, debug,
            api_key_id=api_key_id,
        )
        if exc_info is not None:
            http_code, exc_name, message, arguments, tb = exc_info
            error_body = {
                'name': exc_name,
                'message': message,
                'arguments': arguments,
                'context': {},
            }
            if debug and tb:
                error_body['debug'] = tb
            return _json_response(error_body, status=http_code)

        return _json_response(result)

    @http.route(
        ['/json/2', '/json/2/<path:subpath>'],
        type='http',
        auth='none',
        methods=['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS'],
        csrf=False,
        save_session=False,
    )
    def json2_not_found(self, subpath=None, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_response_headers())
        message = 'Did you mean POST /json/2/<model>/<method>?'
        return _rest_error(
            404, 'werkzeug.exceptions.NotFound', message, [message, 404])


class JsonRpc2DocsController(http.Controller):
    """Authenticated documentation endpoints under /jsonrpc2/."""

    def _require_bearer(self, model_name=None, method_name=None):
        client_ip = _get_client_ip()
        db, uid, api_key_id, auth_err = svc.authenticate_from_headers(
            request.httprequest.headers,
            client_ip=client_ip,
            model_name=model_name,
            method_name=method_name,
        )
        return db, uid, api_key_id, auth_err

    @http.route(
        '/jsonrpc2/docs',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
    )
    def api_documentation_ui(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_response_headers())
        _db, _uid, _key_id, auth_err = self._require_bearer()
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return _rest_error(http_code, exc_name, err_msg, [err_msg])
        headers = {'Content-Type': 'text/html; charset=utf-8'}
        headers.update(_cors_headers())
        return Response(DOCS_HTML, status=200, headers=headers)

    @http.route(
        '/jsonrpc2/schema/<string:model_name>',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
    )
    def model_schema_endpoint(self, model_name, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_response_headers())
        db, uid, api_key_id, auth_err = self._require_bearer(
            model_name=model_name, method_name='fields_get')
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return _rest_error(http_code, exc_name, err_msg, [err_msg])
        try:
            schema = svc.get_model_schema(db, uid, model_name, api_key_id=api_key_id)
            return _json_response(schema)
        except AccessError as exc:
            return _rest_error(403, 'odoo.exceptions.AccessError', str(exc), [str(exc)])
        except Exception as exc:
            return _rest_error(400, 'builtins.ValueError', str(exc), [str(exc)])

    @http.route(
        '/jsonrpc2/models',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
    )
    def list_models_endpoint(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_response_headers())
        db, uid, api_key_id, auth_err = self._require_bearer()
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return _rest_error(http_code, exc_name, err_msg, [err_msg])
        try:
            models_list = svc.list_accessible_models(db, uid, api_key_id=api_key_id)
            return _json_response(models_list)
        except Exception as exc:
            return _rest_error(500, 'builtins.Exception', str(exc), [str(exc)])

    @http.route(
        '/jsonrpc2/openapi.json',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
    )
    def openapi_spec(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_response_headers())
        _db, _uid, _key_id, auth_err = self._require_bearer()
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return _rest_error(http_code, exc_name, err_msg, [err_msg])

        spec = {
            "openapi": "3.0.3",
            "info": {
                "title": "Odoo JSON/2 API",
                "description": (
                    "RESTful JSON API matching the Odoo 19 /json/2 contract. "
                    "create requires vals_list. Recordset results are lists of ids."
                ),
                "version": "2.2.0",
            },
            "servers": [{"url": "/"}],
            "components": {
                "securitySchemes": {
                    "BearerAuth": {
                        "type": "http",
                        "scheme": "bearer",
                        "bearerFormat": "API-Key",
                        "description": "API Key token (e.g. jrpc2_...)",
                    },
                    "DatabaseHeader": {
                        "type": "apiKey",
                        "in": "header",
                        "name": "X-Odoo-Database",
                        "description": "Target Odoo database name, only if it is in the filtered db list",
                    },
                },
            },
            "security": [
                {"BearerAuth": [], "DatabaseHeader": []},
            ],
            "paths": {
                "/json/2/{model}/{method}": {
                    "post": {
                        "summary": "Execute ORM method on Model",
                        "description": "Odoo 19 JSON-2 contract: ids, context, and method kwargs.",
                        "parameters": [
                            {"name": "model", "in": "path", "required": True, "schema": {"type": "string"}},
                            {"name": "method", "in": "path", "required": True, "schema": {"type": "string"}},
                        ],
                        "requestBody": {
                            "required": True,
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "ids": {
                                                "type": "array",
                                                "items": {"type": "integer"},
                                            },
                                            "context": {"type": "object"},
                                            "vals_list": {
                                                "type": "array",
                                                "items": {"type": "object"},
                                            },
                                        },
                                    },
                                    "examples": {
                                        "search_read": {
                                            "value": {
                                                "domain": [["is_company", "=", True]],
                                                "fields": ["name", "email"],
                                                "limit": 5,
                                                "context": {},
                                            },
                                        },
                                        "create": {
                                            "value": {
                                                "vals_list": [{"name": "Integration Partner"}],
                                                "context": {},
                                            },
                                        },
                                        "write": {
                                            "value": {
                                                "ids": [1],
                                                "vals": {"phone": "+34 600 000 000"},
                                            },
                                        },
                                    },
                                },
                            },
                        },
                        "responses": {
                            "200": {"description": "Successful ORM execution"},
                            "400": {"description": "Invalid JSON"},
                            "415": {"description": "Content-Type must be application/json"},
                            "401": {"description": "Unauthorized"},
                            "403": {"description": "Forbidden"},
                            "404": {"description": "Missing model or method"},
                            "422": {"description": "Unprocessable entity"},
                            "429": {"description": "Rate limit exceeded"},
                            "500": {"description": "Internal Server Error"},
                        },
                    },
                },
                "/jsonrpc2/schema/{model}": {
                    "get": {
                        "summary": "Get dynamic JSON Schema for Model",
                        "parameters": [
                            {"name": "model", "in": "path", "required": True, "schema": {"type": "string"}},
                        ],
                        "responses": {
                            "200": {"description": "Model JSON schema"},
                        },
                    },
                },
                "/jsonrpc2/models": {
                    "get": {
                        "summary": "List Accessible Models",
                        "responses": {
                            "200": {"description": "List of models"},
                        },
                    },
                },
                "/jsonrpc2": {
                    "post": {
                        "summary": "JSON-RPC 2.0 envelope",
                        "requestBody": {
                            "required": True,
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        },
                        "responses": {
                            "200": {"description": "JSON-RPC 2.0 response envelope"},
                        },
                    },
                },
            },
        }
        return _json_response(spec)

    @http.route(
        '/jsonrpc2/postman_collection.json',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
    )
    def postman_collection(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_response_headers())
        _db, _uid, _key_id, auth_err = self._require_bearer()
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return _rest_error(http_code, exc_name, err_msg, [err_msg])

        collection = {
            "info": {
                "name": "Odoo JSON/2 API",
                "_postman_id": "odoo-json2-api-collection",
                "description": "Postman Collection for Odoo JSON/2 REST and JSON-RPC 2.0 endpoints.",
                "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
            },
            "variable": [
                {"key": "base_url", "value": "http://localhost:8069", "type": "string"},
                {"key": "api_key", "value": "jrpc2_your_api_key_here", "type": "string"},
                {"key": "database", "value": "your_db_name", "type": "string"},
            ],
            "item": [
                {
                    "name": "1. Search & Read Partners",
                    "request": {
                        "method": "POST",
                        "header": [
                            {"key": "Authorization", "value": "Bearer {{api_key}}", "type": "text"},
                            {"key": "X-Odoo-Database", "value": "{{database}}", "type": "text"},
                            {"key": "Content-Type", "value": "application/json", "type": "text"},
                        ],
                        "body": {
                            "mode": "raw",
                            "raw": "{\n  \"domain\": [[\"is_company\", \"=\", true]],\n  \"fields\": [\"name\", \"email\", \"phone\"],\n  \"limit\": 5,\n  \"context\": {}\n}",
                        },
                        "url": {"raw": "{{base_url}}/json/2/res.partner/search_read"},
                    },
                },
                {
                    "name": "2. Create Partner",
                    "request": {
                        "method": "POST",
                        "header": [
                            {"key": "Authorization", "value": "Bearer {{api_key}}", "type": "text"},
                            {"key": "X-Odoo-Database", "value": "{{database}}", "type": "text"},
                            {"key": "Content-Type", "value": "application/json", "type": "text"},
                        ],
                        "body": {
                            "mode": "raw",
                            "raw": "{\n  \"vals_list\": [{\"name\": \"Integration Partner Corp\", \"email\": \"api@example.com\"}],\n  \"context\": {}\n}",
                        },
                        "url": {"raw": "{{base_url}}/json/2/res.partner/create"},
                    },
                },
                {
                    "name": "3. Inspect Model Schema",
                    "request": {
                        "method": "GET",
                        "header": [
                            {"key": "Authorization", "value": "Bearer {{api_key}}", "type": "text"},
                            {"key": "X-Odoo-Database", "value": "{{database}}", "type": "text"},
                        ],
                        "url": {"raw": "{{base_url}}/jsonrpc2/schema/res.partner"},
                    },
                },
                {
                    "name": "4. JSON-RPC 2.0 Envelope",
                    "request": {
                        "method": "POST",
                        "header": [
                            {"key": "Content-Type", "value": "application/json", "type": "text"},
                        ],
                        "body": {
                            "mode": "raw",
                            "raw": "{\n  \"jsonrpc\": \"2.0\",\n  \"method\": \"call\",\n  \"id\": 1,\n  \"params\": {\n    \"db\": \"{{database}}\",\n    \"api_key\": \"{{api_key}}\",\n    \"model\": \"res.partner\",\n    \"method\": \"search_read\",\n    \"args\": [[]],\n    \"kwargs\": {\"fields\": [\"name\"], \"limit\": 5}\n  }\n}",
                        },
                        "url": {"raw": "{{base_url}}/jsonrpc2"},
                    },
                },
            ],
        }
        return _json_response(collection)


class JsonRpc2LegacyController(http.Controller):
    """JSON-RPC 2.0 envelope: POST /jsonrpc2."""

    @http.route(
        '/jsonrpc2',
        type='http',
        auth='none',
        methods=['POST', 'OPTIONS'],
        csrf=False,
        save_session=False,
    )
    def jsonrpc2_endpoint(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_response_headers())

        client_ip = _get_client_ip()
        content_length = request.httprequest.content_length
        if content_length and content_length > MAX_BODY_BYTES:
            return _json_response(
                svc.build_error_response(svc.INVALID_REQUEST, 'Request body too large.'))

        try:
            raw = request.httprequest.get_data(as_text=True)
            if len(raw.encode('utf-8')) > MAX_BODY_BYTES:
                return _json_response(
                    svc.build_error_response(svc.INVALID_REQUEST, 'Request body too large.'))
            payload = json.loads(raw)
        except (ValueError, TypeError, UnicodeError) as exc:
            _logger.warning('JSON-RPC 2.0: malformed JSON body – %s', exc)
            return _json_response(
                svc.build_error_response(svc.PARSE_ERROR, 'Parse error: invalid JSON.'))

        if isinstance(payload, list):
            return self._handle_batch(payload, client_ip)
        return self._handle_single(payload, client_ip)

    def _handle_single(self, payload, client_ip):
        ok, err = svc.validate_request(payload)
        if not ok:
            return _json_response(err)
        debug = _is_debug_mode()
        return _json_response(
            svc.dispatch(payload, client_ip=client_ip, debug=debug)
        )

    def _handle_batch(self, payloads, client_ip):
        if not payloads:
            return _json_response(
                svc.build_error_response(
                    svc.INVALID_REQUEST, 'Batch request must not be empty.'))
        if len(payloads) > svc.MAX_JSONRPC_BATCH:
            return _json_response(
                svc.build_error_response(
                    svc.INVALID_REQUEST,
                    'Batch request exceeds the maximum of %s items.' % svc.MAX_JSONRPC_BATCH,
                )
            )
        results = []
        debug = _is_debug_mode()
        for payload in payloads:
            if not isinstance(payload, dict):
                results.append(svc.build_error_response(
                    svc.INVALID_REQUEST,
                    'Each batch item must be a JSON object.'))
                continue
            ok, err = svc.validate_request(payload)
            if not ok:
                results.append(err)
                continue
            results.append(svc.dispatch(payload, client_ip=client_ip, debug=debug))
        return _json_response(results)
