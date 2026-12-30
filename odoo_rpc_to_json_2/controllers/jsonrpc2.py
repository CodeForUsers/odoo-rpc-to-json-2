# -*- coding: utf-8 -*-
"""HTTP controllers for the JSON/2 REST API and the JSON-RPC 2.0 envelope.

Routes:
  - POST /json/2/<model>/<method>
  - POST /jsonrpc2
  - GET  /jsonrpc2/docs
  - GET  /jsonrpc2/schema/<model>
  - GET  /jsonrpc2/models
  - GET  /jsonrpc2/openapi.json
  - GET  /jsonrpc2/postman_collection.json
"""

import json
import logging
import os

from odoo import http
from odoo.http import request, Response

from ..services import jsonrpc2_service as svc

_logger = logging.getLogger(__name__)

MAX_BODY_BYTES = int(os.environ.get('JSONRPC2_MAX_BODY_BYTES', 10 * 1024 * 1024))
MAX_BATCH_ITEMS = 50
_JSON_CONTENT_TYPE_ERROR = 'Content-Type must be application/json.'


def _has_json_content_type(httprequest):
    """Return True when Content-Type is application/json, with optional charset."""
    raw = (httprequest.headers.get('Content-Type') or '').strip()
    if not raw:
        return False
    media_type = raw.split(';', 1)[0].strip().lower()
    return media_type == 'application/json'


def _is_debug_mode():
    return bool(getattr(request, 'session', None) and request.session.debug)


def _json_headers(extra=None):
    headers = {'Content-Type': 'application/json; charset=utf-8'}
    headers.update(svc.get_cors_headers(request.httprequest))
    if extra:
        headers.update(extra)
    return headers


class JsonOdoo19Controller(http.Controller):
    """Odoo 19 compatible REST endpoint: POST /json/2/<model>/<method>."""

    @http.route(
        ['/json/2', '/json/2/<path:subpath>'],
        type='http',
        auth='none',
        methods=['GET', 'POST', 'OPTIONS'],
        csrf=False,
        save_session=False,
    )
    def json2_endpoint(self, subpath=None, **_kw):
        parts = [part for part in (subpath or '').split('/') if part]
        if len(parts) != 2 or request.httprequest.method not in ('POST', 'OPTIONS'):
            if request.httprequest.method == 'OPTIONS':
                return Response(status=204, headers=_json_headers())
            return self._rest_error(
                404, 'werkzeug.exceptions.NotFound',
                'The requested URL was not found on the server.',
                [],
            )

        model_name, method_name = parts
        if request.httprequest.method == 'OPTIONS':
            return Response(status=204, headers=_json_headers())

        if not _has_json_content_type(request.httprequest):
            return self._rest_error(
                415, 'werkzeug.exceptions.UnsupportedMediaType',
                _JSON_CONTENT_TYPE_ERROR, [_JSON_CONTENT_TYPE_ERROR],
            )

        client_ip = svc.get_client_ip(request.httprequest)

        content_length = request.httprequest.content_length
        if content_length and content_length > MAX_BODY_BYTES:
            return self._rest_error(
                413, 'builtins.ValueError',
                'Request body too large.', [],
            )

        try:
            raw = request.httprequest.get_data(as_text=True)
            if len(raw.encode('utf-8')) > MAX_BODY_BYTES:
                return self._rest_error(
                    413, 'builtins.ValueError',
                    'Request body too large.', [],
                )
            params = json.loads(raw) if raw.strip() else {}
        except (ValueError, TypeError) as exc:
            return self._rest_error(
                400, 'builtins.ValueError',
                'Invalid JSON body: %s' % exc, [str(exc)],
            )

        if not isinstance(params, dict):
            return self._rest_error(
                400, 'builtins.ValueError',
                'Request body must be a JSON object.', [],
            )

        db, uid, api_key_id, auth_err = svc.authenticate_from_headers(
            request.httprequest.headers,
            client_ip=client_ip,
            model_name=model_name,
            method_name=method_name,
        )
        if auth_err:
            http_code, exc_name, err_msg = auth_err
            return self._rest_error(http_code, exc_name, err_msg, [err_msg])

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
            return self._rest_error_body(http_code, error_body)

        return self._rest_success(result)

    @staticmethod
    def _rest_success(data):
        body = json.dumps(data, default=str, ensure_ascii=False)
        return Response(body, status=200, headers=_json_headers())

    @staticmethod
    def _rest_error(status, exc_name, message, arguments, debug_tb=None):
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
            headers=_json_headers(),
        )

    @staticmethod
    def _rest_error_body(status, body):
        return Response(
            json.dumps(body, ensure_ascii=False),
            status=status,
            headers=_json_headers(),
        )


class JsonRpc2DocsController(http.Controller):
    """Authenticated documentation and schema endpoints under /jsonrpc2/."""

    def _authenticate_docs(self, model_name=None, method_name=None):
        client_ip = svc.get_client_ip(request.httprequest)
        return svc.authenticate_from_headers(
            request.httprequest.headers,
            client_ip=client_ip,
            model_name=model_name,
            method_name=method_name,
        )

    def _auth_error_response(self, auth_err):
        http_code, exc_name, err_msg = auth_err
        return JsonOdoo19Controller._rest_error(http_code, exc_name, err_msg, [err_msg])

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
            return Response(status=204, headers=_json_headers())

        _db, _uid, _key_id, auth_err = self._authenticate_docs()
        if auth_err:
            return self._auth_error_response(auth_err)

        html_content = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Odoo JSON/2 API Documentation</title>
    <style>
        body { margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #fafafa; color: #111827; }
        .topbar { background: #111827; color: white; padding: 16px 24px; }
        .topbar h1 { margin: 0; font-size: 20px; }
        .content { max-width: 960px; margin: 24px auto; padding: 0 16px 40px; }
        .card { background: white; border: 1px solid #e5e7eb; border-radius: 10px; padding: 20px; margin-bottom: 16px; }
        input, button { padding: 8px 12px; font-size: 14px; border: 1px solid #d1d5db; border-radius: 6px; }
        button { background: #2563eb; color: white; border: none; cursor: pointer; font-weight: 600; }
        pre { background: #111827; color: #e5e7eb; padding: 15px; border-radius: 8px; overflow: auto; white-space: pre-wrap; }
        code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
        a { color: #2563eb; }
    </style>
</head>
<body>
    <div class="topbar">
        <h1>Odoo JSON/2 API Documentation</h1>
    </div>
    <div class="content">
        <div class="card">
            <p>This page requires a valid API key. Use <code>Authorization: Bearer &lt;api_key&gt;</code>.</p>
            <p>
                <a href="/jsonrpc2/openapi.json">OpenAPI 3.0</a> ·
                <a href="/jsonrpc2/postman_collection.json">Postman collection</a> ·
                <a href="/jsonrpc2/models">Accessible models</a>
            </p>
        </div>
        <div class="card">
            <h2>Upgrade warning</h2>
            <p>Version 2.2.0 is not a drop-in replacement for 2.1.0. Existing API keys keep working, but clients written for 2.1.0 must send the new contract: <code>vals_list</code> on create, recordset results as a list of ids, password authentication disabled by default, ORM allowlist, authenticated <code>/jsonrpc2/...</code> docs, and <code>Content-Type: application/json</code> on <code>POST /json/2</code>.</p>
        </div>
        <div class="card">
            <h2>Inspect a model schema</h2>
            <p>
                <input type="text" id="model-input" placeholder="res.partner" value="res.partner">
                <input type="password" id="api-key-input" placeholder="API Key" autocomplete="off">
                <input type="text" id="db-input" placeholder="Database (optional)">
                <button onclick="fetchSchema()">Inspect</button>
            </p>
            <pre id="schema-output">Enter a model and API key.</pre>
        </div>
        <div class="card">
            <h2>REST contract</h2>
            <pre>POST /json/2/&lt;model&gt;/&lt;method&gt;
Authorization: Bearer &lt;api_key&gt;
Content-Type: application/json

{
  "ids": [],
  "context": {},
  "domain": [],
  "fields": ["name"]
}

create requires:
{ "vals_list": [ { "name": "Example" } ], "context": {} }</pre>
        </div>
    </div>
    <script>
        async function fetchSchema() {
            const model = document.getElementById('model-input').value.trim();
            const apiKey = document.getElementById('api-key-input').value.trim();
            const db = document.getElementById('db-input').value.trim();
            const out = document.getElementById('schema-output');
            if (!model) { out.textContent = 'Please enter a model name'; return; }
            const headers = {};
            if (apiKey) headers['Authorization'] = 'Bearer ' + apiKey;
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
</html>"""
        headers = {'Content-Type': 'text/html; charset=utf-8'}
        headers.update(svc.get_cors_headers(request.httprequest))
        return Response(html_content, status=200, headers=headers)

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
            return Response(status=204, headers=_json_headers())

        db, uid, api_key_id, auth_err = self._authenticate_docs(
            model_name=model_name, method_name='fields_get',
        )
        if auth_err:
            return self._auth_error_response(auth_err)

        try:
            schema = svc.get_model_schema(db, uid, model_name, api_key_id=api_key_id)
            return JsonOdoo19Controller._rest_success(schema)
        except svc.JsonRpc2Error as exc:
            return JsonOdoo19Controller._rest_error(
                exc.http_code, exc.exc_name, exc.message, exc.arguments,
            )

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
            return Response(status=204, headers=_json_headers())

        db, uid, api_key_id, auth_err = self._authenticate_docs()
        if auth_err:
            return self._auth_error_response(auth_err)

        try:
            models_list = svc.list_accessible_models(db, uid, api_key_id=api_key_id)
            return JsonOdoo19Controller._rest_success(models_list)
        except svc.JsonRpc2Error as exc:
            return JsonOdoo19Controller._rest_error(
                exc.http_code, exc.exc_name, exc.message, exc.arguments,
            )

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
            return Response(status=204, headers=_json_headers())

        _db, _uid, _key_id, auth_err = self._authenticate_docs()
        if auth_err:
            return self._auth_error_response(auth_err)

        spec = {
            'openapi': '3.0.3',
            'info': {
                'title': 'Odoo JSON/2 API (Odoo 16.0 compatibility layer)',
                'description': (
                    'REST JSON API following the Odoo 19 /json/2 contract. '
                    'create requires vals_list. Recordset results are lists of ids.'
                ),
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
                        'description': 'Target Odoo database name, when required.',
                    },
                },
            },
            'security': [
                {'BearerAuth': [], 'DatabaseHeader': []},
            ],
            'paths': {
                '/json/2/{model}/{method}': {
                    'post': {
                        'summary': 'Execute an allowed ORM method',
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
                                    'examples': {
                                        'search_read': {
                                            'value': {
                                                'domain': [],
                                                'fields': ['name'],
                                                'limit': 5,
                                                'context': {},
                                            },
                                        },
                                        'create': {
                                            'value': {
                                                'vals_list': [{'name': 'Example Partner'}],
                                                'context': {},
                                            },
                                        },
                                    },
                                },
                            },
                        },
                        'responses': {
                            '200': {'description': 'Successful ORM execution'},
                            '400': {'description': 'Invalid JSON'},
                            '401': {'description': 'Unauthorized'},
                            '403': {'description': 'Forbidden'},
                            '404': {'description': 'Missing model or method'},
                            '415': {'description': 'Content-Type must be application/json'},
                            '422': {'description': 'Unprocessable request'},
                            '429': {'description': 'Rate limit exceeded'},
                        },
                    },
                },
                '/jsonrpc2/schema/{model}': {
                    'get': {
                        'summary': 'Get model schema',
                        'parameters': [
                            {'name': 'model', 'in': 'path', 'required': True, 'schema': {'type': 'string'}},
                        ],
                        'responses': {'200': {'description': 'Model schema'}},
                    },
                },
                '/jsonrpc2/models': {
                    'get': {
                        'summary': 'List accessible models',
                        'responses': {'200': {'description': 'List of models'}},
                    },
                },
                '/jsonrpc2': {
                    'post': {
                        'summary': 'JSON-RPC 2.0 envelope',
                        'responses': {'200': {'description': 'JSON-RPC 2.0 response'}},
                    },
                },
            },
        }
        return Response(
            json.dumps(spec, indent=2, ensure_ascii=False),
            status=200,
            headers=_json_headers(),
        )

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
            return Response(status=204, headers=_json_headers())

        _db, _uid, _key_id, auth_err = self._authenticate_docs()
        if auth_err:
            return self._auth_error_response(auth_err)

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
                            'raw': '{\n  "jsonrpc": "2.0",\n  "method": "call",\n  "id": 1,\n  "params": {\n    "db": "{{database}}",\n    "api_key": "{{api_key}}",\n    "model": "res.partner",\n    "method": "search_read",\n    "args": [[]],\n    "kwargs": {"fields": ["name"], "limit": 5, "context": {}}\n  }\n}',
                        },
                        'url': {'raw': '{{base_url}}/jsonrpc2'},
                    },
                },
            ],
        }
        return Response(
            json.dumps(collection, indent=2, ensure_ascii=False),
            status=200,
            headers=_json_headers(),
        )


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
            return Response(status=204, headers=_json_headers())

        client_ip = svc.get_client_ip(request.httprequest)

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
        if len(payloads) > MAX_BATCH_ITEMS:
            return self._json_response(
                svc.build_error_response(
                    svc.INVALID_REQUEST,
                    'Batch request exceeds the maximum of %s items.' % MAX_BATCH_ITEMS,
                ))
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

    @staticmethod
    def _json_response(data, status=200):
        body = json.dumps(data, default=str, ensure_ascii=False)
        return Response(body, status=status, headers=_json_headers())
