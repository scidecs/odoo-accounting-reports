# -*- coding: utf-8 -*-
{
    "name": "Accounting Reports",
    "summary": "Financial statements for Community, and what changed since",
    "description": """
Accounting Reports
==================
Financial statements for Community, and what changed since. Free, for Odoo 17, 18, 19 and 20, Community and Enterprise.
""",
    "version": "19.0.1.0.0",
    "category": "Accounting/Accounting",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-accounting-reports",
    "support": "hello@scidecs.com",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail", "account"],
    "data": [
        "security/groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule_data.xml",
        "report/document.xml",
        "views/report_views.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
    ],
    "assets": {"web.assets_backend": ["scidecs_accounting_reports/static/src/report/*"]},
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
    "auto_install": False,
}
