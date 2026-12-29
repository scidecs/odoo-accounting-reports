# -*- coding: utf-8 -*-
import base64
import io
import zipfile
from unittest.mock import patch
from xml.etree import ElementTree

from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from ..models import report_engine, report_export
from ..models.compat import ODOO_MAJOR, OWN_GROUPS_FIELD
from .common import ReportMixin


@tagged("post_install", "-at_install")
class TestReportFigures(ReportMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set_up_books()

    # ------------------------------------------------------------------ statements
    def test_profit_and_loss(self):
        data = self._get("profit_loss")
        for line, amount in (("income", 7000), ("sales", 7000), ("direct", 1500), ("gross", 5500), ("expense", 1200), ("rent", 1200),
                             ("depreciation", 300), ("operating", 4000), ("other_income", 50), ("other_expense", 0), ("net", 4050)):
            self.assertEqual(self._cells(data, line), [amount], line)

    def test_profit_and_loss_of_one_quarter(self):
        data = self._get("profit_loss", date_to="2026-03-31")
        self.assertEqual(self._cells(data, "net"), [4000])

    def test_comparison(self):
        data = self._get("profit_loss", compare="year")
        self.assertEqual(self._cells(data, "sales"), [7000, 3000, 4000, 133.3])
        self.assertEqual(self._cells(data, "direct"), [1500, 0, 1500, None])  # no percentage from zero
        self.assertEqual(self._cells(data, "net"), [4050, 2000, 2050, 102.5])
        data = self._get("profit_loss", date_from="2026-04-01", date_to="2026-06-30", compare="previous")
        self.assertEqual(self._cells(data, "net"), [50, 4000, -3950, -98.8])

    def test_periods_to_compare(self):
        earlier = lambda first, last, compare: [str(day) for day in self.env["acc.report.engine"]._earlier(
            report_engine.fields.Date.to_date(first), report_engine.fields.Date.to_date(last), compare)]
        self.assertEqual(earlier("2026-03-01", "2026-03-31", "previous"), ["2026-02-01", "2026-02-28"])
        self.assertEqual(earlier("2026-02-01", "2026-02-28", "year"), ["2025-02-01", "2025-02-28"])
        self.assertEqual(earlier("2024-02-01", "2024-02-29", "year"), ["2023-02-01", "2023-02-28"])
        self.assertEqual(earlier("2026-01-10", "2026-01-19", "previous"), ["2025-12-31", "2026-01-09"])

    def test_balance_sheet(self):
        data = self._get("balance_sheet")
        for line, amount in (("cash", 7850), ("receivable", 10000), ("fixed", 3700), ("assets", 21550), ("payable", 1500), ("loans", 4000),
                             ("liabilities", 5500), ("capital", 10000), ("years_before", 2000), ("this_year", 4050), ("equity", 16050),
                             ("both", 21550)):
            self.assertEqual(self._cells(data, line)[0], amount, line)
        self.assertFalse([check for check in data["checks"] if check["level"] == "danger"])

    def test_balance_sheet_last_year_beside_it(self):
        data = self._get("balance_sheet", compare="year")
        self.assertEqual(self._cells(data, "assets")[:2], [21550, 12000])
        self.assertEqual(self._cells(data, "both")[:2], [21550, 12000])
        self.assertEqual(self._cells(data, "this_year")[:2], [4050, 2000])
        self.assertEqual(self._cells(data, "years_before")[:2], [2000, 0])

    def test_year_that_ends_in_march(self):
        self.company.write({"fiscalyear_last_month": "3", "fiscalyear_last_day": 31})
        data = self._get("balance_sheet", date_to="2026-04-30")  # year from 1 April 2026
        self.assertEqual(self._cells(data, "this_year"), [50])
        self.assertEqual(self._cells(data, "years_before"), [6000])
        self.assertEqual(self._cells(data, "assets"), self._cells(data, "both"))

    def test_year_closed_by_hand(self):
        """A closing entry moves last year's result to equity: nothing is counted twice."""
        self._entry("2025-12-31", journal=self.other_journal, sales=3000, rent=-1000, capital=-2000)
        data = self._get("balance_sheet")
        self.assertEqual(self._cells(data, "years_before"), [0])
        self.assertEqual(self._cells(data, "capital"), [12000])
        self.assertEqual(self._cells(data, "both"), [21550])

    # ------------------------------------------------------------------ ledgers
    def test_trial_balance(self):
        data = self._get("trial_balance")
        self.assertEqual(self._cells(data, "bank"), [9000, 50, 1200, 7850])
        self.assertEqual(self._cells(data, "sales"), [0, 0, 7000, -7000])  # a new year starts at zero
        self.assertEqual(self._cells(data, "earlier"), [-2000, 0, 0, -2000])
        self.assertEqual(self._cells(data, "total"), [0, 14050, 14050, 0])

    def test_trial_balance_in_the_middle_of_a_year(self):
        data = self._get("trial_balance", date_from="2026-03-01", date_to="2026-03-31")
        self.assertEqual(self._cells(data, "sales"), [-5000, 0, 2000, -7000])
        self.assertEqual(self._cells(data, "total")[0], 0)

    def test_general_ledger_entries(self):
        data = self._get("general_ledger")
        Engine = self.env["acc.report.engine"].with_user(self.viewer)
        line_id = "account-%s" % self.accounts["bank"].id
        page = Engine.get_entries(data["options"], line_id)
        self.assertEqual([line["cells"][1:] for line in page["lines"]], [[0, 1200, 7800], [50, 0, 7850]])
        with patch.object(report_engine, "PAGE", 1):
            first = Engine.get_entries(data["options"], line_id)
            second = Engine.get_entries(data["options"], line_id, 1)
        self.assertTrue(first["more"])
        self.assertFalse(second["more"])
        self.assertEqual(second["lines"][0]["cells"][3], 7850)

    def test_partner_ledger(self):
        data = self._get("partner_ledger")
        self.assertEqual(self._cells(data, "partner-%s" % self.customer.id), [3000, 5000, 0, 8000])
        self.assertEqual(self._cells(data, "partner-%s" % self.vendor.id), [0, 0, 1500, -1500])
        self.assertEqual(self._cells(data, "total"), [3000, 7000, 1500, 8500])
        only = self._get("partner_ledger", partner_id=self.vendor.id)
        self.assertEqual(self._cells(only, "total"), [0, 0, 1500, -1500])

    # ------------------------------------------------------------------ ageing
    def _pay(self, day, amount, move):
        payment = self._entry(day, bank=amount, debtors=(-amount, self.customer, day))
        (payment.line_ids | move.line_ids).filtered(lambda line: line.account_id == self.accounts["debtors"]).reconcile()

    def test_ageing(self):
        data = self._get("aged_receivable", date_to="2026-04-30")
        # 3,000 due 10 July 2025; 5,000 due 14 February 2026 (75 days); 2,000 due 19 April (11 days)
        self.assertEqual(self._cells(data, "partner-%s" % self.customer.id), [0, 0, 0, 5000, 0, 3000, 8000])
        self.assertEqual(self._cells(data, "partner-%s" % self.customer2.id), [0, 2000, 0, 0, 0, 0, 2000])
        self.assertEqual(self._cells(data, "total")[-1], 10000)
        payable = self._get("aged_payable", date_to="2026-03-12")
        self.assertEqual(self._cells(payable, "total"), [1500, 0, 0, 0, 0, 0, 1500])  # due on the day itself is not late

    def test_ageing_on_a_past_day(self):
        self._pay("2026-05-10", 1500, self.sale1)
        self._pay("2026-06-10", 3500, self.sale1)
        line = "partner-%s" % self.customer.id
        self.assertEqual(self._cells(self._get("aged_receivable", date_to="2026-04-30"), line)[-1], 8000)
        self.assertEqual(self._cells(self._get("aged_receivable", date_to="2026-05-31"), line)[-1], 6500)
        self.assertEqual(self._cells(self._get("aged_receivable", date_to="2026-06-30"), line)[-1], 3000)

    def test_ageing_equals_the_balance(self):
        self._pay("2026-05-10", 1500, self.sale1)
        for day in ("2026-04-30", "2026-05-31", "2026-12-31"):
            aged = self._cells(self._get("aged_receivable", date_to=day), "total")[-1]
            self.assertEqual(aged, self._cells(self._get("balance_sheet", date_to=day), "receivable")[0], day)

    def test_ageing_with_a_payment_set_to_draft(self):
        """From Odoo 19 such a payment stays matched with its invoice."""
        self._pay("2026-05-10", 5000, self.sale1)
        payment = self.env["account.move"].search([("date", "=", "2026-05-10")])
        self.assertEqual(self._cells(self._get("aged_receivable"), "total")[-1], 5000)
        payment.button_draft()
        self.assertEqual(self._cells(self._get("aged_receivable"), "total")[-1], 10000)
        self.assertEqual(self._cells(self._get("balance_sheet"), "receivable"), [10000])

    def test_ageing_entries(self):
        options = self._get("aged_receivable", date_to="2026-04-30")["options"]
        page = self.env["acc.report.engine"].with_user(self.viewer).get_entries(options, "partner-%s" % self.customer.id)
        self.assertEqual([line["cells"][-1] for line in page["lines"]], [3000, 5000])

    # ------------------------------------------------------------------ filters and checks
    def test_drafts(self):
        self._entry("2026-05-01", post=False, rent=100, bank=-100)
        data = self._get("profit_loss")
        self.assertEqual(self._cells(data, "net"), [4050])
        self.assertTrue(any(check.get("go") == "drafts" for check in data["checks"]))
        self.assertEqual(self._cells(self._get("profit_loss", draft=True), "net"), [3950])
        self.assertFalse(self._get("profit_loss", date_to="2026-04-30")["checks"])

    def test_journals(self):
        self._entry("2026-05-01", journal=self.other_journal, rent=100, bank=-100)
        self.assertEqual(self._cells(self._get("profit_loss", journal_ids=self.other_journal.ids), "net"), [-100])
        self.assertEqual(self._cells(self._get("profit_loss", journal_ids=self.journal.ids), "net"), [4050])

    def test_bank_lines_not_matched(self):
        self.journal.suspense_account_id = self.accounts["suspense"]
        self._entry("2026-05-01", bank=70, suspense=-70)
        self.assertTrue(any("Bank Suspense" in check["text"] for check in self._get("balance_sheet")["checks"]))

    def test_empty_company(self):
        empty = self._company("Empty")
        self.viewer.company_ids |= empty
        Engine = self.env["acc.report.engine"].with_user(self.viewer).with_context(allowed_company_ids=empty.ids)
        for report in report_engine.REPORTS:
            data = Engine.get_report({"report": report})
            self.assertFalse([line for line in data["lines"] if line.get("go")], report)

    def test_bad_input(self):
        Engine = self.env["acc.report.engine"].with_user(self.viewer)
        for options in ({}, None, {"report": "x"}, {"report": "__class__"}, {"report": "profit_loss", "period": "custom", "date_from": "x"},
                        {"report": "profit_loss", "period": "custom", "date_from": "2026-02-01", "date_to": "2026-01-01"}):
            with self.assertRaises(UserError):
                Engine.get_report(options)
        clean = Engine._options({"report": "profit_loss", "journal_ids": ["1 or 1=1", True, None], "compare": "x", "partner_id": "7"})
        self.assertEqual((clean["journal_ids"], clean["compare"], clean["partner_id"]), ([], "none", False))
        for line_id in ("net", "account-x", "account--1", None, 5):
            with self.assertRaises(UserError):
                Engine.get_entries({"report": "general_ledger"}, line_id)

    # ------------------------------------------------------------------ rights and companies
    def test_only_with_the_role(self):
        Engine = self.env["acc.report.engine"].with_user(self.clerk)
        options = {"report": "profit_loss"}
        for call in (lambda: Engine.get_report(options), lambda: Engine.get_entries({"report": "general_ledger"}, "account-1"), Engine.get_filters,
                     lambda: Engine.open_items(options, "account-1"), lambda: Engine.open_drafts(options), lambda: Engine.export_xlsx(options),
                     lambda: Engine.export_pdf(options), lambda: self.env["acc.report.saved"].with_user(self.clerk).save_report(options, "x")):
            with self.assertRaises(AccessError):
                call()

    def test_viewer_changes_nothing(self):
        with self.assertRaises(AccessError):
            self.sale1.with_user(self.viewer).write({"ref": "x"})
        with self.assertRaises(AccessError):
            self.sale1.line_ids.with_user(self.viewer).write({"name": "x"})
        self.assertEqual(self._cells(self._get("profit_loss", user=self.accountant), "net"), [4050])

    def test_two_companies(self):
        second = self._company("Lakeside Rentals")
        accounts, journal, _other = self._chart(second)
        self._entry("2026-02-01", journal=journal, accounts=accounts, bank=700, sales=-700)
        self.assertEqual(self._cells(self._get("profit_loss"), "net"), [4050])
        self.viewer.company_ids |= second
        both = self.env["acc.report.engine"].with_user(self.viewer).with_context(allowed_company_ids=[self.company.id, second.id]).get_report(
            {"report": "profit_loss", "period": "custom", "date_from": "2026-01-01", "date_to": "2026-12-31"})
        self.assertEqual(self._cells(both, "net"), [4750])
        self.assertTrue(all(line["name"].startswith("400000") for line in both["lines"] if line.get("parent") == "income"))

    def test_two_currencies(self):
        other = self._company("Lakeside Europe", "base.EUR")
        self.viewer.company_ids |= other
        with self.assertRaises(UserError):
            self.env["acc.report.engine"].with_user(self.viewer).with_context(
                allowed_company_ids=[self.company.id, other.id]).get_report({"report": "trial_balance"})

    def test_two_fiscal_years(self):
        other = self._company("Lakeside April")
        other.write({"fiscalyear_last_month": "3", "fiscalyear_last_day": 31})
        self.viewer.company_ids |= other
        with self.assertRaises(UserError):
            self.env["acc.report.engine"].with_user(self.viewer).with_context(
                allowed_company_ids=[self.company.id, other.id]).get_report({"report": "balance_sheet"})

    # ------------------------------------------------------------------ lists and files
    def _behind(self, data, line_id, column, field="balance"):
        action = self.env["acc.report.engine"].with_user(self.viewer).open_items(data["options"], line_id, column)
        return sum(self.env["account.move.line"].with_user(self.viewer).search(action["domain"]).mapped(field))

    def test_every_amount_opens_its_own_entries(self):
        account = lambda key: "account-%s" % self.accounts[key].id
        data = self._get("profit_loss", compare="year")
        self.assertEqual([self._behind(data, account("sales"), i) for i in (0, 1)], [-7000, -3000])
        with self.assertRaises(UserError):
            self._behind(data, account("sales"), 2)
        data = self._get("balance_sheet", compare="year")
        self.assertEqual([self._behind(data, account("bank"), i) for i in (0, 1)], [7850, 9000])
        data = self._get("trial_balance", date_from="2026-03-01", date_to="2026-03-31")
        for key in ("bank", "sales", "rent"):
            opening, debit, credit, closing = self._cells(data, key)
            self.assertEqual([self._behind(data, account(key), 0), self._behind(data, account(key), 1, "debit"),
                              self._behind(data, account(key), 2, "credit"), self._behind(data, account(key), 3)], [opening, debit, credit, closing], key)
        data = self._get("aged_receivable", date_to="2026-04-30")
        line_id = "partner-%s" % self.customer.id
        self.assertEqual([self._behind(data, line_id, i) for i in range(7)], self._cells(data, line_id))

    def test_open_items(self):
        Engine = self.env["acc.report.engine"].with_user(self.viewer)
        for report, line, total in (("profit_loss", "sales", -7000), ("balance_sheet", "bank", 7850), ("trial_balance", "bank", 9000)):
            action = Engine.open_items(self._get(report)["options"], "account-%s" % self.accounts[line].id)
            self.assertEqual(sum(self.env["account.move.line"].with_user(self.viewer).search(action["domain"]).mapped("balance")), total, report)

    def test_open_entry(self):
        Engine = self.env["acc.report.engine"]
        for_viewer = Engine.with_user(self.viewer).open_entry(self.sale1.id)
        self.assertEqual(self.env["account.move.line"].with_user(self.viewer).search(for_viewer["domain"]), self.sale1.line_ids)
        arch = self.env["account.move.line"].with_user(self.viewer).get_view(for_viewer["views"][0][0], "list" if ODOO_MAJOR >= 18 else "tree")["arch"]
        self.assertIn('name="account_id"', arch)  # Odoo's own list hides it from this role
        self.assertEqual(self.sale1.line_ids[0].with_user(self.viewer).action_acc_report_entry()["domain"], for_viewer["domain"])
        self.viewer.write({OWN_GROUPS_FIELD: [Command.link(self.env.ref("account.group_account_readonly").id)]})
        self.assertEqual(Engine.with_user(self.viewer).open_entry(self.sale1.id)["res_model"], "account.move")
        with self.assertRaises(AccessError):
            Engine.with_user(self.clerk).open_entry(self.sale1.id)
        with self.assertRaises(UserError):
            Engine.with_user(self.viewer).open_entry("1")

    def _sheet(self, file):
        """The rows of the first sheet, read without a library: ``{first cell: [other cells]}``."""
        main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(file["content"]))) as book:
            texts = ["".join(part.text or "" for part in item.iter(main + "t")) for item in ElementTree.fromstring(book.read("xl/sharedStrings.xml"))]
            sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        self.assertFalse(list(sheet.iter(main + "f")), "no cell may be a formula")
        rows = []
        for row in sheet.iter(main + "row"):
            cells = [(cell.get("t"), cell.find(main + "v")) for cell in row]
            rows.append([None if value is None else texts[int(value.text)].strip() if kind == "s" else float(value.text) for kind, value in cells])
        return rows

    def test_excel(self):
        Engine = self.env["acc.report.engine"].with_user(self.viewer)
        self.accounts["rent"].name = "=1+1"  # a name must never run as a formula
        rows = {row[0]: row[1] for row in self._sheet(Engine.export_xlsx(self._get("profit_loss")["options"])) if len(row) > 1}
        self.assertEqual((rows["Net Profit"], rows["400000 Sales"], rows["600000 =1+1"]), (4050, 7000, 1200))
        options = self._get("general_ledger")["options"]
        self.assertGreater(len(self._sheet(Engine.export_xlsx(options, True))), len(self._sheet(Engine.export_xlsx(options))))
        with patch.object(report_export, "EXPORT_LIMIT", 3), self.assertRaises(UserError):
            Engine.export_xlsx(options, True)

    def test_printed_document(self):
        data = self._get("balance_sheet", compare="year")
        html, _kind = self.env["ir.actions.report"].sudo()._render_qweb_html(
            "scidecs_accounting_reports.action_report_document", self.company.ids, data={"report": data})
        text = html.decode() if isinstance(html, bytes) else html
        self.assertIn("Total Liabilities and Equity", text)
        self.assertIn("21,550.00", text)
        with self.assertRaises(UserError):  # opened by address, without figures
            self.env["report.scidecs_accounting_reports.document"].with_user(self.clerk)._get_report_values(self.company.ids, {"report": data})
        self.assertTrue(self.env["acc.report.engine"].with_user(self.viewer).export_pdf(data["options"])["content"])

    def test_group_of_the_accountant(self):
        self.assertTrue(self.accountant.has_group("scidecs_accounting_reports.group_report_user"))
        plain = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "x", "login": "report_x", OWN_GROUPS_FIELD: [Command.set([self.env.ref("base.group_user").id])], "company_id": self.company.id, "company_ids": [Command.set(self.company.ids)]})
        self.assertFalse(plain.has_group("scidecs_accounting_reports.group_report_user"))
