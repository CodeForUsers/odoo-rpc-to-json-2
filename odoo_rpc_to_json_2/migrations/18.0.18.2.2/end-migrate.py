# -*- coding: utf-8 -*-
"""Assign existing internal users to the JSON-RPC 2.0 User group."""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Give base.group_user members the JSON-RPC 2.0 User group.

    Group implication is enough for newly created users. Already-created users
    still need an explicit assignment after the module upgrade.
    """
    try:
        env = api.Environment(cr, SUPERUSER_ID, {})
        user_group = env.ref('base.group_user', raise_if_not_found=False)
        json_user_group = env.ref(
            'odoo_rpc_to_json_2.group_jsonrpc2_user',
            raise_if_not_found=False,
        )
        if not user_group or not json_user_group:
            _logger.info(
                'Skipping JSON-RPC 2.0 user group assignment: required groups are missing.'
            )
            return

        users = env['res.users'].with_context(active_test=False).search([
            ('groups_id', 'in', [user_group.id]),
        ])
        missing = users.filtered(lambda user: json_user_group not in user.groups_id)
        if missing:
            missing.write({'groups_id': [(4, json_user_group.id)]})
            _logger.info(
                'Assigned %s existing internal users to JSON-RPC 2.0 User.',
                len(missing),
            )
    except Exception:
        _logger.warning(
            'Could not assign JSON-RPC 2.0 user group during upgrade.',
            exc_info=True,
        )
