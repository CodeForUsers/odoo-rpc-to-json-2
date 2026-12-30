# -*- coding: utf-8 -*-
"""Service layer for JSON/2 REST and JSON-RPC 2.0.

Provides authentication, database resolution, ORM dispatch, and documentation helpers.
"""

import hashlib
import hmac
import inspect
import logging
import time
import traceback

import odoo
from odoo import api, fields as odoo_fields, models as odoo_models, SUPERUSER_ID
from odoo.exceptions import (
    AccessDenied,
    AccessError,
    MissingError,
    UserError,
    ValidationError,
)
from odoo.service.model import PG_CONCURRENCY_ERRORS_TO_RETRY, get_public_method
from odoo.tools import config

_logger = logging.getLogger(__name__)
_AUTH_CONCURRENCY_RETRIES = 8


def _is_concurrency_error(exc):
    return getattr(exc, 'pgcode', None) in PG_CONCURRENCY_ERRORS_TO_RETRY

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
AUTH_ERROR = -32000
ODOO_ACCESS_ERROR = -32001
ODOO_VALIDATION_ERROR = -32002
ODOO_MISSING_ERROR = -32003
ODOO_USER_ERROR = -32004
RATE_LIMIT_ERROR = -32005

# name_get was removed in Odoo 18; keep the allowlist aligned with this branch.
_PUBLIC_ORM_METHODS = frozenset({
    'read', 'search', 'search_read', 'search_count',
    'create', 'write', 'unlink',
    'name_search', 'fields_get',
    'default_get', 'onchange', 'read_group',
    'copy', 'action_archive', 'action_unarchive',
    'exists', 'export_data',
})

_TECHNICAL_PREFIXES = ('ir.', 'jsonrpc2.', 'bus.', 'base.')
_INFRA_MODELS = frozenset({
    'res.users.apikeys',
    'res.users.apikeys.description',
    'res.users.log',
    'res.users.identitycheck',
    'res.users.deletion',
    'res.groups',
    'res.lang',
    'res.company',
    'base',
})
_FORBIDDEN_CONTEXT_KEYS = frozenset({'uid', 'su', 'user', 'sudo'})
_JSONRPC_BATCH_LIMIT = 50
_GENERIC_AUTH_ERROR = 'Invalid or expired API key.'
_GENERIC_IP_ERROR = 'This API key is not authorized from this network.'


def build_success_response(result, request_id):
    return {'jsonrpc': '2.0', 'result': result, 'id': request_id}


def build_error_response(code, message, data=None, request_id=None):
    error = {'code': code, 'message': message}
    if data is not None:
        error['data'] = data
    return {'jsonrpc': '2.0', 'error': error, 'id': request_id}


def validate_request(payload):
    """Validate the minimal JSON-RPC 2.0 structure.

    Returns (True, None) or (False, error_response_dict).
    """
    if not isinstance(payload, dict):
        return False, build_error_response(
            INVALID_REQUEST, 'Request body must be a JSON object.')
    if payload.get('jsonrpc') != '2.0':
        return False, build_error_response(
            INVALID_REQUEST,
            'Missing or invalid "jsonrpc" field (must be "2.0").',
            request_id=payload.get('id'))
    if 'method' not in payload:
        return False, build_error_response(
            INVALID_REQUEST, 'Missing "method" field.',
            request_id=payload.get('id'))
    if 'id' not in payload:
        return False, build_error_response(
            INVALID_REQUEST, 'Missing "id" field.',
            request_id=payload.get('id'))
    return True, None


def sanitize_context(context):
    """Drop context keys that would switch user or enable superuser mode."""
    if not isinstance(context, dict):
        return {}
    return {
        key: value
        for key, value in context.items()
        if key not in _FORBIDDEN_CONTEXT_KEYS
    }


def is_technical_model(model_name):
    if not model_name:
        return False
    if model_name in _INFRA_MODELS:
        return True
    return model_name.startswith(_TECHNICAL_PREFIXES)


def is_model_api_method(method):
    """Return True for @api.model / create-style methods on Odoo 16-18."""
    api_kind = getattr(method, '_api', None)
    if api_kind in ('model', 'model_create'):
        return True
    return bool(getattr(method, '_api_model', False))


