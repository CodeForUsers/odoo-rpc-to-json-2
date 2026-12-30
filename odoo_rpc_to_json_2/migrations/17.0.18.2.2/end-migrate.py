# -*- coding: utf-8 -*-
"""Assign JSON-RPC 2.0 User to existing internal users on upgrade."""

import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Grant group_jsonrpc2_user to base.group_user members if needed.

    Group implication is not always enough for users created before the
    upgrade. Missing groups are ignored so the script never fails the
    module update.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    json_user = env.ref(
        'odoo_rpc_to_json_2.group_jsonrpc2_user', raise_if_not_found=False)
    internal = env.ref('base.group_user', raise_if_not_found=False)
    if not json_user or not internal:
        _logger.info(
            'Skipping JSON-RPC user group assignment: required groups are missing.')
        return
    users = internal.users.filtered(lambda user: json_user not in user.groups_id)
    if users:
        users.write({'groups_id': [(4, json_user.id)]})
