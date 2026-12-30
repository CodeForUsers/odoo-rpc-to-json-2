# -*- coding: utf-8 -*-

import json

from odoo.tests.common import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestJson2Http(HttpCase):

    def setUp(self):
        super().setUp()
        group_user = self.env.ref('base.group_user')
        group_partner_manager = self.env.ref('base.group_partner_manager')
        self.test_user = self.env['res.users'].create({
            'name': 'API HTTP User',
            'login': 'api_http_user@example.com',
            'email': 'api_http_user@example.com',
            'groups_id': [(6, 0, [group_user.id, group_partner_manager.id])],
        })
        res = self.env['jsonrpc2.api.key'].generate_key(
            name='HTTP REST Key',
            user_id=self.test_user.id,
        )
        self.raw_key = res['key']

    def test_search_read_bearer(self):
        payload = json.dumps({
            'domain': [],
            'fields': ['name'],
            'limit': 1,
            'context': {},
        })
        response = self.url_open(
            '/json/2/res.partner/search_read',
            data=payload,
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {self.raw_key}',
                'X-Odoo-Database': self.env.cr.dbname,
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIsInstance(body, list)

    def test_unmatched_json2_path_returns_404(self):
        response = self.url_open(
            '/json/2/res.partner',
            headers={
                'Authorization': f'Bearer {self.raw_key}',
            },
        )
        self.assertEqual(response.status_code, 404)
        body = response.json()
        self.assertIn('Did you mean POST /json/2/<model>/<method>?', body.get('message', ''))

    def test_non_json_content_type_returns_415(self):
        payload = json.dumps({'domain': [], 'fields': ['name'], 'limit': 1})
        response = self.url_open(
            '/json/2/res.partner/search_read',
            data=payload,
            headers={
                'Content-Type': 'text/plain',
                'Authorization': f'Bearer {self.raw_key}',
                'X-Odoo-Database': self.env.cr.dbname,
            },
        )
        self.assertEqual(response.status_code, 415)
        body = response.json()
        self.assertIn('application/json', body.get('message', ''))

    def test_omitted_content_type_returns_415(self):
        payload = json.dumps({'domain': [], 'fields': ['name'], 'limit': 1})
        response = self.url_open(
            '/json/2/res.partner/search_read',
            data=payload,
            headers={
                'Content-Type': '',
                'Authorization': f'Bearer {self.raw_key}',
                'X-Odoo-Database': self.env.cr.dbname,
            },
        )
        self.assertEqual(response.status_code, 415)
        body = response.json()
        self.assertIn('application/json', body.get('message', ''))

    def test_json_content_type_with_charset_is_accepted(self):
        payload = json.dumps({
            'domain': [],
            'fields': ['name'],
            'limit': 1,
            'context': {},
        })
        response = self.url_open(
            '/json/2/res.partner/search_read',
            data=payload,
            headers={
                'Content-Type': 'application/json; charset=utf-8',
                'Authorization': f'Bearer {self.raw_key}',
                'X-Odoo-Database': self.env.cr.dbname,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), list)