def _get_http_request():
    try:
        from odoo.http import request
        request.httprequest  # noqa: B018 - probe the LocalProxy
        return request
    except (RuntimeError, AttributeError, TypeError, KeyError):
        return None


def _list_db_enabled():
    return bool(config.get('list_db'))


def _filtered_databases():
    """Return the dbfilter-restricted database names, or None if listing is disabled."""
    from odoo.http import db_list
    if not _list_db_enabled():
        return None
    try:
        return list(db_list(force=False) or [])
    except AccessDenied:
        return None


def _header_get(headers, name):
    if not headers:
        return ''
    value = headers.get(name)
    if value:
        return value
    lower_name = name.lower()
    for key, header_value in headers.items():
        if key.lower() == lower_name:
            return header_value
    return ''


def resolve_database(requested_db=None):
    """Resolve an allowed database name.

    Never enumerates databases with list_dbs(force=True).
    Returns (db_name, None) or (None, (http_code, exc_name, message)).
    """
    requested_db = (requested_db or '').strip() or None
    http_request = _get_http_request()
    request_db = getattr(http_request, 'db', None) if http_request else None
    filtered = _filtered_databases()
    listing_hidden = filtered is None

    allowed = []
    if request_db:
        allowed.append(request_db)
    if filtered:
        for name in filtered:
            if name not in allowed:
                allowed.append(name)

    def _deny(message, http_code=400):
        if listing_hidden:
            message = 'Database is not available.'
        return None, (http_code, 'builtins.ValueError', message)

    if requested_db:
        if request_db and requested_db == request_db:
            return requested_db, None
        if filtered is not None and requested_db in filtered:
            return requested_db, None
        if listing_hidden and request_db and requested_db == request_db:
            return requested_db, None
        return _deny('The requested database is not allowed.')

    if request_db:
        if filtered is None or not filtered or request_db in filtered:
            return request_db, None
        return _deny('The requested database is not allowed.')

    if filtered is not None and len(filtered) == 1:
        return filtered[0], None

    return _deny(
        'Missing X-Odoo-Database header. Required when multiple databases are available.'
    )


def assert_database_allowed(db_name):
    """Raise AccessError-style tuple if registry access would target an unfiltered db."""
    db_name, error = resolve_database(db_name)
    return db_name, error


def get_cors_headers(origin=None, db_name=None):
    """Return CORS headers for an allowed Origin. Empty config means no CORS."""
    if not db_name or not origin:
        return {}
    try:
        registry = odoo.registry(db_name)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            raw = env['ir.config_parameter'].sudo().get_param('jsonrpc2.cors_origins', '') or ''
    except Exception:
        _logger.warning('Unable to read jsonrpc2.cors_origins', exc_info=True)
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


def password_auth_enabled(db_name):
    try:
        registry = odoo.registry(db_name)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            value = env['ir.config_parameter'].sudo().get_param(
                'jsonrpc2.allow_password_auth', 'False'
            )
    except Exception:
        _logger.warning('Unable to read jsonrpc2.allow_password_auth', exc_info=True)
        return False
    return str(value).strip().lower() in ('1', 'true', 'yes')


def _load_active_user(env, uid):
    user = env['res.users'].with_context(active_test=False).browse(uid)
    if not user.exists() or not user.active:
        return None
    return user


def _check_native_apikey(env, raw_key):
    """Try Odoo native res.users.apikeys if the model exists."""
    if 'res.users.apikeys' not in env:
        return None
    apikeys = env['res.users.apikeys'].sudo()
    try:
        uid = apikeys._check_credentials(scope='rpc', key=raw_key)
        if uid:
            return uid
    except (TypeError, AttributeError, AccessError, AccessDenied):
        try:
            uid = apikeys._check_credentials(raw_key)
            if uid:
                return uid
        except (TypeError, AttributeError, AccessError, AccessDenied):
            return None
    return None


def _key_allows_technical_model(key_rec, model_name):
    if not key_rec or not key_rec.allowed_model_ids:
        return False
    return key_rec.check_model_allowed(model_name)


def _enforce_model_access(model_name, key_rec=None, check_model_acl=True):
    if not model_name:
        return None
    if is_technical_model(model_name) and not _key_allows_technical_model(key_rec, model_name):
        return (403, 'Access to this model is not permitted.')
    if key_rec and not key_rec.check_model_allowed(model_name):
        return (403, f'Access to model "{model_name}" is not permitted for this API key.')
    return None


