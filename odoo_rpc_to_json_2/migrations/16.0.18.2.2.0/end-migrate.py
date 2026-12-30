# -*- coding: utf-8 -*-
"""Assign the JSON/2 user group to existing internal users on upgrade."""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, installed_version):
    """Grant group_jsonrpc2_user to base.group_user members.

    Implied groups are not always rewritten onto users that already existed
    when the implication was introduced. Missing groups are ignored.
    """
    try:
        from odoo import SUPERUSER_ID, api
    except ImportError:
        _logger.info('JSON/2 upgrade: Odoo API unavailable, skip group assignment')
        return

    try:
        env = api.Environment(cr, SUPERUSER_ID, {})
        user_group = env.ref('base.group_user', raise_if_not_found=False)
        json_user_group = env.ref(
            'odoo_rpc_to_json_2.group_jsonrpc2_user',
            raise_if_not_found=False,
        )
        if not user_group or not json_user_group:
            _logger.info(
                'JSON/2 upgrade: skip group assignment because a required group is missing'
            )
            return

        users = env['res.users'].sudo().with_context(active_test=False).search([
            ('groups_id', 'in', [user_group.id]),
        ])
        to_add = users.filtered(lambda user: json_user_group.id not in user.groups_id.ids)
        if to_add:
            to_add.write({'groups_id': [(4, json_user_group.id)]})
    except Exception:
        _logger.warning(
            'JSON/2 upgrade: could not assign the JSON/2 user group',
            exc_info=True,
        )
