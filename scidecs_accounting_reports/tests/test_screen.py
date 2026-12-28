# -*- coding: utf-8 -*-
from odoo.tests import HttpCase, tagged

from ..models.compat import ODOO_MAJOR
from .common import ReportMixin


@tagged("post_install", "-at_install")
class TestReportScreen(ReportMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set_up_books()

    def _run(self, action, code, ready):
        path = "/odoo/action-scidecs_accounting_reports.%s" % action
        if ODOO_MAJOR < 18:
            path = "/web#action=scidecs_accounting_reports.%s" % action
        code = """
            const wait = async (check) => { for (let i = 0; i < 150; i++) { const el = check(); if (el) { return el; }
                await new Promise((done) => setTimeout(done, 100)); } throw new Error("report: timeout " + check); };
            const cell = (text, column = 0) => [...document.querySelectorAll(".o_acc_report_table tbody tr")]
                .find((row) => row.cells[column].textContent.includes(text));
            const type = (input, value) => { input.value = value; input.dispatchEvent(new Event("input", { bubbles: true })); };
            const pick = (select, value) => { select.value = value; select.dispatchEvent(new Event("change", { bubbles: true })); };
            const button = (text) => [...document.querySelectorAll(".o_acc_report button")].find((el) => el.textContent.trim() === text);
            (async () => { %s; console.log("test successful"); })().catch((error) => console.error(error.message));
        """ % code
        self.browser_js(path, code, ready="Boolean(document.querySelector('%s'))" % ready, login="report_viewer", timeout=120)

    def test_profit_and_loss_on_screen(self):
        self._run("action_report_profit_loss", """
            const inputs = () => document.querySelectorAll(".o_acc_report input[type=date]");
            pick(inputs()[0], "2025-01-01");
            await wait(() => cell("Income") && inputs()[0].value === "2025-01-01" && document.querySelector(".o_acc_report .text-muted").textContent.includes("2025"));
            pick(inputs()[1], "2025-12-31");
            await wait(() => cell("Net Profit") && cell("Net Profit").textContent.includes("2,000.00"));
            button("Save a Copy").click();
            type(await wait(() => document.querySelector(".o_acc_report input[maxlength]")), "Year 2025");
            await wait(() => button("Save") && !button("Save").disabled);
            button("Save").click();
            await wait(() => !button("Save"));
        """, ".o_acc_report h2")
        saved = self.env["acc.report.saved"].search([("name", "=", "Year 2025")])
        self.assertEqual((saved.report, saved.user_id), ("profit_loss", self.viewer))

    def test_ledger_unfolds(self):
        self._run("action_report_general_ledger", """
            const inputs = () => document.querySelectorAll(".o_acc_report input[type=date]");
            pick(inputs()[1], "2026-12-31");
            await wait(() => inputs()[1].value === "2026-12-31" && cell("101000 Bank"));
            pick(inputs()[0], "2025-01-01");
            await wait(() => cell("101000 Bank") && cell("101000 Bank").textContent.includes("10,050.00"));
            cell("101000 Bank").cells[0].click();
            const entry = await wait(() => document.querySelectorAll(".o_acc_report_table tr.text-muted").length === 4 && document.querySelector(".o_acc_report_table tr.text-muted"));
            entry.cells[0].click();
            await wait(() => document.querySelectorAll(".o_list_view .o_data_row td[name=account_id]").length === 2);
            document.querySelector(".o_breadcrumb a, .breadcrumb a").click();
            await wait(() => inputs()[0] && inputs()[0].value === "2025-01-01" && cell("101000 Bank"));
        """, ".o_acc_report h2")
