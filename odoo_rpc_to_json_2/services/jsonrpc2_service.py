# -*- coding: utf-8 -*-
"""Service layer for the JSON/2 REST API and the JSON-RPC 2.0 envelope."""

from datetime import timedelta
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
from odoo.http import db_filter, db_list, request
from odoo.service.model import PG_CONCURRENCY_ERRORS_TO_RETRY, get_public_method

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

# Keep in sync with the REST and JSON-RPC dispatchers.
_PUBLIC_ORM_METHODS = frozenset({
    'read', 'search', 'search_read', 'search_count',
    'create', 'write', 'unlink',
    'name_get', 'name_search', 'fields_get',
    'default_get', 'onchange', 'read_group',
    'copy', 'action_archive', 'action_unarchive',
    'exists', 'export_data',
})

_TECHNICAL_PREFIXES = ('ir.', 'jsonrpc2.', 'bus.')
_INFRASTRUCTURE_MODELS = frozenset({
    'res.users.apikeys',
    'res.users.apikeys.description',
    'res.users.identitycheck',
    'res.users.log',
})
_FORBIDDEN_CONTEXT_KEYS = frozenset({'uid', 'su'})
_LAST_USED_INTERVAL = timedelta(seconds=60)
_GENERIC_AUTH_ERROR = 'Invalid or expired API key.'
_GENERIC_INACTIVE_ERROR = 'Invalid or expired credentials.'


class JsonRpc2Error(Exception):
    """HTTP-oriented error used by REST helpers."""

    def __init__(self, http_code, exc_name, message, arguments=None):
        super().__init__(message)
        self.http_code = http_code
        self.exc_name = exc_name
        self.message = message
        self.arguments = arguments if arguments is not None else [message]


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


def _http_request():
    """Return the current HTTP request, or None outside a request context."""
    try:
        httprequest = request.httprequest
    except RuntimeError:
        return None
    if httprequest is None:
        return None
    return request


def list_filtered_databases():
    """Return (db_names, enumerated).

    ``enumerated`` is False when ``list_db`` is disabled and names must not
    leak in error messages.
    """
    httprequest = None
    req = _http_request()
    if req is not None:
        httprequest = req.httprequest
    host = None
    if httprequest is not None:
        host = httprequest.environ.get('HTTP_HOST')

    try:
        names = list(db_list(force=False, host=host))
        return names, True
    except AccessDenied:
        configured = odoo.tools.config.get('db_name') or ''
        names = [name.strip() for name in configured.split(',') if name.strip()]
        if names:
            try:
                names = list(db_filter(names, host=host))
            except RuntimeError:
                names = list(names)
            return names, False
        if req is not None and getattr(req, 'db', None):
            return [req.db], False
        return [], False
    except RuntimeError:
        # No bound HTTP request (unit tests). Filter the unforced list if possible.
        try:
            names = list(odoo.service.db.list_dbs(force=False))
        except AccessDenied:
            configured = odoo.tools.config.get('db_name') or ''
            names = [name.strip() for name in configured.split(',') if name.strip()]
            return names, False
        try:
            names = list(db_filter(names, host=host or ''))
        except RuntimeError:
            pass
        return names, True


def resolve_database(requested_name=None):
    """Resolve a database name using request.db and the filtered db list.

    Never calls ``list_dbs(force=True)``. Raises JsonRpc2Error on failure.
    """
    requested = (requested_name or '').strip() or None
    req = _http_request()
    request_db = getattr(req, 'db', None) if req is not None else None
    filtered, enumerated = list_filtered_databases()
    filtered_set = set(filtered)

    def _unknown_db_error():
        if enumerated:
            return JsonRpc2Error(
                400, 'builtins.ValueError',
                'Unknown or unauthorized database.',
            )
        return JsonRpc2Error(
            400, 'builtins.ValueError',
            'Database selection failed.',
        )

    if requested:
        if filtered_set and requested not in filtered_set:
            raise _unknown_db_error()
        if not filtered_set:
            if request_db and requested == request_db:
                return requested
            raise _unknown_db_error()
        return requested

    if request_db:
        if filtered_set and request_db not in filtered_set:
            raise _unknown_db_error()
        return request_db

    if len(filtered) == 1:
        return filtered[0]

    if enumerated:
        raise JsonRpc2Error(
            400, 'builtins.ValueError',
            'Missing X-Odoo-Database header. Required when multiple databases are available.',
        )
    raise JsonRpc2Error(
        400, 'builtins.ValueError',
        'Missing database name.',
    )


