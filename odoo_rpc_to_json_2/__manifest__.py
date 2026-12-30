# -*- coding: utf-8 -*-
{
    'name': 'JSON/2 API – Odoo 19 Compatibility Layer',

    'summary': 'Exposes Odoo 19 compatible /json/2 and /jsonrpc2 endpoints in Odoo 16 with advanced security',

    'description': """
        Upgrade warning: 2.2.0 is not a drop-in replacement for 2.1.0.
        Existing API keys keep working, but clients written for 2.1.0 must
        send vals_list, accept id lists, use Bearer authentication, and set
        Content-Type application/json.

        Module that exposes two external API endpoints compatible with
        the Odoo 19 schema:

        1. **POST /json/2/<model>/<method>**
           - REST API following the Odoo 19 /json/2 contract.
           - Request body uses ids, context and method kwargs.
           - create requires vals_list.
           - Recordset results are returned as lists of ids.
           - Authentication via ``Authorization: Bearer <api_key>``.
           - Database selection via ``X-Odoo-Database`` when needed.
           - Semantic HTTP codes (200/400/401/403/404/422/429/500).

        2. **POST /jsonrpc2**
           - JSON-RPC 2.0 compatibility layer (classic envelope).
           - Authentication via API key in the JSON body.
           - Password authentication is disabled by default.

        Security:
        - API keys stored as SHA-256 hashes with timing-safe comparison.
        - Database names are resolved through Odoo dbfilter / list_db.
        - Global ORM allowlist plus per-key model and method restrictions.
        - Technical models denied unless explicitly listed on the key.
        - IP allowlists using request remote_addr.
        - Per-key rate limiting.
        - Optional CORS origins from system parameters.
        - Authenticated documentation under /jsonrpc2/.
        - Audit logs and daily cleanup.
    """,

    'author': 'David Carreres Gómez',
    'maintainer': 'David Carreres Gómez',
    'website': 'https://www.carreres.es/',
    'support': 'david@carreres.es',

    'category': 'Technical',
    'version': '16.0.18.2.2.0',
    'license': 'LGPL-3',

    'images': [
        'static/description/icon.png',
        'static/description/screenshot_api_keys.png',
        'static/description/screenshot_api_key_wizard.png',
        'static/description/screenshot_api_logs.png',
    ],

    'depends': ['base'],

    'data': [
        'security/jsonrpc2_security.xml',
        'security/ir.model.access.csv',
        'data/ir_cron_data.xml',
        'views/api_key_views.xml',
        'views/api_log_views.xml',
        'views/menu.xml',
    ],

    'installable': True,
    'application': False,
    'auto_install': False,
}
