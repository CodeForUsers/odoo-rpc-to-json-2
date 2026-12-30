# -*- coding: utf-8 -*-

import hashlib

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase


class TestJsonRpc2ApiKey(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.registry.enter_test_mode(cls.cr)
        cls.addClassCleanup(cls.registry.leave_test_mode)

    def setUp(self):
        super().setUp()
        self.ApiKey = self.env['jsonrpc2.api.key']
        group_user = self.env.ref('base.group_user')
        self.test_user = self.env['res.users'].create({
            'name': 'API Test User',
            'login': 'api_test_user@example.com',
            'email': 'api_test_user@example.com',
            'groups_id': [(6, 0, [group_user.id])],
        })
        self.other_user = self.env['res.users'].create({
            'name': 'API Other User',
            'login': 'api_other_user@example.com',
            'email': 'api_other_user@example.com',
            'groups_id': [(6, 0, [group_user.id])],
        })

    def test_01_create_api_key_hashes_token(self):
        res = self.ApiKey.generate_key(
            name='Test Integration Key',
            user_id=self.test_user.id,
        )
        self.assertTrue(res['key'].startswith('jrpc2_'))
        key_record = self.ApiKey.browse(res['id'])
        self.assertEqual(key_record.name, 'Test Integration Key')
        self.assertEqual(key_record.user_id, self.test_user)
        expected_hash = hashlib.sha256(res['key'].encode('utf-8')).hexdigest()
        self.assertEqual(key_record.sudo().key_hash, expected_hash)
        self.assertEqual(key_record.key_prefix, res['key'][:12])

    def test_02_name_validation(self):
        with self.assertRaises(ValidationError):
            self.ApiKey.create({
                'name': 'ab',
                'user_id': self.test_user.id,
            })

    def test_03_ip_whitelisting(self):
        key = self.ApiKey.create({
            'name': 'IP Restricted Key',
            'user_id': self.test_user.id,
            'allowed_ips': '192.168.1.50, 10.0.0.0/24',
        })
        self.assertTrue(key.check_ip_allowed('192.168.1.50'))
        self.assertTrue(key.check_ip_allowed('10.0.0.42'))
        self.assertFalse(key.check_ip_allowed('192.168.1.51'))
        self.assertFalse(key.check_ip_allowed('172.16.0.1'))
        self.assertFalse(key.check_ip_allowed(''))
        self.assertFalse(key.check_ip_allowed('not-an-ip'))

    def test_04_model_and_method_restrictions(self):
        partner_model = self.env['ir.model'].search([('model', '=', 'res.partner')], limit=1)
        key = self.ApiKey.create({
            'name': 'Partner Readonly Key',
            'user_id': self.test_user.id,
            'allowed_model_ids': [(6, 0, [partner_model.id])],
            'allowed_methods': 'search_read,read',
        })
        self.assertTrue(key.check_model_allowed('res.partner'))
        self.assertFalse(key.check_model_allowed('res.users'))
        self.assertTrue(key.check_method_allowed('search_read'))
        self.assertTrue(key.check_method_allowed('read'))
        self.assertFalse(key.check_method_allowed('create'))
        self.assertFalse(key.check_method_allowed('unlink'))

    def test_05_rate_limiting_counts_per_key(self):
        key_a = self.ApiKey.create({
            'name': 'Rate Limited Key A',
            'user_id': self.test_user.id,
            'rate_limit_requests': 2,
            'rate_limit_interval': 'minute',
        })
        key_b = self.ApiKey.create({
            'name': 'Rate Limited Key B',
            'user_id': self.test_user.id,
            'rate_limit_requests': 2,
            'rate_limit_interval': 'minute',
        })
        key_a.flush()
        ok, _msg = key_a.consume_rate_limit()
        self.assertTrue(ok)
        key_a.flush()
        ok, _msg = key_a.consume_rate_limit()
        self.assertTrue(ok)
        key_a.flush()
        ok, msg = key_a.consume_rate_limit()
        self.assertFalse(ok)
        self.assertIn('Rate limit exceeded', msg)

        key_b.flush()
        ok, _msg = key_b.consume_rate_limit()
        self.assertTrue(ok)

    def test_06_non_manager_cannot_create_key_for_other_user(self):
        with self.assertRaises(AccessError):
            self.ApiKey.with_user(self.test_user).generate_key(
                name='Stolen Key',
                user_id=self.other_user.id,
            )

    def test_07_non_manager_cannot_reassign_key_owner(self):
        key = self.ApiKey.create({
            'name': 'Owned Key',
            'user_id': self.test_user.id,
        })
        with self.assertRaises(AccessError):
            key.with_user(self.test_user).write({'user_id': self.other_user.id})

    def test_08_wizard_rule_hides_other_users_records(self):
        wizard_user = self.env['jsonrpc2.api.key.wizard'].with_user(self.test_user).create({
            'name': 'User Wizard',
            'user_id': self.test_user.id,
        })
        wizard_other = self.env['jsonrpc2.api.key.wizard'].with_user(self.other_user).create({
            'name': 'Other Wizard',
            'user_id': self.other_user.id,
        })
        visible = self.env['jsonrpc2.api.key.wizard'].with_user(self.test_user).search([])
        self.assertIn(wizard_user, visible)
        self.assertNotIn(wizard_other, visible)

    def test_09_consume_rate_limit_rejects_second_sequential_call(self):
        key = self.ApiKey.create({
            'name': 'Sequential Rate Limit Key',
            'user_id': self.test_user.id,
            'rate_limit_requests': 1,
            'rate_limit_interval': 'minute',
        })
        key.flush()
        ok, _msg = key.consume_rate_limit()
        self.assertTrue(ok)
        key.flush()
        ok, msg = key.consume_rate_limit()
        self.assertFalse(ok)
        self.assertIn('Rate limit exceeded', msg)