def ensure_database_allowed(db_name):
    """Reject registry access for databases outside the filtered list."""
    if not db_name:
        raise JsonRpc2Error(400, 'builtins.ValueError', 'Missing database name.')
    filtered, enumerated = list_filtered_databases()
    req = _http_request()
    request_db = getattr(req, 'db', None) if req is not None else None
    if filtered and db_name not in filtered:
        if enumerated:
            raise JsonRpc2Error(400, 'builtins.ValueError', 'Unknown or unauthorized database.')
        raise JsonRpc2Error(400, 'builtins.ValueError', 'Database selection failed.')
    if not filtered and request_db and db_name != request_db:
        raise JsonRpc2Error(400, 'builtins.ValueError', 'Database selection failed.')
    return db_name


def get_client_ip(httprequest):
    """Return the client IP. Odoo proxy_mode already rewrites remote_addr."""
    return (httprequest.remote_addr or '').strip()


def get_cors_headers(httprequest):
    """Return CORS headers for an allowed Origin, or an empty dict."""
    origin = httprequest.headers.get('Origin') if httprequest is not None else None
    if not origin:
        return {}
    allowed = _cors_origin_list()
    if origin not in allowed:
        return {}
    return {
        'Access-Control-Allow-Origin': origin,
        'Access-Control-Allow-Methods': 'POST, GET, OPTIONS',
        'Access-Control-Allow-Headers': 'Authorization, Content-Type, X-Odoo-Database, Accept',
        'Access-Control-Max-Age': '86400',
        'Vary': 'Origin',
    }


def _cors_origin_list():
    req = _http_request()
    raw = ''
    if req is not None and getattr(req, 'db', None):
        try:
            raw = req.env['ir.config_parameter'].sudo().get_param('jsonrpc2.cors_origins', '') or ''
        except Exception:
            raw = ''
    if not raw:
        # Fall back to the first filtered database so OPTIONS can be answered.
        try:
            db_name = resolve_database()
        except JsonRpc2Error:
            return []
        try:
            registry = odoo.registry(db_name)
            with registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                raw = env['ir.config_parameter'].sudo().get_param('jsonrpc2.cors_origins', '') or ''
        except Exception:
            return []
    return [item.strip() for item in raw.split(',') if item.strip()]


def _config_is_true(env, key):
    value = (env['ir.config_parameter'].sudo().get_param(key, 'False') or '').strip().lower()
    return value in ('true', '1', 'yes')


def is_technical_model(model_name):
    if not model_name:
        return False
    if model_name.startswith(_TECHNICAL_PREFIXES):
        return True
    return model_name in _INFRASTRUCTURE_MODELS


def sanitize_context(context):
    """Copy a client context and drop keys that could elevate privileges."""
    if not context:
        return {}
    if not isinstance(context, dict):
        raise JsonRpc2Error(422, 'builtins.ValueError', 'context must be a JSON object.')
    return {key: value for key, value in context.items() if key not in _FORBIDDEN_CONTEXT_KEYS}


def _is_api_model_method(method):
    current = method
    for _unused in range(8):
        api_kind = getattr(current, '_api', None)
        if api_kind in ('model', 'model_create') or getattr(current, '_api_model', False):
            return True
        wrapped = getattr(current, '__wrapped__', None)
        if wrapped is None or wrapped is current:
            break
        current = wrapped
    try:
        unwrapped = inspect.unwrap(method)
    except (ValueError, AttributeError):
        unwrapped = method
    api_kind = getattr(unwrapped, '_api', None)
    return api_kind in ('model', 'model_create') or getattr(unwrapped, '_api_model', False)


def _user_has_read_access(env, model_name):
    try:
        return env[model_name].check_access_rights('read', raise_exception=False)
    except AccessError:
        return False


def assert_model_method_allowed(env, model_name, method_name, key_rec=None, require_read=False):
    """Apply technical-model, ACL, allowlist and public-method checks."""
    if model_name not in env:
        raise JsonRpc2Error(
            404, 'odoo.exceptions.MissingError',
            'Model "%s" not found.' % model_name,
        )

    if is_technical_model(model_name):
        listed = bool(key_rec and key_rec.check_model_allowed(model_name) and key_rec.allowed_model_ids)
        if not listed:
            raise JsonRpc2Error(
                403, 'odoo.exceptions.AccessError',
                'Access to this model is not permitted.',
            )
        if not _user_has_read_access(env, model_name):
            raise JsonRpc2Error(
                403, 'odoo.exceptions.AccessError',
                'Access to this model is not permitted.',
            )

    if key_rec is not None:
        if not key_rec.check_model_allowed(model_name):
            raise JsonRpc2Error(
                403, 'odoo.exceptions.AccessError',
                'Access to this model is not permitted for this API key.',
            )
        if method_name and not key_rec.check_method_allowed(method_name):
            raise JsonRpc2Error(
                403, 'odoo.exceptions.AccessError',
                'Calling this method is not permitted for this API key.',
            )

    if require_read and not _user_has_read_access(env, model_name):
        raise JsonRpc2Error(
            403, 'odoo.exceptions.AccessError',
            'Access to this model is not permitted.',
        )

    if not method_name:
        return None

    if method_name not in _PUBLIC_ORM_METHODS:
        raise JsonRpc2Error(
            403, 'odoo.exceptions.AccessError',
            'Calling this method is not permitted.',
        )

    model = env[model_name]
    try:
        public_method = get_public_method(model, method_name)
    except AttributeError:
        raise JsonRpc2Error(
            404, 'odoo.exceptions.MissingError',
            'Method "%s" not found on model "%s".' % (method_name, model_name),
        )
    except AccessError as exc:
        raise JsonRpc2Error(
            403, 'odoo.exceptions.AccessError',
            str(exc),
        )
    return public_method


def _extract_bearer_token(headers):
    auth_header = headers.get('Authorization') or headers.get('authorization') or ''
    if not auth_header:
        return None
    parts = auth_header.strip().split(None, 1)
    if len(parts) == 2 and parts[0].lower() == 'bearer':
        token = parts[1].strip()
        return token or None
    return None


def _load_active_user(env, uid):
    user = env['res.users'].with_context(active_test=False).browse(uid)
    if not user.exists() or not user.active:
        return env['res.users']
    return user


def _try_native_apikey(env, raw_key):
    """Return a uid for a native res.users.apikeys token, or None."""
    if 'res.users.apikeys' not in env:
        return None
    checker = getattr(env['res.users.apikeys'].sudo(), '_check_credentials', None)
    if not callable(checker):
        return None
    try:
        uid = checker(scope='rpc', key=raw_key)
    except TypeError:
        try:
            uid = checker(raw_key, {'interactive': False})
        except (TypeError, AccessDenied, AccessError):
            return None
    except (AccessDenied, AccessError):
        return None
    if not uid:
        return None
    return uid


def _touch_last_used(key_rec):
    now = odoo_fields.Datetime.now()
    last_used = key_rec.last_used
    if last_used and last_used > now - _LAST_USED_INTERVAL:
        return
    key_rec.sudo().write({'last_used': now})


def _validate_module_key(env, raw_key, client_ip, consume_limit=True):
    key_hash = hashlib.sha256(raw_key.encode('utf-8')).hexdigest()
    key_rec = env['jsonrpc2.api.key'].sudo().search([
        ('key_hash', '=', key_hash),
        ('active', '=', True),
    ], limit=1)
    if not key_rec:
        return None, None, (401, _GENERIC_AUTH_ERROR)

    stored_hash = key_rec.sudo().key_hash or ''
    if not hmac.compare_digest(stored_hash, key_hash):
        return None, None, (401, _GENERIC_AUTH_ERROR)

    if key_rec.expires_at and key_rec.expires_at < odoo_fields.Datetime.now():
        return None, None, (401, _GENERIC_AUTH_ERROR)

    if key_rec.allowed_ips and not key_rec.check_ip_allowed(client_ip):
        _logger.warning('API key %s rejected by IP allowlist', key_rec.id)
        return None, None, (403, 'IP address is not authorized for this API key.')

    user = _load_active_user(env, key_rec.user_id.id)
    if not user:
        return None, None, (401, _GENERIC_INACTIVE_ERROR)

    if consume_limit:
        rate_ok, rate_msg = key_rec.consume_rate_limit()
        if not rate_ok:
            return None, None, (429, rate_msg)

    _touch_last_used(key_rec)
    return user.id, key_rec, None


def authenticate_api_key(db, raw_key, client_ip=None, consume_limit=True):
    """Validate a Bearer token against module keys, then native RPC keys.

    Returns (uid, key_id, auth_error) where auth_error is (http_code, message) or None.
    """
    if not raw_key:
        return None, None, (401, _GENERIC_AUTH_ERROR)

    last_error = None
    for attempt in range(_AUTH_CONCURRENCY_RETRIES):
        try:
            ensure_database_allowed(db)
            registry = odoo.registry(db)
            with registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                uid, key_rec, error = _validate_module_key(
                    env, raw_key, client_ip, consume_limit=consume_limit,
                )
                if not error:
                    return uid, key_rec.id, None
                if error[0] != 401:
                    return None, None, error

                native_uid = _try_native_apikey(env, raw_key)
                if not native_uid:
                    return None, None, (401, _GENERIC_AUTH_ERROR)
                user = _load_active_user(env, native_uid)
                if not user:
                    return None, None, (401, _GENERIC_INACTIVE_ERROR)
                return user.id, None, None
        except JsonRpc2Error as exc:
            return None, None, (exc.http_code, exc.message)
        except AccessDenied:
            return None, None, (401, _GENERIC_AUTH_ERROR)
        except Exception as exc:
            if _is_concurrency_error(exc) and attempt + 1 < _AUTH_CONCURRENCY_RETRIES:
                last_error = exc
                time.sleep(0.01 * (attempt + 1))
                continue
            if _is_concurrency_error(exc):
                raise
            _logger.warning('Error validating API key', exc_info=True)
            return None, None, (401, 'Authentication error.')
    raise last_error


def authenticate_from_headers(headers, client_ip=None, model_name=None, method_name=None,
                              consume_limit=True):
    """Parse Bearer + database headers.

    Returns (db, uid, key_id, None) on success or (None, None, None, error_tuple).
    ``error_tuple`` is (http_code, exc_name, message).
    """
    raw_key = _extract_bearer_token(headers)
    if not raw_key:
        return None, None, None, (
            401, 'odoo.exceptions.AccessDenied',
            'Missing or malformed Authorization header. Expected: Authorization: Bearer <api_key>',
        )

    requested_db = (
        headers.get('X-Odoo-Database')
        or headers.get('x-odoo-database')
        or ''
    )
    try:
        db = resolve_database(requested_db)
    except JsonRpc2Error as exc:
        return None, None, None, (exc.http_code, exc.exc_name, exc.message)

    uid, key_id, auth_error = authenticate_api_key(
        db, raw_key, client_ip=client_ip, consume_limit=consume_limit,
    )
    if auth_error:
        http_code, msg = auth_error
        if http_code == 403:
            exc_type = 'odoo.exceptions.AccessError'
        elif http_code == 429:
            exc_type = 'odoo.exceptions.RateLimitError'
        else:
            exc_type = 'odoo.exceptions.AccessDenied'
        return None, None, None, (http_code, exc_type, msg)

    if model_name or method_name:
        try:
            registry = odoo.registry(db)
            with registry.cursor() as cr:
                env = api.Environment(cr, uid, {})
                key_rec = env['jsonrpc2.api.key'].sudo().browse(key_id) if key_id else None
                if key_rec is not None and not key_rec.exists():
                    key_rec = None
                if model_name:
                    assert_model_method_allowed(
                        env, model_name, method_name, key_rec=key_rec,
                    )
        except JsonRpc2Error as exc:
            return None, None, None, (exc.http_code, exc.exc_name, exc.message)

    return db, uid, key_id, None


def _normalize_ids(ids):
    if ids is None:
        return []
    if not isinstance(ids, list) or any(not isinstance(item, int) or isinstance(item, bool) for item in ids):
        raise JsonRpc2Error(422, 'builtins.ValueError', 'ids must be a list of integers.')
    return ids


