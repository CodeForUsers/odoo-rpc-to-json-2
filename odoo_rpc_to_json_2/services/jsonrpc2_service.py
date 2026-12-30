# -*- coding: utf-8 -*-
"""Service layer for JSON/2 REST and JSON-RPC 2.0."""

from collections.abc import Mapping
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
from odoo.http import db_list, request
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

MAX_JSONRPC_BATCH = 50

_PUBLIC_ORM_METHODS = frozenset({
    'read', 'search', 'search_read', 'search_count',
    'create', 'write', 'unlink',
    'name_get', 'name_search', 'fields_get',
    'default_get', 'onchange', 'read_group',
    'copy', 'action_archive', 'action_unarchive',
    'exists', 'export_data',
})

_TECHNICAL_PREFIXES = ('ir.', 'jsonrpc2.', 'bus.', 'base.')
_TECHNICAL_MODELS = frozenset({
    'res.users.apikeys',
    'res.users.apikeys.description',
    'res.users.identitycheck',
    'res.users.log',
    'res.users.deletion',
    'res.groups',
})

_FORBIDDEN_CONTEXT_KEYS = frozenset({'su', 'uid'})


def build_success_response(result, request_id):
    return {'jsonrpc': '2.0', 'result': result, 'id': request_id}


def build_error_response(code, message, data=None, request_id=None):
    error = {'code': code, 'message': message}
    if data is not None:
        error['data'] = data
    return {'jsonrpc': '2.0', 'error': error, 'id': request_id}


