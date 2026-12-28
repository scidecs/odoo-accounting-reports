# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from ..models import report_saved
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

    def _changed(self, saved_id):
        changes = self.Saved.get_changes(saved_id)
        return {line["id"]: line["change"] for line in changes["lines"]}, {entry["what"]: entry for entry in changes["entries"]}, changes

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
        self.rent.date = "2026-04-02"
        self.rent.action_post()
        figures, entries, _changes = self._changed(saved_id)
        self.assertEqual((figures["net"], list(entries)), ("1,200.00", ["Moved out of the period"]))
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
        self.assertEqual({line["id"]: line["change"] for line in changes["lines"]},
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
        self.viewer.company_ids = self.company
        with self.assertRaises(AccessError):
            self.Saved.get_saved(saved_id)

    def test_files_of_a_copy(self):
        saved_id = self._save()
        self._entry("2026-03-15", rent=250, bank=-250)
        Engine = self.env["acc.report.engine"].with_user(self.viewer)
        self.assertEqual(self._cells(Engine._data_for_export({}, False, saved_id), "net"), [4000])
        self.assertTrue(Engine.export_xlsx({}, False, saved_id)["content"])
