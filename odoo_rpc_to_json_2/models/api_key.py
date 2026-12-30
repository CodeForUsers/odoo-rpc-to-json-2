# -*- coding: utf-8 -*-
"""API keys for JSON/2 and JSON-RPC 2.0 authentication."""

from datetime import timedelta
import hashlib
import ipaddress
import logging
import secrets

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError

_logger = logging.getLogger(__name__)

LAST_USED_THROTTLE_SECONDS = 60


class JsonRpc2ApiKey(models.Model):
    _name = 'jsonrpc2.api.key'
    _description = 'JSON/2 API Key'
    _order = 'create_date desc'

    name = fields.Char(
        string='Description',
        required=True,
        help='Human-readable label (e.g., "ERP → WMS Integration").',
    )
    user_id = fields.Many2one(
        'res.users',
        string='User',
        required=True,
        ondelete='cascade',
        default=lambda self: self.env.user,
        help='Odoo user whose permissions are used for this key.',
    )
    key_hash = fields.Char(
        string='Key Hash (SHA-256)',
        readonly=True,
        copy=False,
        index=True,
        groups='base.group_system',
        help='SHA-256 hexadecimal hash. The raw key is only displayed when created.',
    )
    key_prefix = fields.Char(
        string='Key Prefix',
        readonly=True,
        copy=False,
        size=12,
        help='First 12 characters of the key for identification purposes.',
    )
    active = fields.Boolean(default=True)
    last_used = fields.Datetime(string='Last Used', readonly=True, copy=False)
    expires_at = fields.Datetime(
        string='Expires At',
        help='Leave empty for a key without expiration.',
    )

    allowed_model_ids = fields.Many2many(
        'ir.model',
        'jsonrpc2_api_key_model_rel',
        'key_id',
        'model_id',
        string='Allowed Models',
        help='If set, this key will only be permitted to access these specific models. '
             'Leave empty to allow all models accessible by the user.',
    )
    allowed_methods = fields.Char(
        string='Allowed Methods',
        help='Comma-separated list of allowed ORM methods (e.g. "search_read,read,create"). '
             'Leave empty for all public methods. This list can only restrict the global allowlist.',
    )
    allowed_ips = fields.Char(
        string='Allowed IPs / CIDR',
        help='Comma-separated list of allowed IP addresses or CIDR blocks '
             '(e.g., "192.168.1.50, 10.0.0.0/24"). Leave empty to allow any IP.',
    )
    rate_limit_requests = fields.Integer(
        string='Max Requests',
        default=0,
        help='Maximum requests allowed per interval. 0 means unlimited.',
    )
    rate_limit_interval = fields.Selection(
        [('minute', 'Per Minute'), ('hour', 'Per Hour'), ('day', 'Per Day')],
        string='Rate Limit Interval',
        default='minute',
        required=True,
    )
    rate_limit_count = fields.Integer(
        string='Rate Limit Counter',
        default=0,
        copy=False,
        readonly=True,
    )
    rate_limit_window_start = fields.Datetime(
        string='Rate Limit Window Start',
        copy=False,
        readonly=True,
    )

    @api.constrains('name')
    def _check_name_length(self):
        for api_key in self:
            if len((api_key.name or '').strip()) < 3:
                raise ValidationError(
                    _("The API key description must have at least 3 characters."))

    @api.constrains('allowed_ips')
    def _check_allowed_ips_format(self):
        for api_key in self:
            if not api_key.allowed_ips:
                continue
            for raw_entry in api_key.allowed_ips.split(','):
                entry = raw_entry.strip()
                if not entry:
                    continue
                try:
                    ipaddress.ip_network(entry, strict=False)
                except ValueError:
                    try:
                        ipaddress.ip_address(entry)
                    except ValueError as exc:
                        raise ValidationError(
                            _('Invalid IP or CIDR range in allowed IPs: "%s"') % entry
                        ) from exc

    def _is_jsonrpc2_manager(self):
        return self.env.su or self.env.user.has_group(
            'odoo_rpc_to_json_2.group_jsonrpc2_manager'
        )

    def _prepare_create_vals(self, vals):
        vals = dict(vals)
        if not self._is_jsonrpc2_manager():
            requested_user_id = vals.get('user_id') or self.env.user.id
            if requested_user_id != self.env.user.id:
                raise AccessError(
                    _("You can only generate API keys for your own user."))
            vals['user_id'] = self.env.user.id
        raw_key = 'jrpc2_' + secrets.token_urlsafe(48)
        vals['key_hash'] = hashlib.sha256(raw_key.encode('utf-8')).hexdigest()
        vals['key_prefix'] = raw_key[:12]
        return vals, raw_key

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        raw_keys = []
        for vals in vals_list:
            new_vals, raw_key = self._prepare_create_vals(vals)
            prepared.append(new_vals)
            raw_keys.append(raw_key)
        # sudo() so non-system users can persist the hashed secret
        records_sudo = super(JsonRpc2ApiKey, self.sudo()).create(prepared)
        records = records_sudo.with_env(self.env)
        if len(records) == 1:
            return records.with_context(raw_api_key=raw_keys[0])
        return records

    def write(self, vals):
        if 'user_id' in vals and not self._is_jsonrpc2_manager():
            new_user_id = vals['user_id']
            if any(api_key.user_id.id != new_user_id for api_key in self):
                raise AccessError(
                    _("Only JSON-RPC managers can change the user of an API key."))
        return super().write(vals)

    @api.model
    def generate_key(self, name, user_id=None, expires_at=None,
                     allowed_model_ids=None, allowed_methods=None,
                     allowed_ips=None, rate_limit_requests=0,
                     rate_limit_interval='minute'):
        """Create a new API key and return the raw key once."""
        if not self._is_jsonrpc2_manager():
            if user_id and user_id != self.env.user.id:
                raise AccessError(_("You can only generate API keys for your own user."))
            user_id = self.env.user.id
        vals = {
            'name': name,
            'rate_limit_requests': rate_limit_requests,
            'rate_limit_interval': rate_limit_interval,
        }
        if user_id:
            vals['user_id'] = user_id
        if expires_at:
            vals['expires_at'] = expires_at
        if allowed_model_ids:
            vals['allowed_model_ids'] = [(6, 0, allowed_model_ids)]
        if allowed_methods:
            vals['allowed_methods'] = allowed_methods
        if allowed_ips:
            vals['allowed_ips'] = allowed_ips

        record = self.create(vals)
        raw_key = record.env.context.get('raw_api_key', '')
        return {'id': record.id, 'key': raw_key}

    def check_ip_allowed(self, client_ip):
        """Return True if client_ip matches the allowlist.

        An empty allowlist allows any IP. When an allowlist is set, a missing
        or unparseable IP is denied.
        """
        self.ensure_one()
        if not self.allowed_ips:
            return True
        if not client_ip:
            return False
        try:
            ip_obj = ipaddress.ip_address(client_ip.strip())
        except ValueError:
            _logger.warning("Could not parse client IP")
            return False

        for raw_entry in self.allowed_ips.split(','):
            entry = raw_entry.strip()
            if not entry:
                continue
            try:
                network = ipaddress.ip_network(entry, strict=False)
                if ip_obj in network:
                    return True
            except ValueError:
                continue
        return False

    def check_model_allowed(self, model_name):
        """Return True if the key may access model_name.

        An empty allowed_model_ids list means all non-technical models the
        user can access. Technical models require an explicit listing.
        """
        self.ensure_one()
        if not self.allowed_model_ids:
            return True
        allowed_models = {model.model for model in self.allowed_model_ids}
        return model_name in allowed_models

    def check_method_allowed(self, method_name):
        """Return True if the key may call method_name.

        The key list can only restrict; it never expands the global allowlist.
        """
        self.ensure_one()
        if not self.allowed_methods:
            return True
        allowed = {m.strip() for m in self.allowed_methods.split(',') if m.strip()}
        return method_name in allowed

    def _rate_limit_delta(self):
        self.ensure_one()
        return {
            'minute': timedelta(minutes=1),
            'hour': timedelta(hours=1),
            'day': timedelta(days=1),
        }.get(self.rate_limit_interval, timedelta(minutes=1))

    def check_rate_limit(self):
        """Inspect the per-key counter without incrementing it."""
        self.ensure_one()
        if not self.rate_limit_requests or self.rate_limit_requests <= 0:
            return True, None

        now = fields.Datetime.now()
        window_start = self.rate_limit_window_start
        count = self.rate_limit_count or 0
        if not window_start or window_start < now - self._rate_limit_delta():
            count = 0
        if count >= self.rate_limit_requests:
            return False, _('Rate limit exceeded. Maximum %s requests allowed per %s.') % (
                self.rate_limit_requests, self.rate_limit_interval
            )
        return True, None

    def consume_rate_limit(self):
        """Increment the per-key counter and reject when the limit is exceeded."""
        self.ensure_one()
        if not self.rate_limit_requests or self.rate_limit_requests <= 0:
            return True, None

        self.env.cr.execute(
            'SELECT rate_limit_count, rate_limit_window_start '
            'FROM jsonrpc2_api_key WHERE id = %s FOR UPDATE',
            (self.id,),
        )
        row = self.env.cr.fetchone()
        count = (row[0] or 0) if row else 0
        window_start = row[1] if row else None
        now = fields.Datetime.now()
        if not window_start or window_start < now - self._rate_limit_delta():
            count = 0
            window_start = now
        if count >= self.rate_limit_requests:
            return False, _('Rate limit exceeded. Maximum %s requests allowed per %s.') % (
                self.rate_limit_requests, self.rate_limit_interval
            )
        self.env.cr.execute(
            'UPDATE jsonrpc2_api_key '
            'SET rate_limit_count = %s, rate_limit_window_start = %s '
            'WHERE id = %s',
            (count + 1, window_start, self.id),
        )
        self.invalidate_recordset(['rate_limit_count', 'rate_limit_window_start'])
        return True, None

    def touch_last_used(self):
        """Update last_used at most once per minute. Does not commit."""
        self.ensure_one()
        now = fields.Datetime.now()
        if self.last_used and (now - self.last_used) < timedelta(
                seconds=LAST_USED_THROTTLE_SECONDS):
            return
        self.sudo().write({'last_used': now})