def _enforce_method_access(method_name, key_rec=None):
    if not method_name:
        return None
    if method_name not in _PUBLIC_ORM_METHODS:
        return (403, f'Calling method "{method_name}" is not permitted.')
    if key_rec and not key_rec.check_method_allowed(method_name):
        return (403, f'Calling method "{method_name}" is not permitted for this API key.')
    return None


def authenticate_from_headers(headers, client_ip=None, model_name=None, method_name=None):
    """Parse Bearer token and resolve the target database.

    Returns (db, uid, None, meta) on success or (None, None, error_tuple, None).
    error_tuple is (http_code, exc_name, message).
    """
    auth_header = _header_get(headers, 'Authorization')
    raw_key = None
    if auth_header:
        parts = auth_header.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == 'bearer':
            raw_key = parts[1].strip()

    if not raw_key:
        return None, None, (
            401, 'odoo.exceptions.AccessDenied',
            'Missing or malformed Authorization header. Expected: Authorization: Bearer <api_key>'
        ), None

    requested_db = _header_get(headers, 'X-Odoo-Database').strip()
    db, db_error = resolve_database(requested_db or None)
    if db_error:
        http_code, exc_name, message = db_error
        return None, None, (http_code, exc_name, message), None

    uid, auth_error, meta = _validate_api_key_and_rules(
        db, raw_key, client_ip=client_ip, model_name=model_name, method_name=method_name
    )
    if auth_error:
        http_code, msg = auth_error
        exc_type = 'odoo.exceptions.AccessError' if http_code == 403 else (
            'odoo.exceptions.RateLimitError' if http_code == 429 else 'odoo.exceptions.AccessDenied'
        )
        return None, None, (http_code, exc_type, msg), None

    return db, uid, None, meta


def _validate_api_key_and_rules(db, raw_key, client_ip=None, model_name=None, method_name=None):
    """Validate a module API key or a native Odoo API key.

    Returns (uid, None, meta) on success or (None, (http_status, message), None).
    """
    if not raw_key:
        return None, (401, _GENERIC_AUTH_ERROR), None

    key_hash = hashlib.sha256(raw_key.encode('utf-8')).hexdigest()
    last_error = None
    for attempt in range(_AUTH_CONCURRENCY_RETRIES):
        try:
            registry = odoo.registry(db)
            with registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                key_rec = env['jsonrpc2.api.key'].sudo().search([
                    ('key_hash', '=', key_hash),
                    ('active', '=', True),
                ], limit=1)

                native_uid = None
                if key_rec:
                    if not hmac.compare_digest(key_rec.key_hash or '', key_hash):
                        return None, (401, _GENERIC_AUTH_ERROR), None
                    if key_rec.expires_at and key_rec.expires_at < odoo_fields.Datetime.now():
                        return None, (401, _GENERIC_AUTH_ERROR), None
                    uid = key_rec.user_id.id
                else:
                    native_uid = _check_native_apikey(env, raw_key)
                    if not native_uid:
                        return None, (401, _GENERIC_AUTH_ERROR), None
                    uid = native_uid
                    key_rec = env['jsonrpc2.api.key']

                user = _load_active_user(env, uid)
                if not user:
                    return None, (401, _GENERIC_AUTH_ERROR), None

                if key_rec:
                    if key_rec.allowed_ips and not key_rec.check_ip_allowed(client_ip):
                        _logger.warning("API key '%s' rejected for unauthorized IP", key_rec.name)
                        return None, (403, _GENERIC_IP_ERROR), None

                model_error = _enforce_model_access(model_name, key_rec if key_rec else None)
                if model_error:
                    return None, model_error, None

                method_error = _enforce_method_access(method_name, key_rec if key_rec else None)
                if method_error:
                    return None, method_error, None

                api_key_id = False
                if key_rec:
                    rate_ok, rate_msg = key_rec.consume_rate_limit()
                    if not rate_ok:
                        return None, (429, rate_msg), None
                    key_rec.touch_last_used()
                    api_key_id = key_rec.id

                return uid, None, {
                    'api_key_id': api_key_id,
                    'auth_method': 'api_key',
                    'key_record_id': api_key_id,
                }

        except Exception as exc:
            if _is_concurrency_error(exc) and attempt + 1 < _AUTH_CONCURRENCY_RETRIES:
                last_error = exc
                time.sleep(0.01 * (attempt + 1))
                continue
            if _is_concurrency_error(exc):
                raise
            _logger.warning('Error validating API key', exc_info=True)
            return None, (401, 'Authentication error.'), None
    raise last_error


def _map_orm_exception(exc, debug):
    tb = traceback.format_exc() if debug else None
    if isinstance(exc, AttributeError):
        message = exc.args[0] if exc.args else 'Method not found.'
        return (404, 'werkzeug.exceptions.NotFound', message, [message], tb)
    if isinstance(exc, AccessError):
        return (403, 'odoo.exceptions.AccessError', str(exc), list(exc.args), tb)
    if isinstance(exc, ValidationError):
        return (422, 'odoo.exceptions.ValidationError', str(exc), list(exc.args), tb)
    if isinstance(exc, MissingError):
        return (404, 'odoo.exceptions.MissingError', str(exc), list(exc.args), tb)
    if isinstance(exc, UserError):
        return (422, 'odoo.exceptions.UserError', str(exc), list(exc.args), tb)
    if isinstance(exc, TypeError):
        return (422, 'builtins.TypeError', str(exc), list(exc.args), tb)
    _logger.exception('JSON/2 internal error')
    return (
        500,
        type(exc).__module__ + '.' + type(exc).__qualname__,
        'Internal server error.',
        [str(exc)] if debug else [],
        tb,
    )


def _call_rest_method(records, method_name, func, kwargs):
    if method_name == 'create':
        vals_list = kwargs.get('vals_list')
        if not isinstance(vals_list, list) or any(not isinstance(item, dict) for item in vals_list):
            raise TypeError("create requires 'vals_list' as a list of dictionaries.")
        extra = {key: value for key, value in kwargs.items() if key != 'vals_list'}
        if extra:
            raise TypeError('create only accepts ids, context and vals_list.')
        return records.create(vals_list)

    signature = inspect.signature(inspect.unwrap(func))
    signature.bind(records, **kwargs)
    return func(records, **kwargs)


def execute_orm(db, uid, model_name, method_name, params, client_ip, debug, api_key_id=None):
    """Execute a JSON/2 REST ORM call following the Odoo 19 contract."""
    if not isinstance(params, dict):
        params = {}

    t0 = time.time()
    try:
        registry = odoo.registry(db)
        with registry.cursor() as cr:
            env = api.Environment(cr, uid, {})
            key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else env['jsonrpc2.api.key']

            if model_name not in env:
                elapsed = (time.time() - t0) * 1000
                message = f'Model "{model_name}" not found.'
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', message, elapsed, client_ip, api_key_id=api_key_id)
                return None, (404, 'werkzeug.exceptions.NotFound', message, [message], None)

            model_error = _enforce_model_access(model_name, key_rec if key_rec else None)
            if model_error:
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', model_error[1], elapsed, client_ip, api_key_id=api_key_id)
                return None, (model_error[0], 'odoo.exceptions.AccessError',
                              model_error[1], [model_error[1]], None)

            method_error = _enforce_method_access(method_name, key_rec if key_rec else None)
            if method_error:
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', method_error[1], elapsed, client_ip, api_key_id=api_key_id)
                return None, (method_error[0], 'odoo.exceptions.AccessError',
                              method_error[1], [method_error[1]], None)

            ids = params.get('ids', []) or []
            if ids and (not isinstance(ids, list) or any(not isinstance(item, int) for item in ids)):
                raise TypeError("'ids' must be a list of integers.")
            context = sanitize_context(params.get('context') or {})
            kwargs = {key: value for key, value in params.items() if key not in ('ids', 'context')}

            Model = env[model_name].with_context(context)
            try:
                func = get_public_method(Model, method_name)
            except AttributeError as exc:
                elapsed = (time.time() - t0) * 1000
                message = exc.args[0] if exc.args else f'Method "{method_name}" not found.'
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', message, elapsed, client_ip, api_key_id=api_key_id)
                return None, (404, 'werkzeug.exceptions.NotFound', message, [message], None)
            except AccessError as exc:
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', str(exc), elapsed, client_ip, api_key_id=api_key_id)
                return None, (403, 'odoo.exceptions.AccessError', str(exc), list(exc.args),
                              traceback.format_exc() if debug else None)

            if is_model_api_method(func) and ids:
                message = f'cannot call {model_name}.{method_name} with ids'
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', message, elapsed, client_ip, api_key_id=api_key_id)
                return None, (422, 'werkzeug.exceptions.UnprocessableEntity',
                              message, [message], None)

            records = Model.browse(ids)
            result = _call_rest_method(records, method_name, func, kwargs)
            if isinstance(result, odoo_models.BaseModel):
                result = result.ids

        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'success', None, elapsed, client_ip, api_key_id=api_key_id)
        return result, None

    except (AccessError, ValidationError, MissingError, UserError, TypeError, AttributeError) as exc:
        elapsed = (time.time() - t0) * 1000
        exc_info = _map_orm_exception(exc, debug)
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'error', exc_info[2], elapsed, client_ip, api_key_id=api_key_id)
        return None, exc_info
    except Exception as exc:
        elapsed = (time.time() - t0) * 1000
        exc_info = _map_orm_exception(exc, debug)
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'error', str(exc), elapsed, client_ip, api_key_id=api_key_id)
        return None, exc_info