def validate_request(payload):
    """Validate the minimal JSON-RPC 2.0 envelope.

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
    try:
        if request:
            return request
    except RuntimeError:
        return None
    return None


def get_filtered_databases():
    """Return databases allowed by dbfilter. Never uses list_dbs(force=True)."""
    http_req = _http_request()
    host = None
    if http_req is not None:
        host = http_req.httprequest.environ.get('HTTP_HOST')
    try:
        return list(db_list(force=False, host=host) or [])
    except AccessDenied:
        return []
    except Exception:
        _logger.debug('Could not list filtered databases', exc_info=True)
        return []


def _request_db():
    http_req = _http_request()
    if http_req is None:
        return None
    return getattr(http_req, 'db', None) or None


def _list_db_enabled():
    return bool(config.get('list_db'))


def resolve_database(requested_db=None):
    """Resolve the target database without enumerating hidden names.

    Returns (db_name, None) or (None, (http_code, exc_name, message)).
    """
    requested_db = (requested_db or '').strip() or None
    filtered = get_filtered_databases()
    current_db = _request_db()

    if current_db and current_db not in filtered:
        # Monodb / request already bound: treat the current db as allowed
        # only when it is the request database.
        filtered = list(filtered) + [current_db]

    if requested_db:
        if requested_db in filtered:
            return requested_db, None
        # TransactionCase has no bound HTTP request; accept an explicit db
        # only when filtered listing is unavailable and the registry is loadable.
        if _http_request() is None and not filtered:
            try:
                odoo.registry(requested_db)
                return requested_db, None
            except Exception:
                pass
        message = 'Unknown or unauthorized database.'
        return None, (400, 'builtins.ValueError', message)

    if current_db:
        return current_db, None

    if len(filtered) == 1:
        return filtered[0], None

    if not _list_db_enabled():
        return None, (
            400, 'builtins.ValueError',
            'Missing database. Provide X-Odoo-Database or params.db.',
        )
    return None, (
        400, 'builtins.ValueError',
        'Missing database. Provide X-Odoo-Database when multiple databases are available.',
    )


def ensure_database_allowed(db_name):
    """Reject registry access for databases outside the filtered list."""
    if not db_name:
        return False
    filtered = get_filtered_databases()
    current_db = _request_db()
    if current_db and db_name == current_db:
        return True
    if db_name in filtered:
        return True
    if _http_request() is None and not filtered:
        try:
            odoo.registry(db_name)
            return True
        except Exception:
            return False
    return False


def open_registry(db_name):
    if not ensure_database_allowed(db_name):
        raise AccessDenied('Unknown or unauthorized database.')
    return odoo.registry(db_name)


def sanitize_context(context):
    """Drop context keys that would switch user or enable superuser mode."""
    if not context:
        return {}
    if not isinstance(context, Mapping):
        return {}
    return {
        key: value
        for key, value in context.items()
        if key not in _FORBIDDEN_CONTEXT_KEYS
    }


def is_technical_model(model_name):
    if not model_name:
        return False
    if model_name in _TECHNICAL_MODELS:
        return True
    return model_name.startswith(_TECHNICAL_PREFIXES)


def check_model_access_policy(model_name, key_rec=None):
    """Apply technical-model policy and optional key model restrictions."""
    if not model_name:
        return False, 'Missing model name.'
    if key_rec is not None and not key_rec.check_model_allowed(model_name):
        return False, 'Access to this model is not permitted for this API key.'
    if is_technical_model(model_name):
        if key_rec is None or not key_rec.allowed_model_ids:
            return False, 'Access to this model is not permitted.'
        if not key_rec.check_model_allowed(model_name):
            return False, 'Access to this model is not permitted for this API key.'
    return True, None


def check_method_access_policy(method_name, key_rec=None):
    if not method_name:
        return False, 'Missing method name.'
    if method_name not in _PUBLIC_ORM_METHODS:
        return False, 'Calling this method is not permitted.'
    if key_rec is not None and not key_rec.check_method_allowed(method_name):
        return False, 'Calling this method is not permitted for this API key.'
    return True, None


def _is_api_model_method(method):
    api_kind = getattr(method, '_api', None)
    if api_kind in ('model', 'model_create'):
        return True
    return bool(getattr(method, '_api_model', False))


def _user_is_active(env, uid):
    user = env['res.users'].with_context(active_test=False).browse(uid)
    return bool(user.exists() and user.active)


def _load_key_record(env, raw_key):
    key_hash = hashlib.sha256(raw_key.encode('utf-8')).hexdigest()
    key_rec = env['jsonrpc2.api.key'].sudo().search([
        ('key_hash', '=', key_hash),
        ('active', '=', True),
    ], limit=1)
    if not key_rec:
        return env['jsonrpc2.api.key']
    if not hmac.compare_digest(key_rec.key_hash or '', key_hash):
        return env['jsonrpc2.api.key']
    return key_rec


def _authenticate_native_apikey(env, raw_key):
    """Try Odoo native res.users.apikeys when the model exists."""
    if 'res.users.apikeys' not in env:
        return False
    api_keys = env['res.users.apikeys'].sudo()
    checker = getattr(api_keys, '_check_credentials', None)
    if not callable(checker):
        return False
    try:
        uid = checker(scope='rpc', key=raw_key)
    except TypeError:
        try:
            uid = checker(scope='rpc', key=raw_key, user_id=None)
        except (TypeError, AccessDenied):
            return False
    except AccessDenied:
        return False
    return uid or False


def _validate_module_key(key_rec, client_ip, model_name, method_name, apply_rate_limit):
    if key_rec.expires_at and key_rec.expires_at < odoo_fields.Datetime.now():
        return None, (401, 'Invalid or expired API key.')

    if key_rec.allowed_ips:
        if not key_rec.check_ip_allowed(client_ip):
            _logger.warning("API key '%s' rejected for unauthorized IP", key_rec.name)
            return None, (403, 'IP address is not authorized for this API key.')

    if model_name:
        ok, msg = check_model_access_policy(model_name, key_rec)
        if not ok:
            return None, (403, msg)
    if method_name:
        ok, msg = check_method_access_policy(method_name, key_rec)
        if not ok:
            return None, (403, msg)

    if apply_rate_limit:
        rate_ok, rate_msg = key_rec.consume_rate_limit()
        if not rate_ok:
            return None, (429, rate_msg)

    uid = key_rec.user_id.id
    if not _user_is_active(key_rec.env, uid):
        return None, (401, 'Invalid or expired API key.')

    key_rec.touch_last_used()
    return uid, None


def authenticate_api_key(db, raw_key, client_ip=None, model_name=None,
                         method_name=None, apply_rate_limit=True):
    """Validate a Bearer / params API key.

    Returns (uid, api_key_id or None, None) or (None, None, (http_status, message)).
    """
    if not raw_key:
        return None, None, (401, 'Invalid or expired API key.')
    if not ensure_database_allowed(db):
        return None, None, (401, 'Invalid or expired API key.')

    last_error = None
    for attempt in range(_AUTH_CONCURRENCY_RETRIES):
        try:
            registry = open_registry(db)
            with registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                key_rec = _load_key_record(env, raw_key)
                if key_rec:
                    uid, auth_error = _validate_module_key(
                        key_rec, client_ip, model_name, method_name, apply_rate_limit)
                    if auth_error:
                        return None, None, auth_error
                    return uid, key_rec.id, None

                native_uid = _authenticate_native_apikey(env, raw_key)
                if not native_uid:
                    return None, None, (401, 'Invalid or expired API key.')
                if not _user_is_active(env, native_uid):
                    return None, None, (401, 'Invalid or expired API key.')
                if model_name:
                    ok, msg = check_model_access_policy(model_name, None)
                    if not ok:
                        return None, None, (403, msg)
                if method_name:
                    ok, msg = check_method_access_policy(method_name, None)
                    if not ok:
                        return None, None, (403, msg)
                return native_uid, None, None
        except AccessDenied:
            return None, None, (401, 'Authentication error.')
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


def authenticate_from_headers(headers, client_ip=None, model_name=None,
                              method_name=None, apply_rate_limit=True):
    """Parse Bearer token and resolve the database from filtered names.

    Returns (db, uid, api_key_id, None) or (None, None, None, (http_code, exc_name, message)).
    """
    auth_header = headers.get('Authorization') or headers.get('authorization', '')
    raw_key = None
    if auth_header:
        parts = auth_header.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == 'bearer':
            raw_key = parts[1].strip()

    if not raw_key:
        return None, None, None, (
            401, 'odoo.exceptions.AccessDenied',
            'Missing or malformed Authorization header. Expected: Authorization: Bearer <api_key>'
        )

    requested_db = (
        headers.get('X-Odoo-Database')
        or headers.get('x-odoo-database')
        or ''
    ).strip() or None
    db, db_error = resolve_database(requested_db)
    if db_error:
        return None, None, None, db_error

    uid, api_key_id, auth_error = authenticate_api_key(
        db, raw_key, client_ip=client_ip, model_name=model_name,
        method_name=method_name, apply_rate_limit=apply_rate_limit,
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

    return db, uid, api_key_id, None


def _rest_error_tuple(http_code, exc_name, message, arguments=None, debug_tb=None):
    return (http_code, exc_name, message, arguments or [message], debug_tb)


def _resolve_public_method(model, method_name):
    try:
        return get_public_method(model, method_name), None
    except AccessError as exc:
        return None, _rest_error_tuple(
            403, 'odoo.exceptions.AccessError', str(exc), list(exc.args))
    except AttributeError as exc:
        return None, _rest_error_tuple(
            404, 'builtins.ValueError', str(exc), list(exc.args) or [str(exc)])


def _parse_json2_body(params):
    if not isinstance(params, dict):
        return None, None, None, _rest_error_tuple(
            400, 'builtins.ValueError', 'Request body must be a JSON object.', [])
    body = dict(params)
    ids = body.pop('ids', [])
    context = body.pop('context', {})
    if ids is None:
        ids = []
    if context is None:
        context = {}
    if not isinstance(ids, list) or any(not isinstance(item, int) for item in ids):
        return None, None, None, _rest_error_tuple(
            422, 'werkzeug.exceptions.UnprocessableEntity',
            'ids must be a list of integers.', [])
    if not isinstance(context, Mapping):
        return None, None, None, _rest_error_tuple(
            422, 'werkzeug.exceptions.UnprocessableEntity',
            'context must be a JSON object.', [])
    return ids, dict(context), body, None


def _call_json2_method(records, method_name, func, kwargs):
    if method_name == 'create':
        vals_list = kwargs.get('vals_list')
        extra = {key: value for key, value in kwargs.items() if key != 'vals_list'}
        if extra:
            return None, _rest_error_tuple(
                422, 'werkzeug.exceptions.UnprocessableEntity',
                'create only accepts vals_list and optional ids/context.', [])
        if not isinstance(vals_list, list) or any(
                not isinstance(vals, dict) for vals in vals_list):
            return None, _rest_error_tuple(
                422, 'werkzeug.exceptions.UnprocessableEntity',
                'create requires vals_list as a list of objects.', [])
        try:
            return records.create(vals_list), None
        except TypeError as exc:
            return None, _rest_error_tuple(
                422, 'werkzeug.exceptions.UnprocessableEntity',
                str(exc), [str(exc)])

    unbound = inspect.unwrap(func)
    try:
        signature = inspect.signature(unbound)
        signature.bind(records, **kwargs)
    except TypeError as exc:
        return None, _rest_error_tuple(
            422, 'werkzeug.exceptions.UnprocessableEntity',
            str(exc), [str(exc)])
    except (ValueError, AttributeError):
        pass

    try:
        return func(records, **kwargs), None
    except TypeError as exc:
        return None, _rest_error_tuple(
            422, 'werkzeug.exceptions.UnprocessableEntity',
            str(exc), [str(exc)])


def execute_orm(db, uid, model_name, method_name, params, client_ip, debug,
                api_key_id=None):
    """Execute a JSON/2 REST call as uid and return (result, exc_info)."""
    t0 = time.time()
    ids, context, kwargs, parse_error = _parse_json2_body(params)
    if parse_error:
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'error', parse_error[2], 0, client_ip, api_key_id)
        return None, parse_error

    if not ensure_database_allowed(db):
        exc_info = _rest_error_tuple(
            401, 'odoo.exceptions.AccessDenied', 'Invalid or expired API key.')
        return None, exc_info

    try:
        registry = open_registry(db)
        with registry.cursor() as cr:
            env = api.Environment(cr, uid, sanitize_context(context))
            if model_name not in env:
                exc_info = _rest_error_tuple(
                    404, 'builtins.ValueError',
                    'the model %r does not exist' % model_name)
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', exc_info[2], elapsed, client_ip, api_key_id)
                return None, exc_info

            key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else None
            if key_rec is not None and not key_rec.exists():
                key_rec = None
            ok, msg = check_model_access_policy(model_name, key_rec)
            if not ok:
                exc_info = _rest_error_tuple(403, 'odoo.exceptions.AccessError', msg)
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', msg, elapsed, client_ip, api_key_id)
                return None, exc_info
            ok, msg = check_method_access_policy(method_name, key_rec)
            if not ok:
                exc_info = _rest_error_tuple(403, 'odoo.exceptions.AccessError', msg)
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', msg, elapsed, client_ip, api_key_id)
                return None, exc_info

            model = env[model_name].with_context(sanitize_context(context))
            func, method_error = _resolve_public_method(model, method_name)
            if method_error:
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', method_error[2], elapsed, client_ip, api_key_id)
                return None, method_error

            if _is_api_model_method(func) and ids:
                exc_info = _rest_error_tuple(
                    422, 'werkzeug.exceptions.UnprocessableEntity',
                    'cannot call %s.%s with ids' % (model_name, method_name))
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', exc_info[2], elapsed, client_ip, api_key_id)
                return None, exc_info

            records = model.browse(ids)
            result, call_error = _call_json2_method(records, method_name, func, kwargs)
            if call_error:
                elapsed = (time.time() - t0) * 1000
                _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                          'error', call_error[2], elapsed, client_ip, api_key_id)
                return None, call_error

            if isinstance(result, odoo_models.BaseModel):
                result = result.ids

        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'success', None, elapsed, client_ip, api_key_id)
        return result, None

    except AccessError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'error', str(exc), elapsed, client_ip, api_key_id)
        return None, (403, 'odoo.exceptions.AccessError',
                      str(exc), list(exc.args),
                      traceback.format_exc() if debug else None)

    except ValidationError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'error', str(exc), elapsed, client_ip, api_key_id)
        return None, (422, 'odoo.exceptions.ValidationError',
                      str(exc), list(exc.args),
                      traceback.format_exc() if debug else None)

    except MissingError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'error', str(exc), elapsed, client_ip, api_key_id)
        return None, (404, 'odoo.exceptions.MissingError',
                      str(exc), list(exc.args),
                      traceback.format_exc() if debug else None)

    except UserError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'error', str(exc), elapsed, client_ip, api_key_id)
        return None, (422, 'odoo.exceptions.UserError',
                      str(exc), list(exc.args),
                      traceback.format_exc() if debug else None)

    except Exception as exc:
        elapsed = (time.time() - t0) * 1000
        _logger.exception('JSON/2 internal error – %s.%s', model_name, method_name)
        _log_call(db, uid, 'api_key', None, 'call', model_name, method_name,
                  'error', str(exc), elapsed, client_ip, api_key_id)
        return None, (500, type(exc).__module__ + '.' + type(exc).__qualname__,
                      'Internal server error.',
                      [str(exc)] if debug else [],
                      traceback.format_exc() if debug else None)


class _AuthError(Exception):
    def __init__(self, message, code=AUTH_ERROR):
        super().__init__(message)
        self.code = code


def password_auth_enabled(db):
    if not ensure_database_allowed(db):
        return False
    try:
        registry = open_registry(db)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            value = env['ir.config_parameter'].sudo().get_param(
                'jsonrpc2.allow_password_auth', 'False')
            return str(value).strip().lower() in ('1', 'true', 'yes')
    except Exception:
        _logger.warning('Could not read jsonrpc2.allow_password_auth', exc_info=True)
        return False


def _authenticate_password(db, login, password):
    """Authenticate with login/password using the Odoo 17 signature."""
    if not ensure_database_allowed(db):
        return False
    try:
        uid = odoo.registry(db)['res.users'].authenticate(
            db, login, password, {'interactive': False})
    except AccessDenied:
        uid = False
    if not uid:
        return False
    registry = open_registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        if not _user_is_active(env, uid):
            return False
    return uid


def _resolve_legacy_auth(params, client_ip=None):
    """Resolve credentials from JSON-RPC params."""
    requested_db = params.get('db')
    db, db_error = resolve_database(requested_db)
    if db_error:
        raise _AuthError(db_error[2])

    model_name = params.get('model')
    method_name = params.get('method')

    raw_key = params.get('api_key')
    if raw_key:
        uid, api_key_id, auth_error = authenticate_api_key(
            db, raw_key, client_ip=client_ip, model_name=model_name,
            method_name=method_name, apply_rate_limit=True,
        )
        if auth_error:
            http_code, msg = auth_error
            code = RATE_LIMIT_ERROR if http_code == 429 else (
                ODOO_ACCESS_ERROR if http_code == 403 else AUTH_ERROR
            )
            raise _AuthError(msg, code=code)
        return db, uid, 'api_key', api_key_id

    if not password_auth_enabled(db):
        raise _AuthError('Provide "api_key" in params. Password authentication is disabled.')

    login = params.get('login')
    password = params.get('password')
    if not login or not password:
        raise _AuthError('Provide "login"+"password" or "api_key" in params.')
    uid = _authenticate_password(db, login, password)
    if not uid:
        raise _AuthError('Invalid login or password.')
    if model_name:
        ok, msg = check_model_access_policy(model_name, None)
        if not ok:
            raise _AuthError(msg, code=ODOO_ACCESS_ERROR)
    if method_name:
        ok, msg = check_method_access_policy(method_name, None)
        if not ok:
            raise _AuthError(msg, code=ODOO_ACCESS_ERROR)
    return db, uid, 'password', None


def dispatch(payload, client_ip=None, debug=False):
    """Dispatch a JSON-RPC 2.0 envelope."""
    request_id = payload.get('id')
    params = payload.get('params') or {}
    method = payload.get('method')
    t0 = time.time()

    try:
        db, uid, auth_method, api_key_id = _resolve_legacy_auth(
            params, client_ip=client_ip)
    except _AuthError as exc:
        return build_error_response(exc.code, str(exc), request_id=request_id)

    model_name = params.get('model', '')
    model_method = params.get('method', '')

    try:
        if method == 'call':
            result = _handle_call(
                db, uid, params, debug=debug, api_key_id=api_key_id)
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
                  model_method, 'error', str(exc), elapsed, client_ip, api_key_id)
        return build_error_response(
            ODOO_ACCESS_ERROR, str(exc),
            data={'type': 'access_error', 'exception_type': 'odoo.exceptions.AccessError'},
            request_id=request_id)

    except ValidationError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip, api_key_id)
        return build_error_response(
            ODOO_VALIDATION_ERROR, str(exc),
            data={'type': 'validation_error'},
            request_id=request_id)

    except MissingError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip, api_key_id)
        return build_error_response(
            ODOO_MISSING_ERROR, str(exc),
            data={'type': 'missing_error'},
            request_id=request_id)

    except UserError as exc:
        elapsed = (time.time() - t0) * 1000
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', str(exc), elapsed, client_ip, api_key_id)
        return build_error_response(
            ODOO_USER_ERROR, str(exc),
            data={'type': 'user_error'},
            request_id=request_id)

    except Exception:
        elapsed = (time.time() - t0) * 1000
        _logger.exception('JSON-RPC 2.0 internal error')
        _log_call(db, uid, auth_method, request_id, method, model_name,
                  model_method, 'error', 'Internal server error.', elapsed,
                  client_ip, api_key_id)
        error_data = {'type': 'internal_error'}
        if debug:
            error_data['traceback'] = traceback.format_exc()
        return build_error_response(
            INTERNAL_ERROR, 'Internal server error.',
            data=error_data, request_id=request_id)

    elapsed = (time.time() - t0) * 1000
    _log_call(db, uid, auth_method, request_id, method, model_name,
              model_method, 'success', None, elapsed, client_ip, api_key_id)
    return build_success_response(result, request_id)


def _serialize_rpc_result(result, method_name, original_args):
    if not isinstance(result, odoo_models.BaseModel):
        return result
    if method_name == 'create':
        first = original_args[0] if original_args else None
        if isinstance(first, Mapping):
            return result.id
        return result.ids
    return result.ids


def _handle_call(db, uid, params, debug=False, api_key_id=None):
    """Execute the ORM method specified in JSON-RPC params."""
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
    merged_context = {}
    if isinstance(extra_context, Mapping):
        merged_context.update(extra_context)
    if isinstance(kw_context, Mapping):
        merged_context.update(kw_context)
    merged_context = sanitize_context(merged_context)

    if not ensure_database_allowed(db):
        raise AccessDenied('Unknown or unauthorized database.')

    registry = open_registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, uid, merged_context)

        if model_name not in env:
            raise UserError('Model "%s" not found.' % model_name)

        key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else None
        if key_rec is not None and not key_rec.exists():
            key_rec = None
        ok, msg = check_model_access_policy(model_name, key_rec)
        if not ok:
            raise AccessError(msg)
        ok, msg = check_method_access_policy(model_method, key_rec)
        if not ok:
            raise AccessError(msg)

        model = env[model_name].with_context(merged_context)
        func, method_error = _resolve_public_method(model, model_method)
        if method_error:
            if method_error[0] == 404:
                raise UserError(method_error[2])
            raise AccessError(method_error[2])

        original_args = list(args)
        if _is_api_model_method(func):
            result = func(model, *args, **kwargs)
        else:
            if not args or not isinstance(args[0], list) or any(
                    not isinstance(item, int) for item in args[0]):
                raise UserError('Record methods require a list of ids as the first argument.')
            records = model.browse(args[0])
            result = func(records, *args[1:], **kwargs)

        return _serialize_rpc_result(result, model_method, original_args)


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
    if not db or not ensure_database_allowed(db):
        return
    try:
        registry = open_registry(db)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            vals = {
                'database': db,
                'user_id': uid,
                'auth_method': auth_method,
                'jsonrpc_id': str(request_id) if request_id is not None else '',
                'rpc_method': rpc_method or '',
                'model_name': model_name or '',
                'model_method': model_method or '',
                'state': state,
                'error_message': error_message or '',
                'duration_ms': duration_ms,
                'client_ip': client_ip or '',
            }
            if api_key_id:
                vals['api_key_id'] = api_key_id
            env['jsonrpc2.api.log'].create(vals)
    except Exception:
        _logger.warning(
            'Failed to persist JSON-RPC 2.0 audit log', exc_info=True)


def get_model_schema(db, uid, model_name, api_key_id=None):
    """Build a JSON schema of model fields. Requires auth and model policy."""
    if not ensure_database_allowed(db):
        raise AccessDenied('Unknown or unauthorized database.')
    registry = open_registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, uid, {})
        if model_name not in env:
            raise UserError('Model "%s" not found.' % model_name)

        key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else None
        if key_rec is not None and not key_rec.exists():
            key_rec = None
        ok, msg = check_model_access_policy(model_name, key_rec)
        if not ok:
            raise AccessError(msg)

        model = env[model_name]
        if not model.check_access_rights('read', raise_exception=False):
            raise AccessError('You are not allowed to access this model.')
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
                        fname: 'Sample %s' % prop['string']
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
    """List registry models the uid can read, skipping transients and technical models."""
    if not ensure_database_allowed(db):
        raise AccessDenied('Unknown or unauthorized database.')
    registry = open_registry(db)
    with registry.cursor() as cr:
        env = api.Environment(cr, uid, {})
        key_rec = env['jsonrpc2.api.key'].sudo().browse(api_key_id) if api_key_id else None
        if key_rec is not None and not key_rec.exists():
            key_rec = None

        result = []
        for model_name in sorted(env.registry.models):
            model = env[model_name]
            if getattr(model, '_transient', False) or getattr(model, '_abstract', False):
                continue
            ok, _msg = check_model_access_policy(model_name, key_rec)
            if not ok:
                continue
            if not model.check_access_rights('read', raise_exception=False):
                continue
            result.append({
                'model': model_name,
                'name': model._description or model_name,
            })
        return result
