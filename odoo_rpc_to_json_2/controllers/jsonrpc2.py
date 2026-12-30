# -*- coding: utf-8 -*-
"""HTTP controllers for the Odoo 19-compatible JSON/2 API and JSON-RPC 2.0.

Exposes:
  - POST /json/2/<model>/<method>
  - GET  /jsonrpc2/docs
  - GET  /jsonrpc2/schema/<model>
  - GET  /jsonrpc2/models
  - GET  /jsonrpc2/openapi.json
  - GET  /jsonrpc2/postman_collection.json
  - POST /jsonrpc2
"""

import json
import logging
import os

from odoo import http
from odoo.http import request, Response

from ..services import jsonrpc2_service as svc

_logger = logging.getLogger(__name__)

MAX_BODY_BYTES = int(os.environ.get('JSONRPC2_MAX_BODY_BYTES', 10 * 1024 * 1024))
_JSON2_404_MESSAGE = 'Did you mean POST /json/2/<model>/<method>?'

_DOCS_HTML = """<!DOCTYPE html>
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
        .row { display: flex; gap: 10px; flex-wrap: wrap; margin: 12px 0; }
    </style>
</head>
<body>
    <div class="topbar">
        <h1>Odoo JSON/2 API — Odoo 18.0</h1>
    </div>
    <main>
        <section>
            <h2>Upgrade warning</h2>
            <p>Version 2.2.0 is not a drop-in replacement for 2.1.0. Existing API keys keep working, but clients written for 2.1.0 must send the new contract: <code>vals_list</code> on create, recordset results as a list of ids, password authentication disabled by default, ORM allowlist, authenticated <code>/jsonrpc2/...</code> docs, and <code>Content-Type: application/json</code> on <code>POST /json/2</code>.</p>
        </section>
        <section>
            <h2>Authentication</h2>
            <p>Send <code>Authorization: Bearer &lt;api_key&gt;</code>. Documentation endpoints also require a valid API key.</p>
            <div class="row">
                <input type="password" id="api-key-input" placeholder="API Key" autocomplete="off" style="flex: 1; min-width: 250px;">
                <input type="text" id="db-input" placeholder="Database name (optional)" style="width: 220px;">
            </div>
        </section>
        <section>
            <h2>REST contract</h2>
            <p><code>POST /json/2/&lt;model&gt;/&lt;method&gt;</code> with a JSON object: <code>ids</code>, <code>context</code>, and method kwargs. Create requires <code>vals_list</code>. Recordset results are always a list of ids.</p>
            <pre>POST /json/2/res.partner/search_read
{"domain": [], "fields": ["name"], "limit": 5, "context": {}}</pre>
            <pre>POST /json/2/res.partner/create
{"vals_list": [{"name": "ACME"}], "context": {}}</pre>
        </section>
        <section>
            <h2>Documentation endpoints</h2>
            <ul>
                <li><code>GET /jsonrpc2/docs</code></li>
                <li><code>GET /jsonrpc2/models</code></li>
                <li><code>GET /jsonrpc2/schema/&lt;model&gt;</code></li>
                <li><code>GET /jsonrpc2/openapi.json</code></li>
                <li><code>GET /jsonrpc2/postman_collection.json</code></li>
            </ul>
            <div class="row">
                <input type="text" id="model-input" placeholder="Model (e.g. res.partner)" value="res.partner" style="flex: 1; min-width: 200px;">
                <button onclick="fetchSchema()">Inspect model schema</button>
                <button onclick="fetchModels()">List models</button>
            </div>
            <pre id="schema-output">Enter an API key to inspect a model.</pre>
        </section>
        <section>
            <h2>JSON-RPC 2.0</h2>
            <pre>POST /jsonrpc2
{"jsonrpc":"2.0","method":"call","id":1,"params":{"db":"your_db","api_key":"...","model":"res.partner","method":"search_read","args":[[]],"kwargs":{"fields":["name"],"limit":5}}}</pre>
        </section>
    </main>
    <script>
        function authHeaders() {
            const apiKey = document.getElementById('api-key-input').value.trim();
            const db = document.getElementById('db-input').value.trim();
            const headers = {};
            if (apiKey) headers['Authorization'] = 'Bearer ' + apiKey;
            if (db) headers['X-Odoo-Database'] = db;
            return headers;
        }
        async function fetchSchema() {
            const model = document.getElementById('model-input').value.trim();
            const out = document.getElementById('schema-output');
            if (!model) { out.textContent = 'Please enter a model name'; return; }
            out.textContent = 'Fetching schema for ' + model + '...';
            try {
                const res = await fetch('/jsonrpc2/schema/' + model, { headers: authHeaders() });
                const data = await res.json();
                out.textContent = JSON.stringify(data, null, 2);
            } catch (err) {
                out.textContent = 'Error: ' + err.message;
            }
        }
        async function fetchModels() {
            const out = document.getElementById('schema-output');
            out.textContent = 'Fetching models...';
            try {
                const res = await fetch('/jsonrpc2/models', { headers: authHeaders() });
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


def _is_debug_mode():
    try:
        return bool(request.session.debug)
    except (AttributeError, RuntimeError, TypeError):
        return False


def _get_client_ip():
    """Return the client IP. Odoo proxy_mode already rewrites remote_addr."""
    return request.httprequest.remote_addr or ''


def _request_origin():
    return request.httprequest.headers.get('Origin') or ''


def _cors_headers(db_name=None):
    origin = _request_origin()
    if not origin:
        return {}
    if not db_name:
        requested = request.httprequest.headers.get('X-Odoo-Database')
        db_name, _error = svc.resolve_database(requested)
        if not db_name:
            db_name = getattr(request, 'db', None)
    return svc.get_cors_headers(origin=origin, db_name=db_name)


def _json_headers(db_name=None, extra=None):
    headers = {'Content-Type': 'application/json; charset=utf-8'}
    headers.update(_cors_headers(db_name=db_name))
    if extra:
        headers.update(extra)
    return headers


def _is_json_content_type(header_value):
    """Return True for application/json with an optional charset parameter."""
    if not header_value:
        return False
    media_type = header_value.split(';', 1)[0].strip().lower()
    return media_type == 'application/json'


class JsonOdoo19Controller(http.Controller):
    """Odoo 19 compatible REST endpoint: POST /json/2/<model>/<method>."""

    @http.route(
        '/json/2/<string:model_name>/<string:method_name>',
        type='http',
        auth='none',
        methods=['POST', 'OPTIONS'],
        csrf=False,
        save_session=False,
        readonly=False,
    )
    def json2_endpoint(self, model_name, method_name, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_cors_headers())

        if not _is_json_content_type(request.httprequest.headers.get('Content-Type')):
            return self._rest_error(
                415,
                'werkzeug.exceptions.UnsupportedMediaType',
                'Content-Type must be application/json.',
                ['Content-Type must be application/json.'],
            )

        client_ip = _get_client_ip()

        content_length = request.httprequest.content_length
        if content_length and content_length > MAX_BODY_BYTES:
            return self._rest_error(413, 'builtins.ValueError', 'Request body too large.', [])

        try:
            raw = request.httprequest.get_data(as_text=True)
            if len(raw.encode('utf-8')) > MAX_BODY_BYTES:
                return self._rest_error(413, 'builtins.ValueError', 'Request body too large.', [])
            params = json.loads(raw) if raw.strip() else {}
        except (ValueError, TypeError) as exc:
            return self._rest_error(400, 'builtins.ValueError', f'Invalid JSON body: {exc}', [str(exc)])

        if not isinstance(params, dict):
            return self._rest_error(400, 'builtins.ValueError', 'Request body must be a JSON object.', [])

        db, uid, auth_err, meta = svc.authenticate_from_headers(
            request.httprequest.headers,
            client_ip=client_ip,
            model_name=model_name,
            method_name=method_name,
        )
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return self._rest_error(http_code, exc_name, err_msg, [err_msg], db_name=db)

        debug = _is_debug_mode()
        api_key_id = (meta or {}).get('api_key_id')
        result, exc_info = svc.execute_orm(
            db, uid, model_name, method_name, params, client_ip, debug, api_key_id=api_key_id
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
            return self._rest_error_body(http_code, error_body, db_name=db)

        return self._rest_success(result, db_name=db)

    @http.route(
        ['/json/2', '/json/2/<path:subpath>'],
        type='http',
        auth='none',
        methods=['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS'],
        csrf=False,
        save_session=False,
        readonly=False,
    )
    def json2_catchall(self, subpath=None, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_cors_headers())
        parts = [part for part in (subpath or '').split('/') if part]
        if (
            request.httprequest.method == 'POST'
            and len(parts) == 2
        ):
            return self.json2_endpoint(parts[0], parts[1])
        return self._rest_error(
            404,
            'werkzeug.exceptions.NotFound',
            _JSON2_404_MESSAGE,
            [_JSON2_404_MESSAGE, 404],
        )

    @http.route(
        '/jsonrpc2/docs',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
        readonly=False,
    )
    def api_documentation_ui(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_cors_headers())
        db, uid, auth_err, _meta = self._docs_auth()
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return self._rest_error(http_code, exc_name, err_msg, [err_msg], db_name=db)
        headers = {'Content-Type': 'text/html; charset=utf-8'}
        headers.update(_cors_headers(db_name=db))
        return Response(_DOCS_HTML, status=200, headers=headers)

    @http.route(
        '/jsonrpc2/schema/<string:model_name>',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
        readonly=False,
    )
    def model_schema_endpoint(self, model_name, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_cors_headers())

        db, uid, auth_err, meta = self._docs_auth(model_name=model_name, method_name='fields_get')
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return self._rest_error(http_code, exc_name, err_msg, [err_msg], db_name=db)

        try:
            schema = svc.get_model_schema(
                db, uid, model_name, api_key_id=(meta or {}).get('api_key_id')
            )
            return self._rest_success(schema, db_name=db)
        except Exception as exc:
            return self._rest_error(400, 'builtins.ValueError', str(exc), [str(exc)], db_name=db)

    @http.route(
        '/jsonrpc2/models',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
        readonly=False,
    )
    def list_models_endpoint(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_cors_headers())

        db, uid, auth_err, meta = self._docs_auth()
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return self._rest_error(http_code, exc_name, err_msg, [err_msg], db_name=db)

        try:
            models_list = svc.list_accessible_models(
                db, uid, api_key_id=(meta or {}).get('api_key_id')
            )
            return self._rest_success(models_list, db_name=db)
        except Exception as exc:
            return self._rest_error(500, 'builtins.Exception', str(exc), [str(exc)], db_name=db)

    @http.route(
        '/jsonrpc2/openapi.json',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
        readonly=False,
    )
    def openapi_spec(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_cors_headers())

        db, uid, auth_err, _meta = self._docs_auth()
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return self._rest_error(http_code, exc_name, err_msg, [err_msg], db_name=db)

        spec = {
            'openapi': '3.0.3',
            'info': {
                'title': 'Odoo JSON/2 API (Odoo 18.0 compatibility layer)',
                'description': 'RESTful JSON API matching the Odoo 19 /json/2 contract.',
                'version': '2.2.0',
            },
            'servers': [{'url': '/'}],
            'components': {
                'securitySchemes': {
                    'BearerAuth': {
                        'type': 'http',
                        'scheme': 'bearer',
                        'bearerFormat': 'API-Key',
                        'description': 'API Key token (e.g. jrpc2_...)',
                    },
                    'DatabaseHeader': {
                        'type': 'apiKey',
                        'in': 'header',
                        'name': 'X-Odoo-Database',
                        'description': 'Target Odoo database name',
                    },
                },
            },
            'security': [{'BearerAuth': [], 'DatabaseHeader': []}],
            'paths': {
                '/json/2/{model}/{method}': {
                    'post': {
                        'summary': 'Execute an ORM method',
                        'description': 'Body object with ids, context, and method kwargs. create requires vals_list.',
                        'parameters': [
                            {'name': 'model', 'in': 'path', 'required': True, 'schema': {'type': 'string'}},
                            {'name': 'method', 'in': 'path', 'required': True, 'schema': {'type': 'string'}},
                        ],
                        'requestBody': {
                            'required': True,
                            'content': {
                                'application/json': {
                                    'schema': {
                                        'type': 'object',
                                        'properties': {
                                            'ids': {'type': 'array', 'items': {'type': 'integer'}},
                                            'context': {'type': 'object'},
                                            'vals_list': {
                                                'type': 'array',
                                                'items': {'type': 'object'},
                                            },
                                        },
                                    },
                                    'example': {
                                        'ids': [],
                                        'context': {},
                                        'domain': [],
                                        'fields': ['name'],
                                    },
                                }
                            },
                        },
                        'responses': {
                            '200': {'description': 'Successful ORM execution. Recordsets are lists of ids.'},
                            '400': {'description': 'Invalid JSON'},
                            '401': {'description': 'Unauthorized'},
                            '403': {'description': 'Forbidden'},
                            '404': {'description': 'Missing model or method'},
                            '415': {'description': 'Content-Type must be application/json'},
                            '422': {'description': 'Unprocessable entity'},
                            '429': {'description': 'Rate limit exceeded'},
                        },
                    }
                },
                '/jsonrpc2/schema/{model}': {
                    'get': {
                        'summary': 'Get model schema',
                        'parameters': [
                            {'name': 'model', 'in': 'path', 'required': True, 'schema': {'type': 'string'}}
                        ],
                        'responses': {'200': {'description': 'Model JSON schema'}},
                    }
                },
                '/jsonrpc2/models': {
                    'get': {
                        'summary': 'List accessible models',
                        'responses': {'200': {'description': 'List of models'}},
                    }
                },
                '/jsonrpc2': {
                    'post': {
                        'summary': 'JSON-RPC 2.0 envelope',
                        'requestBody': {
                            'required': True,
                            'content': {'application/json': {'schema': {'type': 'object'}}},
                        },
                        'responses': {'200': {'description': 'JSON-RPC 2.0 response'}},
                    }
                },
            },
        }
        return Response(
            json.dumps(spec, indent=2, ensure_ascii=False),
            status=200,
            headers=_json_headers(db_name=db),
        )

    @http.route(
        '/jsonrpc2/postman_collection.json',
        type='http',
        auth='none',
        methods=['GET', 'OPTIONS'],
        csrf=False,
        save_session=False,
        readonly=False,
    )
    def postman_collection(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_cors_headers())

        db, uid, auth_err, _meta = self._docs_auth()
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return self._rest_error(http_code, exc_name, err_msg, [err_msg], db_name=db)

        collection = {
            'info': {
                'name': 'Odoo JSON/2 API',
                '_postman_id': 'odoo-json2-api-collection',
                'description': 'Postman Collection for Odoo JSON/2 REST and JSON-RPC 2.0 endpoints.',
                'schema': 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json',
            },
            'variable': [
                {'key': 'base_url', 'value': 'http://localhost:8069', 'type': 'string'},
                {'key': 'api_key', 'value': 'jrpc2_your_api_key_here', 'type': 'string'},
                {'key': 'database', 'value': 'your_db_name', 'type': 'string'},
            ],
            'item': [
                {
                    'name': '1. Search & Read Partners',
                    'request': {
                        'method': 'POST',
                        'header': [
                            {'key': 'Authorization', 'value': 'Bearer {{api_key}}', 'type': 'text'},
                            {'key': 'X-Odoo-Database', 'value': '{{database}}', 'type': 'text'},
                            {'key': 'Content-Type', 'value': 'application/json', 'type': 'text'},
                        ],
                        'body': {
                            'mode': 'raw',
                            'raw': '{\n  "domain": [["is_company", "=", true]],\n  "fields": ["name", "email", "phone"],\n  "limit": 5,\n  "context": {}\n}',
                        },
                        'url': {'raw': '{{base_url}}/json/2/res.partner/search_read'},
                    },
                },
                {
                    'name': '2. Create Partner',
                    'request': {
                        'method': 'POST',
                        'header': [
                            {'key': 'Authorization', 'value': 'Bearer {{api_key}}', 'type': 'text'},
                            {'key': 'X-Odoo-Database', 'value': '{{database}}', 'type': 'text'},
                            {'key': 'Content-Type', 'value': 'application/json', 'type': 'text'},
                        ],
                        'body': {
                            'mode': 'raw',
                            'raw': '{\n  "vals_list": [{"name": "Integration Partner Corp", "email": "api@example.com"}],\n  "context": {}\n}',
                        },
                        'url': {'raw': '{{base_url}}/json/2/res.partner/create'},
                    },
                },
                {
                    'name': '3. Inspect Model Schema',
                    'request': {
                        'method': 'GET',
                        'header': [
                            {'key': 'Authorization', 'value': 'Bearer {{api_key}}', 'type': 'text'},
                            {'key': 'X-Odoo-Database', 'value': '{{database}}', 'type': 'text'},
                        ],
                        'url': {'raw': '{{base_url}}/jsonrpc2/schema/res.partner'},
                    },
                },
                {
                    'name': '4. JSON-RPC 2.0 Envelope',
                    'request': {
                        'method': 'POST',
                        'header': [
                            {'key': 'Content-Type', 'value': 'application/json', 'type': 'text'},
                        ],
                        'body': {
                            'mode': 'raw',
                            'raw': '{\n  "jsonrpc": "2.0",\n  "method": "call",\n  "id": 1,\n  "params": {\n    "db": "{{database}}",\n    "api_key": "{{api_key}}",\n    "model": "res.partner",\n    "method": "search_read",\n    "args": [[]],\n    "kwargs": {"fields": ["name"], "limit": 5}\n  }\n}',
                        },
                        'url': {'raw': '{{base_url}}/jsonrpc2'},
                    },
                },
            ],
        }
        return Response(
            json.dumps(collection, indent=2, ensure_ascii=False),
            status=200,
            headers=_json_headers(db_name=db),
        )

    def _docs_auth(self, model_name=None, method_name=None):
        return svc.authenticate_from_headers(
            request.httprequest.headers,
            client_ip=_get_client_ip(),
            model_name=model_name,
            method_name=method_name,
        )

    def _rest_success(self, data, db_name=None):
        body = json.dumps(data, default=str, ensure_ascii=False)
        return Response(body, status=200, headers=_json_headers(db_name=db_name))

    def _rest_error(self, status, exc_name, message, arguments, debug_tb=None, db_name=None):
        body = {
            'name': exc_name,
            'message': message,
            'arguments': arguments,
            'context': {},
        }
        if debug_tb:
            body['debug'] = debug_tb
        return Response(
            json.dumps(body, ensure_ascii=False),
            status=status,
            headers=_json_headers(db_name=db_name),
        )

    def _rest_error_body(self, status, body, db_name=None):
        return Response(
            json.dumps(body, ensure_ascii=False),
            status=status,
            headers=_json_headers(db_name=db_name),
        )


class JsonRpc2LegacyController(http.Controller):
    """JSON-RPC 2.0 envelope endpoint: POST /jsonrpc2."""

    @http.route(
        '/jsonrpc2',
        type='http',
        auth='none',
        methods=['POST', 'OPTIONS'],
        csrf=False,
        save_session=False,
        readonly=False,
    )
    def jsonrpc2_endpoint(self, **_kw):
        if request.httprequest.method == 'OPTIONS':
            return Response(status=200, headers=_cors_headers())

        client_ip = _get_client_ip()

        content_length = request.httprequest.content_length
        if content_length and content_length > MAX_BODY_BYTES:
            return self._json_response(
                svc.build_error_response(svc.INVALID_REQUEST, 'Request body too large.'))

        try:
            raw = request.httprequest.get_data(as_text=True)
            if len(raw.encode('utf-8')) > MAX_BODY_BYTES:
                return self._json_response(
                    svc.build_error_response(svc.INVALID_REQUEST, 'Request body too large.'))
            payload = json.loads(raw)
        except (ValueError, TypeError) as exc:
            _logger.warning('JSON-RPC 2.0: malformed JSON body – %s', exc)
            return self._json_response(
                svc.build_error_response(svc.PARSE_ERROR, 'Parse error: invalid JSON.'))

        if isinstance(payload, list):
            return self._handle_batch(payload, client_ip)
        return self._handle_single(payload, client_ip)

    def _handle_single(self, payload, client_ip):
        ok, err = svc.validate_request(payload)
        if not ok:
            return self._json_response(err)
        debug = _is_debug_mode()
        return self._json_response(
            svc.dispatch(payload, client_ip=client_ip, debug=debug)
        )

    def _handle_batch(self, payloads, client_ip):
        if not payloads:
            return self._json_response(
                svc.build_error_response(svc.INVALID_REQUEST, 'Batch request must not be empty.'))
        if len(payloads) > svc.batch_limit():
            return self._json_response(
                svc.build_error_response(
                    svc.INVALID_REQUEST,
                    'Batch request exceeds the maximum of %s items.' % svc.batch_limit(),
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
        return self._json_response(results)

    def _json_response(self, data, status=200):
        body = json.dumps(data, default=str, ensure_ascii=False)
        return Response(body, status=status, headers=_json_headers())
