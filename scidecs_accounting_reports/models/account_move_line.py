# -*- coding: utf-8 -*-
from odoo import models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def action_acc_report_entry(self):
        """A click on a line of the app's list opens its entry."""
        self.ensure_one()
        return self.env["acc.report.engine"].open_entry(self.move_id.id)
