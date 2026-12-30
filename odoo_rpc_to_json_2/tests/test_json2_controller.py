# -*- coding: utf-8 -*-

from odoo.tests.common import TransactionCase

from ..services import jsonrpc2_service as svc


class TestJson2ServiceAndController(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.registry.enter_test_mode(cls.cr)
        cls.addClassCleanup(cls.registry.leave_test_mode)

    def setUp(self):
        super().setUp()
        self.ApiKey = self.env['jsonrpc2.api.key']
        group_user = self.env.ref('base.group_user')
        group_partner_manager = self.env.ref('base.group_partner_manager')
        self.test_user = self.env['res.users'].create({
            'name': 'API REST User',
            'login': 'api_rest_user@example.com',
            'email': 'api_rest_user@example.com',
            'groups_id': [(6, 0, [group_user.id, group_partner_manager.id])],
        })
        res = self.ApiKey.generate_key(
            name='Test REST Key',
            user_id=self.test_user.id,
        )
        self.raw_key = res['key']
        self.key_rec = self.ApiKey.browse(res['id'])
        self.db_name = self.env.cr.dbname

    def _auth_headers(self, raw_key=None):
        return {
            'Authorization': f'Bearer {raw_key or self.raw_key}',
            'X-Odoo-Database': self.db_name,
        }

    def test_01_authenticate_from_headers_success(self):
        db, uid, err, meta = svc.authenticate_from_headers(self._auth_headers())
        self.assertIsNone(err)
        self.assertEqual(db, self.db_name)
        self.assertEqual(uid, self.test_user.id)
        self.assertEqual(meta['api_key_id'], self.key_rec.id)

    def test_02_authenticate_missing_or_bad_key(self):
        headers = {
            'Authorization': 'Bearer jrpc2_invalid_random_key_1234567890',
            'X-Odoo-Database': self.db_name,
        }
        db, uid, err, _meta = svc.authenticate_from_headers(headers)
        self.assertIsNotNone(err)
        http_code, _exc_type, _msg = err
        self.assertEqual(http_code, 401)

    def test_03_execute_orm_private_method_blocked(self):
        result, exc_info = svc.execute_orm(
            self.db_name, self.test_user.id, 'res.partner', '_compute_display_name',
            {}, '127.0.0.1', debug=False, api_key_id=self.key_rec.id,
        )
        self.assertIsNone(result)
        self.assertIsNotNone(exc_info)
        http_code, _exc_name, _msg, _args, _tb = exc_info
        self.assertEqual(http_code, 403)

    def test_04_jsonrpc2_dispatch_search_read_empty_domain(self):
        payload = {
            'jsonrpc': '2.0',
            'method': 'call',
            'id': 42,
            'params': {
                'db': self.db_name,
                'api_key': self.raw_key,
                'model': 'res.partner',
                'method': 'search_read',
                'args': [[]],
                'kwargs': {'fields': ['name'], 'limit': 1},
            },
        }
        resp = svc.dispatch(payload, client_ip='127.0.0.1', debug=False)
        self.assertEqual(resp.get('jsonrpc'), '2.0')
        self.assertEqual(resp.get('id'), 42)
        self.assertIn('result', resp)
        self.assertNotIn('error', resp)
        self.assertIsInstance(resp['result'], list)

    def test_05_dynamic_schema_introspection(self):
        schema = svc.get_model_schema(
            self.db_name, self.test_user.id, 'res.partner', api_key_id=self.key_rec.id,
        )
        self.assertEqual(schema['model'], 'res.partner')
        self.assertIn('properties', schema)
        self.assertIn('name', schema['properties'])
        self.assertIn('supported_methods', schema)
        self.assertIn('search_read', schema['supported_methods'])
        self.assertIn('vals_list', schema['supported_methods']['create']['example_payload'])

    def test_06_list_accessible_models(self):
        models_list = svc.list_accessible_models(
            self.db_name, self.test_user.id, api_key_id=self.key_rec.id,
        )
        model_names = [item['model'] for item in models_list]
        self.assertIn('res.partner', model_names)
        self.assertNotIn('ir.model', model_names)
        self.assertNotIn('jsonrpc2.api.key', model_names)

    def test_07_allowlist_blocks_unlisted_method(self):
        result, exc_info = svc.execute_orm(
            self.db_name, self.test_user.id, 'res.partner', 'mapped',
            {'ids': []}, '127.0.0.1', debug=False, api_key_id=self.key_rec.id,
        )
        self.assertIsNone(result)
        self.assertEqual(exc_info[0], 403)

    def test_08_inactive_user_is_rejected(self):
        self.test_user.active = False
        self.env.flush_all()
        db, uid, err, _meta = svc.authenticate_from_headers(self._auth_headers())
        self.assertIsNone(db)
        self.assertIsNone(uid)
        self.assertEqual(err[0], 401)

    def test_09_rest_create_requires_vals_list(self):
        result, exc_info = svc.execute_orm(
            self.db_name, self.test_user.id, 'res.partner', 'create',
            {'name': 'Flat Create Should Fail'},
            '127.0.0.1', debug=False, api_key_id=self.key_rec.id,
        )
        self.assertIsNone(result)
        self.assertEqual(exc_info[0], 422)

        result, exc_info = svc.execute_orm(
            self.db_name, self.test_user.id, 'res.partner', 'create',
            {'vals_list': [{'name': 'JSON2 REST Partner'}], 'context': {}},
            '127.0.0.1', debug=False, api_key_id=self.key_rec.id,
        )
        self.assertIsNone(exc_info)
        self.assertIsInstance(result, list)
        self.assertEqual(len(result), 1)
        partner = self.env['res.partner'].browse(result[0])
        self.assertEqual(partner.name, 'JSON2 REST Partner')

    def test_10_search_read_with_context_and_ids_list(self):
        partner = self.env['res.partner'].create({'name': 'JSON2 Context Partner'})
        result, exc_info = svc.execute_orm(
            self.db_name, self.test_user.id, 'res.partner', 'search',
            {
                'domain': [('id', '=', partner.id)],
                'context': {'lang': 'en_US', 'uid': 1, 'su': True},
            },
            '127.0.0.1', debug=False, api_key_id=self.key_rec.id,
        )
        self.assertIsNone(exc_info)
        self.assertEqual(result, [partner.id])

        result, exc_info = svc.execute_orm(
            self.db_name, self.test_user.id, 'res.partner', 'read',
            {'ids': [partner.id], 'fields': ['name']},
            '127.0.0.1', debug=False, api_key_id=self.key_rec.id,
        )
        self.assertIsNone(exc_info)
        self.assertEqual(result[0]['name'], 'JSON2 Context Partner')

    def test_11_missing_model_returns_404(self):
        result, exc_info = svc.execute_orm(
            self.db_name, self.test_user.id, 'no.such.model', 'search_read',
            {'domain': []}, '127.0.0.1', debug=False, api_key_id=self.key_rec.id,
        )
        self.assertIsNone(result)
        self.assertEqual(exc_info[0], 404)

    def test_12_password_auth_disabled_by_default(self):
        payload = {
            'jsonrpc': '2.0',
            'method': 'call',
            'id': 7,
            'params': {
                'db': self.db_name,
                'login': 'admin',
                'password': 'admin',
                'model': 'res.partner',
                'method': 'search_read',
                'args': [[]],
                'kwargs': {'fields': ['name'], 'limit': 1},
            },
        }
        resp = svc.dispatch(payload, client_ip='127.0.0.1', debug=False)
        self.assertIn('error', resp)
        self.assertIn('disabled', resp['error']['message'].lower())