def _call_rest_method(records, method_name, public_method, kwargs):
    if method_name == 'create':
        vals_list = kwargs.get('vals_list')
        extra = {key: value for key, value in kwargs.items() if key != 'vals_list'}
        if extra:
            raise JsonRpc2Error(
                422, 'builtins.TypeError',
                'create only accepts vals_list and context.',
            )
        if not isinstance(vals_list, list) or any(not isinstance(vals, dict) for vals in vals_list):
            raise JsonRpc2Error(
                422, 'builtins.ValueError',
                'create requires vals_list as a list of objects.',
            )
        return records.create(vals_list)

    target = inspect.unwrap(public_method)
    try:
        signature = inspect.signature(target)
        signature.bind(records, **kwargs)
    except TypeError as exc:
        raise JsonRpc2Error(422, 'builtins.TypeError', str(exc))
    try:
        return getattr(records, method_name)(**kwargs)
    except TypeError as exc:
        raise JsonRpc2Error(422, 'builtins.TypeError', str(exc))


def execute_orm(db, uid, model_name, method_name, params, client_ip, debug, api_key_id=None):
    """Execute a JSON/2 REST call as ``uid`` and return ``(result, exc_info)``."""
    t0 = time.time()
    try:
        ensure_database_allowed(db)
        if not isinstance(params, dict):
            raise JsonRpc2Error(400, 'builtins.ValueError', 'Request body must be a JSON object.')

        ids = _normalize_ids(params.get('ids', []))
        context = sanitize_context(params.get('context') or {})
        kwargs = {
            key: value for key, value in params.items()
            if key not in ('ids', 'context')
        }

        registry = odoo.registry(db)
        with registry.cursor() as cr:
            env = api.Environment(cr, uid, context)
            key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else None
            if key_rec is not None and not key_rec.exists():
                key_rec = None
            public_method = assert_model_method_allowed(
                env, model_name, method_name, key_rec=key_rec,
            )
            if _is_api_model_method(public_method) and ids:
                raise JsonRpc2Error(
                    422, 'builtins.ValueError',
                    'ids cannot be used with model method "%s".' % method_name,
                )
            records = env[model_name].with_context(context).browse(ids)
            result = _call_rest_method(records, method_name, public_method, kwargs)
            if isinstance(result, odoo_models.BaseModel):
                result = result.ids

        elapsed = (time.time() - t0) * 1000
        _log_call(
            db, uid, 'api_key', None, 'call', model_name, method_name,
            'success', None, elapsed, client_ip, api_key_id=api_key_id,
        )
        return result, None

    except JsonRpc2Error as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(
            db, uid, 'api_key', None, 'call', model_name, method_name,
            'error', exc.message, elapsed, client_ip, api_key_id=api_key_id,
        )
        return None, (
            exc.http_code, exc.exc_name, exc.message, exc.arguments,
            traceback.format_exc() if debug else None,
        )

    except AccessError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(
            db, uid, 'api_key', None, 'call', model_name, method_name,
            'error', str(exc), elapsed, client_ip, api_key_id=api_key_id,
        )
        return None, (403, 'odoo.exceptions.AccessError',
                      str(exc), list(exc.args),
                      traceback.format_exc() if debug else None)

    except (ValidationError, UserError) as exc:
        elapsed = (time.time() - t0) * 1000
        name = 'odoo.exceptions.ValidationError' if isinstance(exc, ValidationError) else 'odoo.exceptions.UserError'
        _log_call(
            db, uid, 'api_key', None, 'call', model_name, method_name,
            'error', str(exc), elapsed, client_ip, api_key_id=api_key_id,
        )
        return None, (422, name, str(exc), list(exc.args),
                      traceback.format_exc() if debug else None)

    except MissingError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(
            db, uid, 'api_key', None, 'call', model_name, method_name,
            'error', str(exc), elapsed, client_ip, api_key_id=api_key_id,
        )
        return None, (404, 'odoo.exceptions.MissingError',
                      str(exc), list(exc.args),
                      traceback.format_exc() if debug else None)

    except Exception as exc:
        elapsed = (time.time() - t0) * 1000
        _logger.exception('JSON/2 internal error – %s.%s', model_name, method_name)
        _log_call(
            db, uid, 'api_key', None, 'call', model_name, method_name,
            'error', str(exc), elapsed, client_ip, api_key_id=api_key_id,
        )
        return None, (500, type(exc).__module__ + '.' + type(exc).__qualname__,
                      'Internal server error.',
                      [str(exc)] if debug else [],
                      traceback.format_exc() if debug else None)


