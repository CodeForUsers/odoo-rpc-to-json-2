# -*- coding: utf-8 -*-
{
    'name': 'JSON/2 API – Odoo 19 Compatibility Layer',

    'summary': 'Exposes Odoo 19 compatible /json/2 and /jsonrpc2 endpoints in Odoo 18 with advanced security',

    'description': """
        Upgrade warning: 2.2.0 is not a drop-in replacement for 2.1.0.
        Existing API keys keep working, but clients written for 2.1.0 must
        send vals_list, accept id lists, use Bearer authentication, and set
        Content-Type application/json.

        Module that exposes two external API endpoints compatible with
        the Odoo 19 schema:

        1. **POST /json/2/<model>/<method>**
           - REST API matching the Odoo 19 /json/2 contract.
           - Authentication via ``Authorization: Bearer <api_key>``.
           - Database selection via ``X-Odoo-Database`` HTTP header.
           - Request body uses ``ids``, ``context`` and method kwargs.
           - ``create`` requires ``vals_list``.
           - Recordset results are always returned as a list of ids.
           - Semantic HTTP codes (200/400/401/403/404/422/429/500).

        2. **POST /jsonrpc2**
           - JSON-RPC 2.0 compatibility layer (classic envelope).
           - Authentication via API key in the JSON body.
           - Password authentication is disabled by default.

        Security:
        - API keys stored as SHA-256 hashes with timing-safe comparison.
        - Database names are resolved through Odoo dbfilter; unfiltered names are rejected.
        - Global ORM allowlist; API keys can only restrict methods, never expand them.
        - Technical models (ir.*, jsonrpc2.*, bus.*, infrastructure) are denied by default.
        - IP allowlists use request.httprequest.remote_addr only.
        - Rate limiting is counted per API key.
        - CORS is disabled unless jsonrpc2.cors_origins is configured.
        - Documentation endpoints live under /jsonrpc2 and require a Bearer API key.
        - Client context cannot enable sudo or switch uid.
    """,

    'author': 'David Carreres Gómez',
    'maintainer': 'David Carreres Gómez',
    'website': 'https://www.carreres.es/',
    'support': 'david@carreres.es',

    'category': 'Technical',
    'version': '18.0.2.2.0',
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
        'data/ir_config_parameter.xml',
        'data/ir_cron_data.xml',
        'views/api_key_views.xml',
        'views/api_log_views.xml',
        'views/menu.xml',
    ],

    'installable': True,
    'application': False,
    'auto_install': False,
}