class _AuthError(Exception):
    def __init__(self, message, code=AUTH_ERROR):
        super().__init__(message)
        self.code = code


def _authenticate_password(db, login, password):
    """Authenticate with login/password using the Odoo 18 credential dict."""
    if not password_auth_enabled(db):
        raise _AuthError('Password authentication is disabled.')
    try:
        auth_info = odoo.registry(db)['res.users'].authenticate(
            db,
            {'type': 'password', 'login': login, 'password': password},
            {'interactive': False},
        )
    except AccessDenied:
        auth_info = False
    uid = auth_info.get('uid') if isinstance(auth_info, dict) else auth_info
    if not uid:
        return False
    registry = odoo.registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        user = _load_active_user(env, uid)
        if not user:
            return False
    return uid


def _resolve_legacy_auth(params, client_ip=None):
    """Resolve credentials from the JSON-RPC params body."""
    requested_db = params.get('db')
    db, db_error = resolve_database(requested_db)
    if db_error:
        raise _AuthError(db_error[2])

    model_name = params.get('model')
    method_name = params.get('method')

    raw_key = params.get('api_key')
    if raw_key:
        uid, auth_error, meta = _validate_api_key_and_rules(
            db, raw_key, client_ip=client_ip, model_name=model_name, method_name=method_name
        )
        if auth_error:
            http_code, msg = auth_error
            code = RATE_LIMIT_ERROR if http_code == 429 else (
                ODOO_ACCESS_ERROR if http_code == 403 else AUTH_ERROR
            )
            raise _AuthError(msg, code=code)
        return db, uid, 'api_key', meta

    login = params.get('login')
    password = params.get('password')
    if not login or not password:
        raise _AuthError('Provide "login"+"password" or "api_key" in params.')
    uid = _authenticate_password(db, login, password)
    if not uid:
        raise _AuthError('Invalid login or password.')
    return db, uid, 'password', {'api_key_id': False, 'auth_method': 'password'}


