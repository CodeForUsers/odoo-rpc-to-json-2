# -*- coding: utf-8 -*-
{
    'name': "JSON/2 API – Odoo 19 Compatibility Layer",

    'summary': "Exposes Odoo 19 compatible /json/2 and /jsonrpc2 endpoints in Odoo 17 with advanced security",

    'description': """
        Upgrade warning: 2.2.0 is not a drop-in replacement for 2.1.0.
        Existing API keys keep working, but clients written for 2.1.0 must
        send vals_list, accept id lists, use Bearer authentication, and set
        Content-Type application/json.

        Module that exposes two external API endpoints compatible with
        the Odoo 19 schema:

        1. **POST /json/2/<model>/<method>**
           - REST API matching the Odoo 19 /json/2 contract.
           - Body keys: ids (list of integers), context (object), remaining keys are kwargs.
           - create requires vals_list. Recordset results are always a list of ids.
           - Authentication via ``Authorization: Bearer <api_key>``.
           - Database selection via ``X-Odoo-Database`` when the name is allowed by dbfilter.
           - Responses with semantic HTTP codes (200/400/401/403/404/422/429/500).

        2. **POST /jsonrpc2**
           - JSON-RPC 2.0 compatibility layer (classic envelope).
           - Authentication via API key in the JSON body.
           - Password authentication is disabled by default.

        Security & Advanced Features:
        - API key comparison using timing-safe hmac.compare_digest with SHA-256 indexed lookup.
        - Granular model restriction per API key (allowed_model_ids).
        - Granular method restriction per API key (allowed_methods), limited to a global public ORM allowlist.
        - Technical models (ir.*, jsonrpc2.*, bus.*, infrastructure models) denied unless listed on the key.
        - IP whitelisting with CIDR subnet support per API key (allowed_ips). Client IP is remote_addr only.
        - Configurable rate limiting per API key (rate_limit_requests).
        - CORS only for origins listed in jsonrpc2.cors_origins (empty by default).
        - Authenticated documentation endpoints under /jsonrpc2/.
        - Automated daily log cleanup action with configurable retention.
        - Blocking of private methods.
        - Audit trail logging execution time (ms), caller IP, API key, and error messages.
    """,

    'author': "David Carreres Gómez",
    'maintainer': "David Carreres Gómez",
    'website': "https://www.carreres.es/",
    'support': "david@carreres.es",

    'category': 'Technical',
    'version': '17.0.18.2.2',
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
