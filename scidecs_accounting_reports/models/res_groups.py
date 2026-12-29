# -*- coding: utf-8 -*-
from odoo import api, models


class ResGroups(models.Model):
    _inherit = "res.groups"

    @api.model
    def _acc_report_group_heading(self):
        """Show the role under its own heading: a category up to Odoo 18, a privilege from 19."""
        role = self.env.ref("scidecs_accounting_reports.group_report_user")
        field, model = (("privilege_id", "res.groups.privilege") if "privilege_id" in self._fields
                        else ("category_id", "ir.module.category"))
        if role[field]:
            return
        heading = self.env[model].create({"name": "Accounting Reports"})
        self.env["ir.model.data"].create({"module": "scidecs_accounting_reports", "name": "acc_report_role_heading", "model": model,
                                          "res_id": heading.id, "noupdate": True})
        role[field] = heading.id
