# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from ..models import report_saved
from ..models.compat import ODOO_MAJOR
from .common import ReportMixin


@tagged("post_install", "-at_install")
class TestSavedReports(ReportMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set_up_books()
        cls.Saved = cls.env["acc.report.saved"].with_user(cls.viewer)

    def _save(self, report="profit_loss", **options):
        return self.Saved.save_report(dict({"report": report, "period": "custom", "date_from": "2026-01-01", "date_to": "2026-03-31"}, **options),
                                      "First quarter for the bank", "Harbour Bank")

    def _yesterday(self, saved_id):
        """In a test everything has the same time stamp."""
        self.env.cr.execute("UPDATE acc_report_saved SET create_date = create_date - interval '1 day' WHERE id = %s", (saved_id,))
        self.Saved.browse(saved_id).invalidate_recordset(["create_date"])

    def _changed(self, saved_id):
        changes = self.Saved.get_changes(saved_id)
        return {line["line"]: line["change"] for line in changes["lines"]}, {entry["what"]: entry for entry in changes["entries"]}, changes

    def test_nothing_changed(self):
        for report in ("profit_loss", "balance_sheet", "trial_balance", "general_ledger", "partner_ledger", "aged_receivable", "aged_payable"):
            changes = self.Saved.get_changes(self._save(report))
            self.assertEqual((changes["lines"], changes["entries"]), ([], []), report)

    def test_entries_of_other_periods_do_not_matter(self):
        saved_id = self._save()
        self._entry("2026-05-01", rent=100, bank=-100)
        self.assertFalse(self.Saved.get_changes(saved_id)["lines"])

    def test_entry_added_later(self):
        saved_id = self._save()
        self._yesterday(saved_id)
        late = self._entry("2026-03-15", rent=250, bank=-250)
        figures, entries, _changes = self._changed(saved_id)
        self.assertEqual(figures["net"], "-250.00")
        self.assertEqual(figures["account-%s" % self.accounts["rent"].id], "250.00")
        self.assertEqual(entries["Added"]["move_id"], late.id)
        self.assertEqual([effect["change"] for effect in entries["Added"]["effects"]], ["250.00"])
        # The copy itself still shows what was handed over
        copy = self.Saved.get_saved(saved_id)
        self.assertEqual(self._cells(copy, "net"), [4000])
        self.assertEqual((copy["saved"]["note"], copy["saved"]["by"]), ("Harbour Bank", "Viewer"))

    def test_entry_set_to_draft_edited_moved_and_deleted(self):
        saved_id = self._save()
        self.rent.button_draft()
        figures, entries, _changes = self._changed(saved_id)
        self.assertEqual((figures["net"], list(entries)), ("1,200.00", ["Set to draft"]))
        debit, credit = self.rent.line_ids.filtered("debit"), self.rent.line_ids.filtered("credit")
        self.rent.write({"line_ids": [Command.update(debit.id, {"debit": 1300}), Command.update(credit.id, {"credit": 1300})]})
        self.rent.action_post()
        figures, entries, _changes = self._changed(saved_id)
        self.assertEqual((figures["net"], list(entries)), ("-100.00", ["Changed"]))
        self.rent.button_draft()
        self.rent.write({"name": False if ODOO_MAJOR >= 18 else "/", "date": "2026-04-02"})
        self.rent.action_post()
        figures, entries, _changes = self._changed(saved_id)
        self.assertEqual((figures["net"], list(entries)), ("1,200.00", ["Date changed"]))
        self.rent.button_draft()
        self.rent.with_context(force_delete=True).unlink()
        figures, entries, _changes = self._changed(saved_id)
        self.assertEqual(list(entries), ["Deleted"])
        self.assertTrue(entries["Deleted"]["name"])

    def test_two_changes_that_cancel_out(self):
        """The total is the same, but the entries behind it are not."""
        saved_id = self._save()
        self._entry("2026-03-15", rent=250, bank=-250)
        self._entry("2026-03-16", rent=-250, bank=250)
        _figures, _entries, changes = self._changed(saved_id)
        self.assertEqual((len(changes["lines"]), len(changes["entries"])), (0, 2))

    def test_customer_changed(self):
        saved_id = self._save("partner_ledger")
        line = self.sale1.line_ids.filtered("debit")
        self.sale1.button_draft()
        line.partner_id = self.customer2
        self.sale1.action_post()
        _figures, _entries, changes = self._changed(saved_id)
        self.assertEqual({line["line"]: line["change"] for line in changes["lines"] if line["column"] == "Closing"},
                         {"partner-%s" % self.customer.id: "-5,000.00", "partner-%s" % self.customer2.id: "5,000.00"})
        self.assertEqual(len(changes["entries"]), 1)

    def test_too_many_entries_to_keep(self):
        with patch.object(report_saved, "TRACE_LIMIT", 2):
            saved_id = self._save()
        self._entry("2026-03-15", rent=250, bank=-250)
        changes = self.Saved.get_changes(saved_id)
        self.assertFalse(changes["traced"])
        self.assertTrue(changes["lines"])
        self.assertFalse(changes["entries"])

        with patch.object(report_saved, "TRACE_LIMIT", 6):
            saved_id = self._save()  # 6 amounts of income and expenses: just enough
            self.assertTrue(self.Saved.get_changes(saved_id)["traced"])
            self._entry("2026-03-16", rent=10, bank=-10)
            self._entry("2026-03-17", rent=-10, bank=10)
            changes = self.Saved.get_changes(saved_id)
        self.assertFalse(changes["traced"])  # never "nothing changed" without having looked

    def test_change_in_the_period_beside_it(self):
        saved_id = self._save(compare="year")
        self._yesterday(saved_id)
        self._entry("2025-02-15", rent=500, bank=-500)
        _figures, entries, changes = self._changed(saved_id)
        self.assertEqual({(line["line"], line["change"]) for line in changes["lines"] if line["kind"] == "total"},
                         {("operating", "-500.00"), ("net", "-500.00")})
        self.assertTrue(all("2025" in line["column"] for line in changes["lines"]))
        self.assertEqual(list(entries), ["Added"])

    def test_entry_moved_over_the_first_day(self):
        """Closing stays the same, opening and debit do not."""
        moved = self._entry("2025-12-30", journal=self.other_journal, machine=400, loan=-400)
        saved_id = self._save("trial_balance")
        moved.button_draft()
        moved.write({"name": False if ODOO_MAJOR >= 18 else "/", "date": "2026-01-02"})
        moved.action_post()
        _figures, entries, changes = self._changed(saved_id)
        machine = {line["column"]: line["change"] for line in changes["lines"] if line["line"] == "account-%s" % self.accounts["machine"].id}
        self.assertEqual(machine, {"Opening": "-400.00", "Debit": "400.00"})
        self.assertEqual(list(entries), ["Date changed"])

    def test_due_date_changed(self):
        saved_id = self._save("aged_receivable")
        self.sale2.line_ids.filtered("debit").date_maturity = "2026-03-21"
        _figures, entries, changes = self._changed(saved_id)
        self.assertEqual({line["column"]: line["change"] for line in changes["lines"] if line["line"] == "total"}, {"Not Due": "-2,000.00", "1 - 30": "2,000.00"})
        self.assertEqual(list(entries), ["Changed"])

    def test_matched_later(self):
        """No entry changed, but two that were there already were matched."""
        payment = self._entry("2026-03-25", bank=5000, debtors=(-5000, self.customer, "2026-03-25"))
        saved_id = self._save("aged_receivable")
        (payment.line_ids | self.sale1.line_ids).filtered(lambda line: line.account_id == self.accounts["debtors"]).reconcile()
        _figures, _entries, changes = self._changed(saved_id)
        self.assertTrue(changes["lines"])
        self.assertFalse(changes["entries"])
        self.assertTrue(changes["traced"] and changes["aged"])

    def test_account_changed(self):
        saved_id = self._save()
        self.rent.button_draft()
        self.rent.line_ids.filtered("debit").account_id = self.accounts["machine"]
        self.rent.action_post()
        self.assertEqual(list(self._changed(saved_id)[1]), ["Accounts changed"])

    def test_draft_of_that_time_posted_later(self):
        draft = self._entry("2026-03-10", post=False, rent=90, bank=-90)
        saved_id = self._save()
        self.env.cr.execute("UPDATE account_move SET create_date = create_date - interval '1 day' WHERE id = %s", (draft.id,))
        draft.invalidate_recordset(["create_date"])
        draft.action_post()
        self.assertEqual(list(self._changed(saved_id)[1]), ["Posted, or moved into the report"])

    def test_copies_are_final(self):
        saved = self.Saved.browse(self._save())
        for user in (self.viewer, self.accountant):
            with self.assertRaises(AccessError):
                saved.with_user(user).write({"name": "x"})
        with self.assertRaises(AccessError):
            self.Saved.create({"name": "x", "report": "profit_loss"})
        with self.assertRaises(AccessError):
            saved.read(["figures"])
        with self.assertRaises(AccessError):
            saved.unlink()
        saved.with_user(self.accountant).unlink()
        with self.assertRaises(UserError):
            self.Saved.get_saved(saved.id)

    def test_name_needed_and_role(self):
        with self.assertRaises(UserError):
            self.Saved.save_report({"report": "profit_loss"}, "  ")
        saved_id = self._save()
        for call in ("get_saved", "get_changes"):
            with self.assertRaises(AccessError):
                getattr(self.env["acc.report.saved"].with_user(self.clerk), call)(saved_id)
            with self.assertRaises(UserError):
                getattr(self.Saved, call)("1; drop")

    def test_copy_of_two_companies(self):
        second = self._company("Lakeside Rentals")
        accounts, journal, _other = self._chart(second)
        self._entry("2026-02-01", journal=journal, accounts=accounts, bank=700, sales=-700)
        self.viewer.company_ids |= second
        saved_id = self.Saved.with_context(allowed_company_ids=[self.company.id, second.id]).save_report(
            {"report": "profit_loss", "period": "custom", "date_from": "2026-01-01", "date_to": "2026-03-31"}, "Both")
        self.assertEqual(self._cells(self.Saved.get_saved(saved_id), "net"), [4700])
        self.assertFalse(self.Saved.get_changes(saved_id)["lines"])  # compared for both, whatever is ticked now
        only_second = self.Saved.with_context(allowed_company_ids=second.ids).save_report({"report": "trial_balance"}, "Rentals")
        self.assertEqual(self.env["acc.report.engine"].with_user(self.viewer)._data_for_export({}, False, only_second)[1].env.company, second)  # its letterhead
        self.viewer.company_ids = self.company
        with self.assertRaises(AccessError):
            self.Saved.get_saved(saved_id)

    def test_files_of_a_copy(self):
        saved_id = self._save()
        self._entry("2026-03-15", rent=250, bank=-250)
        Engine = self.env["acc.report.engine"].with_user(self.viewer)
        self.assertEqual(self._cells(Engine._data_for_export({}, False, saved_id)[0], "net"), [4000])
        self.assertTrue(Engine.export_xlsx({}, False, saved_id)["content"])