class _AuthError(Exception):
    def __init__(self, message, code=AUTH_ERROR):
        super().__init__(message)
        self.code = code


def _authenticate_password(db, login, password):
    """Authenticate with login/password using the 16.0 signature. Returns uid or False."""
    try:
        uid = odoo.registry(db)['res.users'].authenticate(
            db, login, password, {'interactive': False},
        )
    except AccessDenied:
        uid = False
    return uid


def _resolve_legacy_auth(params, client_ip=None):
    """Resolve JSON-RPC credentials from params."""
    requested_db = params.get('db')
    try:
        db = resolve_database(requested_db)
        ensure_database_allowed(db)
    except JsonRpc2Error as exc:
        raise _AuthError(exc.message)

    model_name = params.get('model')
    method_name = params.get('method')

    raw_key = params.get('api_key')
    if raw_key:
        uid, key_id, auth_error = authenticate_api_key(
            db, raw_key, client_ip=client_ip, consume_limit=True,
        )
        if auth_error:
            http_code, msg = auth_error
            code = RATE_LIMIT_ERROR if http_code == 429 else (
                ODOO_ACCESS_ERROR if http_code == 403 else AUTH_ERROR
            )
            raise _AuthError(msg, code=code)
        return db, uid, 'api_key', key_id

    registry = odoo.registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        password_enabled = _config_is_true(env, 'jsonrpc2.allow_password_auth')

    if not password_enabled:
        raise _AuthError('Provide "api_key" in params. Password authentication is disabled.')

    login = params.get('login')
    password = params.get('password')
    if not login or not password:
        raise _AuthError('Provide "login"+"password" or "api_key" in params.')
    uid = _authenticate_password(db, login, password)
    if not uid:
        raise _AuthError('Invalid login or password.')
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        user = _load_active_user(env, uid)
        if not user:
            raise _AuthError(_GENERIC_INACTIVE_ERROR)
    return db, uid, 'password', None


def dispatch(payload, client_ip=None, debug=False):
    """Dispatch a JSON-RPC 2.0 envelope."""
    request_id = payload.get('id')
    params = payload.get('params') or {}
    method = payload.get('method')
    t0 = time.time()

    try:
        db, uid, auth_method, api_key_id = _resolve_legacy_auth(params, client_ip=client_ip)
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
                'Unknown RPC method "%s". Supported: "call", "authenticate".' % method,
                request_id=request_id)

    except JsonRpc2Error as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', exc.message, elapsed, client_ip,
                  api_key_id=api_key_id)
        code = ODOO_ACCESS_ERROR if exc.http_code == 403 else (
            ODOO_MISSING_ERROR if exc.http_code == 404 else INVALID_PARAMS
        )
        return build_error_response(code, exc.message, request_id=request_id)

    except AccessError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip,
                  api_key_id=api_key_id)
        return build_error_response(
            ODOO_ACCESS_ERROR, str(exc),
            data={'type': 'access_error', 'exception_type': 'odoo.exceptions.AccessError'},
            request_id=request_id)

    except ValidationError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip,
                  api_key_id=api_key_id)
        return build_error_response(
            ODOO_VALIDATION_ERROR, str(exc),
            data={'type': 'validation_error'},
            request_id=request_id)

    except MissingError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip,
                  api_key_id=api_key_id)
        return build_error_response(
            ODOO_MISSING_ERROR, str(exc),
            data={'type': 'missing_error'},
            request_id=request_id)

    except UserError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip,
                  api_key_id=api_key_id)
        return build_error_response(
            ODOO_USER_ERROR, str(exc),
            data={'type': 'user_error'},
            request_id=request_id)

    except Exception as exc:
        elapsed = (time.time() - t0) * 1000
        _logger.exception('JSON-RPC 2.0 internal error')
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip,
                  api_key_id=api_key_id)
        error_data = {'type': 'internal_error'}
        if debug:
            error_data['traceback'] = traceback.format_exc()
        return build_error_response(
            INTERNAL_ERROR, 'Internal server error.',
            data=error_data, request_id=request_id)

    elapsed = (time.time() - t0) * 1000
    _log_call(db, uid, auth_method, request_id, method, model_name,
              model_method, 'success', None, elapsed, client_ip,
              api_key_id=api_key_id)
    return build_success_response(result, request_id)