class JsonRpc2ApiKeyWizard(models.TransientModel):
    _name = 'jsonrpc2.api.key.wizard'
    _description = 'Generate API Key Wizard'

    name = fields.Char(string='Description', required=True)
    user_id = fields.Many2one(
        'res.users',
        string='User',
        required=True,
        default=lambda self: self.env.user,
    )
    expires_at = fields.Datetime(
        string='Expires At',
        help='Leave empty so it never expires.',
    )
    allowed_model_ids = fields.Many2many(
        'ir.model',
        string='Allowed Models',
        help='Optional: Restrict key access only to selected models.',
    )
    allowed_methods = fields.Char(
        string='Allowed Methods',
        help='Optional: Comma-separated list (e.g. "search_read,read,create").',
    )
    allowed_ips = fields.Char(
        string='Allowed IPs',
        help='Optional: Comma-separated IPs or CIDR subnets.',
    )
    rate_limit_requests = fields.Integer(
        string='Max Requests (0 for unlimited)',
        default=0,
    )
    rate_limit_interval = fields.Selection(
        [('minute', 'Per Minute'), ('hour', 'Per Hour'), ('day', 'Per Day')],
        string='Interval',
        default='minute',
    )
    generated_key = fields.Char(
        string='Your API Key',
        readonly=True,
        copy=False,
    )

    def action_generate(self):
        self.ensure_one()
        is_manager = self.env.user.has_group(
            'odoo_rpc_to_json_2.group_jsonrpc2_manager')
        user_id = self.user_id.id if is_manager else self.env.user.id
        if not is_manager and self.user_id.id != self.env.user.id:
            raise AccessError(_("You can only generate API keys for your own user."))
        res = self.env['jsonrpc2.api.key'].generate_key(
            name=self.name,
            user_id=user_id,
            expires_at=self.expires_at,
            allowed_model_ids=self.allowed_model_ids.ids if self.allowed_model_ids else None,
            allowed_methods=self.allowed_methods,
            allowed_ips=self.allowed_ips,
            rate_limit_requests=self.rate_limit_requests,
            rate_limit_interval=self.rate_limit_interval,
        )
        self.generated_key = res['key']
        return {
            'type': 'ir.actions.act_window',
            'name': _('Save your API Key'),
            'res_model': 'jsonrpc2.api.key.wizard',
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }
