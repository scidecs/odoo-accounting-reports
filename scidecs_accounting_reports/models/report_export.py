# -*- coding: utf-8 -*-
"""Excel and PDF of exactly what is on the screen."""
import base64
import io
import re

import xlsxwriter

from odoo import api, fields, models
from odoo.exceptions import UserError

from .report_engine import EXPORT_LIMIT

LEDGERS = ("general_ledger", "partner_ledger", "aged_receivable", "aged_payable")


class AccReportEngine(models.AbstractModel):
    _inherit = "acc.report.engine"

    @api.model
    def _data_for_export(self, options, entries=False, saved_id=False):
        """A report as shown, or as it was saved; with every entry when the person asked for it."""
        if saved_id:
            Saved = self.env["acc.report.saved"]
            return Saved.browse(Saved._id(saved_id))._load()[0]
        data = self.get_report(options)
        if not entries or data["options"]["report"] not in LEDGERS:
            return data
        lines, left = [], EXPORT_LIMIT
        for line in data["lines"]:
            lines.append(line)
            if not line.get("entries"):
                continue
            inner, more = self._entries(data["options"], line["id"], 0, left, opening=line["cells"][0] or 0.0)
            left -= len(inner)
            if more or left <= 0:
                raise UserError(self.env._("This has more than %s entries. Choose a shorter period, a journal or a partner.", EXPORT_LIMIT))
            lines += inner
        return self._with_text(dict(data, lines=lines))

    @api.model
    def _file_name(self, data, extension):
        name = "%s %s" % (data["title"], data["options"]["date_to"])
        return "%s.%s" % (re.sub(r"[^\w\- ]", "", name).strip() or "report", extension)

    @api.model
    def export_xlsx(self, options, entries=False, saved_id=False):
        self._check_user()
        data = self._data_for_export(options, entries, saved_id)
        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
        sheet = book.add_worksheet(re.sub(r"[\[\]:*?/\\]", "", data["title"])[:31])
        digits = self.env.company.currency_id.decimal_places
        amount = "#,##0" + ("." + "0" * digits if digits else "")
        style = lambda **more: book.add_format(dict({"font_name": "Arial", "font_size": 10}, **more))
        head = style(bold=True, bottom=1, align="right")
        looks = {}
        for kind, more in (("total", {"bold": True, "top": 1}), ("section", {"bold": True}), ("account", {}), ("entry", {"font_color": "#555555"})):
            looks[kind] = {"text": style(**more), "amount": style(num_format=amount, **more), "percent": style(num_format='0.0" %"', **more)}
        sheet.write_string(0, 0, data["title"], style(bold=True, font_size=14))
        sheet.write_string(1, 0, "%s, %s, %s" % (data["companies"], data["subtitle"], data["currency"]), style(font_color="#555555"))
        for column, spec in enumerate(data["columns"], 1):
            sheet.write_string(3, column, spec["name"], head)
        for row, line in enumerate(data["lines"], 4):
            look = looks[line["kind"]]
            sheet.write_string(row, 0, "   " * max(line["level"] - 1, 0) + line["name"], look["text"])
            for column, (value, spec) in enumerate(zip(line["cells"], data["columns"]), 1):
                if value is None:
                    sheet.write_blank(row, column, None, look["text"])
                else:
                    sheet.write_number(row, column, value, look[spec["type"]])
        sheet.set_column(0, 0, 60)
        sheet.set_column(1, len(data["columns"]), 18)
        sheet.freeze_panes(4, 1)
        book.close()
        return {"name": self._file_name(data, "xlsx"), "content": base64.b64encode(buffer.getvalue()).decode()}

    @api.model
    def export_pdf(self, options, entries=False, saved_id=False):
        self._check_user()
        data = self._data_for_export(options, entries, saved_id)
        # The report action is Odoo's own record; the figures were read above with the user's rights.
        content, _kind = self.env["ir.actions.report"].sudo()._render_qweb_pdf(
            "scidecs_accounting_reports.action_report_document", self.env.company.ids, data={"report": data})
        return {"name": self._file_name(data, "pdf"), "content": base64.b64encode(content if isinstance(content, bytes) else content.encode()).decode()}


class AccReportDocument(models.AbstractModel):
    _name = "report.scidecs_accounting_reports.document"
    _description = "Accounting Reports: printed document"

    @api.model
    def _get_report_values(self, docids, data=None):
        report = (data or {}).get("report")
        if not report or not self.env.su:  # only export_pdf makes this, never an address typed in the browser
            raise UserError(self.env._("Print a report from its own screen."))
        return {"docs": self.env["res.company"].browse(docids), "company": self.env.company, "report": report,
                "wide": len(report["columns"]) > 4, "printed_on": fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime("%Y-%m-%d %H:%M")}