def _serialize_rpc_result(result, method_name, call_args):
    if not isinstance(result, odoo_models.BaseModel):
        return result
    if method_name == 'create':
        first = call_args[0] if call_args else None
        if isinstance(first, dict):
            return result.id
        return result.ids
    return result.ids


def _handle_call(db, uid, params, api_key_id=None):
    """Execute the ORM method described by JSON-RPC params."""
    model_name = params.get('model')
    model_method = params.get('method')

    if not model_name:
        raise UserError('Missing "model" in params.')
    if not model_method:
        raise UserError('Missing "method" in params.')

    args = list(params.get('args') or [])
    kwargs = dict(params.get('kwargs') or {})
    extra_context = params.get('context') or {}
    kw_context = kwargs.pop('context', None)
    context = sanitize_context(kw_context or extra_context)

    ensure_database_allowed(db)
    registry = odoo.registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, uid, context)
        key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else None
        if key_rec is not None and not key_rec.exists():
            key_rec = None
        public_method = assert_model_method_allowed(
            env, model_name, model_method, key_rec=key_rec,
        )
        model = env[model_name].with_context(context)
        bound_method = getattr(model, model_method)

        if _is_api_model_method(public_method):
            call_args = args
            records = model
        else:
            if not args or not isinstance(args[0], list) or any(
                not isinstance(item, int) or isinstance(item, bool) for item in args[0]
            ):
                raise UserError('Record methods require args[0] to be a list of ids.')
            records = model.browse(args[0])
            call_args = args[1:]
            bound_method = getattr(records, model_method)

        try:
            result = bound_method(*call_args, **kwargs)
        except TypeError as exc:
            raise UserError(str(exc)) from exc

        return _serialize_rpc_result(result, model_method, call_args)


def _log_call(db, uid, auth_method, request_id, rpc_method,
              model_name, model_method, state, error_message,
              duration_ms, client_ip, api_key_id=None):
    """Write a Python log line and persist an audit row."""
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
    """Return field metadata for ``model_name`` after auth and allowlist checks."""
    ensure_database_allowed(db)
    registry = odoo.registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, uid, {})
        key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else None
        if key_rec is not None and not key_rec.exists():
            key_rec = None
        assert_model_method_allowed(
            env, model_name, 'fields_get', key_rec=key_rec, require_read=True,
        )

        model = env[model_name]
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
                'description': 'Create records from vals_list.',
                'example_payload': {
                    'vals_list': [{
                        fname: 'Sample %s' % prop['string']
                        for fname, prop in list(properties.items())[:3]
                        if not prop['readonly'] and prop['odoo_type'] in ('char', 'text')
                    }],
                    'context': {},
                },
            },
            'write': {
                'description': 'Update records identified by ids.',
                'example_payload': {
                    'ids': [1],
                    'vals': {
                        fname: 'Updated value'
                        for fname, prop in list(properties.items())[:1]
                        if not prop['readonly'] and prop['odoo_type'] in ('char', 'text')
                    },
                    'context': {},
                },
            },
            'unlink': {
                'description': 'Delete records by id list.',
                'example_payload': {
                    'ids': [1],
                    'context': {},
                },
            },
            'fields_get': {
                'description': 'Inspect raw field definitions and metadata.',
                'example_payload': {'context': {}},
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
    """List registry models the uid can read, skipping transient and technical models."""
    ensure_database_allowed(db)
    registry = odoo.registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, uid, {})
        key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else None
        if key_rec is not None and not key_rec.exists():
            key_rec = None
        allowed_technical = set()
        if key_rec and key_rec.allowed_model_ids:
            allowed_technical = {model.model for model in key_rec.allowed_model_ids}

        models_list = []
        for model_name in sorted(env.registry):
            model_cls = env.registry[model_name]
            if getattr(model_cls, '_transient', False):
                continue
            if is_technical_model(model_name) and model_name not in allowed_technical:
                continue
            if key_rec is not None and not key_rec.check_model_allowed(model_name):
                continue
            try:
                model = env[model_name]
            except KeyError:
                continue
            if not model.check_access_rights('read', raise_exception=False):
                continue
            models_list.append({
                'model': model_name,
                'name': model._description or model_name,
            })
        return models_list
