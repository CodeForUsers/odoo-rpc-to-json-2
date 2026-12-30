# -*- coding: utf-8 -*-

from datetime import timedelta
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class JsonRpc2ApiLog(models.Model):
    """Audit log for JSON/2 REST and JSON-RPC 2.0 calls.

    Records are created by the service layer and are read-only in the UI.
    A scheduled action purges old entries.
    """

    _name = 'jsonrpc2.api.log'
    _description = 'JSON-RPC 2.0 API Log'
    _order = 'create_date desc'
    _rec_name = 'summary'

    database = fields.Char(string='Database', readonly=True, index=True)
    user_id = fields.Many2one(
        'res.users',
        string='User',
        readonly=True,
        index=True,
    )
    api_key_id = fields.Many2one(
        'jsonrpc2.api.key',
        string='API Key',
        readonly=True,
        index=True,
        ondelete='set null',
    )
    auth_method = fields.Selection(
        [('password', 'Password'), ('api_key', 'API Key')],
        string='Auth Method',
        readonly=True,
        index=True,
    )

    jsonrpc_id = fields.Char(
        string='Request ID',
        readonly=True,
        help='The "id" field of the JSON-RPC 2.0 request.',
    )
    rpc_method = fields.Char(
        string='RPC Method',
        readonly=True,
        index=True,
        help='Main JSON-RPC method (e.g. "call").',
    )
    model_name = fields.Char(
        string='Model',
        readonly=True,
        index=True,
    )
    model_method = fields.Char(
        string='Model Method',
        readonly=True,
        index=True,
    )

    state = fields.Selection(
        [('success', 'Success'), ('error', 'Error')],
        string='Result',
        readonly=True,
        index=True,
    )
    error_message = fields.Text(string='Error Message', readonly=True)
    duration_ms = fields.Float(
        string='Duration (ms)',
        readonly=True,
        digits=(12, 2),
    )

    summary = fields.Char(
        string='Summary',
        compute='_compute_summary',
        store=True,
    )

    client_ip = fields.Char(string='Client IP', readonly=True, index=True)

    def _compute_summary(self):
        for rec in self:
            parts = [rec.rpc_method or '?']
            if rec.model_name:
                parts.append(rec.model_name)
            if rec.model_method:
                parts.append(rec.model_method)
            rec.summary = ' → '.join(parts)

    @api.model
    def _cron_cleanup_logs(self):
        """Purge log records older than the configured retention window.

        Configurable through system parameter jsonrpc2.log_retention_days (default: 30 days).
        """
        param_value = self.env['ir.config_parameter'].sudo().get_param(
            'jsonrpc2.log_retention_days', '30'
        )
        try:
            retention_days = int(param_value)
        except (ValueError, TypeError):
            retention_days = 30

        if retention_days <= 0:
            _logger.info('JSON-RPC log cleanup disabled (retention_days <= 0)')
            return

        cutoff_date = fields.Datetime.now() - timedelta(days=retention_days)
        domain = [('create_date', '<', cutoff_date)]
        old_logs = self.sudo().search(domain)
        count = len(old_logs)
        if count:
            _logger.info(
                'Purging %d API logs older than %d days (%s)',
                count, retention_days, cutoff_date,
            )
            old_logs.unlink()