def dispatch(payload, client_ip=None, debug=False):
    """Dispatch a JSON-RPC 2.0 envelope."""
    request_id = payload.get('id')
    params = payload.get('params') or {}
    method = payload.get('method')
    t0 = time.time()
    api_key_id = False
    db = None
    uid = None
    auth_method = None

    try:
        db, uid, auth_method, meta = _resolve_legacy_auth(params, client_ip=client_ip)
        api_key_id = (meta or {}).get('api_key_id') or False
    except _AuthError as exc:
        return build_error_response(exc.code, str(exc), request_id=request_id)

    model_name = params.get('model', '')
    model_method = params.get('method', '')

    try:
        if method == 'call':
            result = _handle_call(db, uid, params, api_key_id=api_key_id)
        elif method == 'authenticate':
            result = {'uid': uid}
            model_method = 'authenticate'
        else:
            return build_error_response(
                METHOD_NOT_FOUND,
                f'Unknown RPC method "{method}". Supported: "call", "authenticate".',
                request_id=request_id)

    except AccessError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip, api_key_id=api_key_id)
        return build_error_response(
            ODOO_ACCESS_ERROR, str(exc),
            data={'type': 'access_error', 'exception_type': 'odoo.exceptions.AccessError'},
            request_id=request_id)

    except ValidationError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip, api_key_id=api_key_id)
        return build_error_response(
            ODOO_VALIDATION_ERROR, str(exc),
            data={'type': 'validation_error'},
            request_id=request_id)

    except MissingError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip, api_key_id=api_key_id)
        return build_error_response(
            ODOO_MISSING_ERROR, str(exc),
            data={'type': 'missing_error'},
            request_id=request_id)

    except UserError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip, api_key_id=api_key_id)
        return build_error_response(
            ODOO_USER_ERROR, str(exc),
            data={'type': 'user_error'},
            request_id=request_id)

    except Exception as exc:
        elapsed = (time.time() - t0) * 1000
        _logger.exception('JSON-RPC 2.0 internal error')
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip, api_key_id=api_key_id)
        error_data = {'type': 'internal_error'}
        if debug:
            error_data['traceback'] = traceback.format_exc()
        return build_error_response(
            INTERNAL_ERROR, 'Internal server error.',
            data=error_data, request_id=request_id)

    elapsed = (time.time() - t0) * 1000
    _log_call(db, uid, auth_method, request_id, method, model_name,
              model_method, 'success', None, elapsed, client_ip, api_key_id=api_key_id)
    return build_success_response(result, request_id)


def _serialize_jsonrpc_result(result, method_name, args):
    """Serialize recordsets like odoo.api.call_kw."""
    if not isinstance(result, odoo_models.BaseModel):
        return result
    if method_name == 'create' or getattr(type(result).create, '_api', None) == 'model_create':
        if method_name == 'create':
            first_arg = args[0] if args else None
            if isinstance(first_arg, dict):
                return result.id
            return result.ids
    return result.ids


def _handle_call(db, uid, params, api_key_id=None):
    """Execute the ORM method specified in JSON-RPC params."""
    model_name = params.get('model')
    model_method = params.get('method')

    if not model_name:
        raise UserError('Missing "model" in params.')
    if not model_method:
        raise UserError('Missing "method" in params.')

    args = list(params.get('args') or [])
    kwargs = dict(params.get('kwargs') or {})
    extra_context = params.get('context') or kwargs.pop('context', None) or {}
    extra_context = sanitize_context(extra_context)

    registry = odoo.registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, uid, extra_context)
        key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else env['jsonrpc2.api.key']

        if model_name not in env:
            raise UserError(f'Model "{model_name}" not found.')

        model_error = _enforce_model_access(model_name, key_rec if key_rec else None)
        if model_error:
            raise AccessError(model_error[1])
        method_error = _enforce_method_access(model_method, key_rec if key_rec else None)
        if method_error:
            raise AccessError(method_error[1])

        model = env[model_name]
        try:
            func = get_public_method(model, model_method)
        except AttributeError as exc:
            raise UserError(exc.args[0] if exc.args else 'Method not found.') from exc

        if is_model_api_method(func):
            result = func(model, *args, **kwargs)
        else:
            if not args or not isinstance(args[0], (list, tuple)):
                raise UserError('Record methods require a list of ids as the first argument.')
            ids = list(args[0])
            if any(not isinstance(item, int) for item in ids):
                raise UserError('Record ids must be integers.')
            records = model.browse(ids)
            result = func(records, *args[1:], **kwargs)

        result = _serialize_jsonrpc_result(result, model_method, args)

    return result


def batch_limit():
    return _JSONRPC_BATCH_LIMIT


def _log_call(db, uid, auth_method, request_id, rpc_method,
              model_name, model_method, state, error_message,
              duration_ms, client_ip, api_key_id=None):
    """Emit a Python log line and persist an audit row."""
    _logger.info(
        'JSONRPC2 | db=%s uid=%s rpc=%s model=%s.%s state=%s '
        'duration=%.1fms id=%s ip=%s',
        db, uid, rpc_method, model_name, model_method,
        state, duration_ms, request_id, client_ip,
    )
    try:
        registry = odoo.registry(db)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            env['jsonrpc2.api.log'].create({
                'database': db,
                'user_id': uid,
                'api_key_id': api_key_id or False,
                'auth_method': auth_method,
                'jsonrpc_id': str(request_id) if request_id is not None else '',
                'rpc_method': rpc_method or '',
                'model_name': model_name or '',
                'model_method': model_method or '',
                'state': state,
                'error_message': error_message or '',
                'duration_ms': duration_ms,
                'client_ip': client_ip or '',
            })
    except Exception:
        _logger.warning(
            'Failed to persist JSON-RPC 2.0 audit log', exc_info=True)


def get_model_schema(db, uid, model_name, api_key_id=None):
    """Generate JSON schema and field metadata for model_name."""
    registry = odoo.registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, uid, {})
        key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else env['jsonrpc2.api.key']
        if model_name not in env:
            raise UserError(f'Model "{model_name}" not found.')
        model_error = _enforce_model_access(model_name, key_rec if key_rec else None)
        if model_error:
            raise AccessError(model_error[1])

        model = env[model_name]
        if not model.has_access('read'):
            raise AccessError(f'You cannot read model "{model_name}".')
        fields_info = model.fields_get()

        type_mapping = {
            'char': 'string',
            'text': 'string',
            'html': 'string',
            'integer': 'integer',
            'float': 'number',
            'monetary': 'number',
            'boolean': 'boolean',
            'date': 'string (YYYY-MM-DD)',
            'datetime': 'string (YYYY-MM-DD HH:MM:SS)',
            'binary': 'string (base64)',
            'selection': 'string (selection)',
            'many2one': 'integer (id)',
            'one2many': 'array of integers/commands',
            'many2many': 'array of integers/commands',
        }

        properties = {}
        for fname, finfo in sorted(fields_info.items()):
            ftype = finfo.get('type')
            prop = {
                'type': type_mapping.get(ftype, ftype),
                'odoo_type': ftype,
                'string': finfo.get('string', fname),
                'required': finfo.get('required', False),
                'readonly': finfo.get('readonly', False),
            }
            if finfo.get('help'):
                prop['help'] = finfo['help']
            if finfo.get('selection'):
                prop['selection'] = finfo['selection']
            if finfo.get('relation'):
                prop['relation'] = finfo['relation']
            properties[fname] = prop

        methods = {
            'search_read': {
                'description': 'Search records and return selected field values.',
                'example_payload': {
                    'domain': [['id', '>', 0]],
                    'fields': list(properties.keys())[:6],
                    'limit': 10,
                    'order': 'id desc',
                    'context': {},
                },
            },
            'create': {
                'description': 'Create records using vals_list.',
                'example_payload': {
                    'vals_list': [{
                        fname: f"Sample {prop['string']}"
                        for fname, prop in list(properties.items())[:3]
                        if not prop['readonly'] and prop['odoo_type'] in ('char', 'text')
                    }],
                    'context': {},
                },
            },
            'write': {
                'description': 'Update one or multiple records by ID.',
                'example_payload': {
                    'ids': [1],
                    'vals': {
                        fname: 'Updated value'
                        for fname, prop in list(properties.items())[:1]
                        if not prop['readonly'] and prop['odoo_type'] in ('char', 'text')
                    },
                },
            },
            'unlink': {
                'description': 'Delete records by ID list.',
                'example_payload': {
                    'ids': [1],
                },
            },
            'fields_get': {
                'description': 'Inspect raw field definitions and metadata.',
                'example_payload': {},
            },
        }

        return {
            'model': model_name,
            'description': getattr(model, '_description', model_name),
            'fields_count': len(properties),
            'properties': properties,
            'supported_methods': methods,
        }


def list_accessible_models(db, uid, api_key_id=None):
    """Return models the authenticated user can read, skipping technical models."""
    registry = odoo.registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, uid, {})
        key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else env['jsonrpc2.api.key']
        models_list = []
        for model_name in sorted(registry.models):
            Model = env[model_name]
            if Model._transient:
                continue
            if is_technical_model(model_name) and not _key_allows_technical_model(
                    key_rec if key_rec else None, model_name):
                continue
            if key_rec and not key_rec.check_model_allowed(model_name):
                continue
            if not Model.has_access('read'):
                continue
            models_list.append({
                'model': model_name,
                'name': Model._description or model_name,
                'state': 'base',
            })
        return models_list
