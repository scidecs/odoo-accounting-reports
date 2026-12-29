# -*- coding: utf-8 -*-
from odoo.fields import Command

from ..models.compat import OWN_GROUPS_FIELD

ACCOUNTS = {
    "bank": ("101000", "Bank", "asset_cash"), "debtors": ("121000", "Customers", "asset_receivable"),
    "machine": ("151000", "Machines", "asset_fixed"), "creditors": ("211000", "Vendors", "liability_payable"),
    "loan": ("251000", "Bank Loan", "liability_non_current"), "capital": ("301000", "Capital", "equity"),
    "sales": ("400000", "Sales", "income"), "interest": ("450000", "Interest Received", "income_other"),
    "material": ("500000", "Material", "expense_direct_cost"), "rent": ("600000", "Rent", "expense"),
    "wear": ("630000", "Depreciation", "expense_depreciation"), "suspense": ("199000", "Bank Suspense", "asset_current"),
}


class ReportMixin:
    """A small company with two years of entries. All figures in the tests were worked out by hand."""

    @classmethod
    def _set_up_books(cls):
        cls.company = cls._company("Lakeside Tools")
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.accounts, cls.journal, cls.other_journal = cls._chart(cls.company)
        cls.customer, cls.customer2, cls.vendor = cls.env["res.partner"].create(
            [{"name": "Amber Hotels"}, {"name": "Birch Clinic"}, {"name": "Cedar Metals"}])
        cls.viewer = cls._user("viewer", "scidecs_accounting_reports.group_report_user")
        cls.clerk = cls._user("clerk", "base.group_user")
        cls.accountant = cls._user("accountant", "account.group_account_manager")
        # 2025: capital 10,000; sales 3,000 on credit; rent 1,000 paid
        cls._entry("2025-02-01", bank=10000, capital=-10000)
        cls._entry("2025-06-10", debtors=(3000, cls.customer, "2025-07-10"), sales=-3000)
        cls._entry("2025-12-31", rent=1000, bank=-1000)
        # 2026: sales 5,000 and 2,000, material 1,500 on credit, rent 1,200, depreciation 300, interest 50, machine by loan 4,000
        cls.sale1 = cls._entry("2026-01-15", debtors=(5000, cls.customer, "2026-02-14"), sales=-5000)
        cls.sale2 = cls._entry("2026-03-20", debtors=(2000, cls.customer2, "2026-04-19"), sales=-2000)
        cls._entry("2026-02-10", material=1500, creditors=(-1500, cls.vendor, "2026-03-12"))
        cls.rent = cls._entry("2026-03-31", rent=1200, bank=-1200)
        cls._entry("2026-03-31", wear=300, machine=-300)
        cls._entry("2026-04-05", bank=50, interest=-50)
        cls._entry("2026-01-02", machine=4000, loan=-4000)

    @classmethod
    def _company(cls, name, currency="base.USD"):
        currency = cls.env.ref(currency)
        currency.active = True
        company = cls.env["res.company"].create({"name": name, "currency_id": currency.id})
        cls.env.user.company_ids |= company
        return company

    @classmethod
    def _chart(cls, company):
        env = cls.env(context=dict(cls.env.context, allowed_company_ids=[company.id]))
        Account = env["account.account"]
        owner = {"company_ids": [Command.set(company.ids)]} if "company_ids" in Account._fields else {"company_id": company.id}
        accounts = {key: Account.create(dict(owner, code=code, name=name, account_type=kind, reconcile=kind in ("asset_receivable", "liability_payable")))
                    for key, (code, name, kind) in ACCOUNTS.items()}
        journals = env["account.journal"].create([
            {"name": "General", "code": "GEN", "type": "general", "company_id": company.id},
            {"name": "Year End", "code": "YE", "type": "general", "company_id": company.id}])
        return accounts, journals[0], journals[1]

    @classmethod
    def _user(cls, name, *groups):
        return cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": name.title(), "login": "report_%s" % name, "password": "report_%s" % name, "email": "%s@example.com" % name,
            "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
            OWN_GROUPS_FIELD: [Command.set([cls.env.ref(group).id for group in ("base.group_user", *groups)])]})

    @classmethod
    def _entry(cls, day, post=True, journal=None, accounts=None, **amounts):
        """``account=amount``, or ``account=(amount, partner, due date)``; a debit is positive."""
        lines = []
        for key, value in amounts.items():
            amount, partner, due = value if isinstance(value, tuple) else (value, None, None)
            lines.append(Command.create({
                "account_id": (accounts or cls.accounts)[key].id, "debit": max(amount, 0), "credit": max(-amount, 0), "name": "%s %s" % (key, day),
                "partner_id": partner.id if partner else False, "date_maturity": due or day}))
        journal = journal or cls.journal
        move = cls.env["account.move"].with_company(journal.company_id).create({"move_type": "entry", "date": day, "journal_id": journal.id, "line_ids": lines})
        if post:
            move.action_post()
        return move

    def _get(self, report, user=None, **options):
        options = dict({"report": report, "period": "custom", "date_from": "2026-01-01", "date_to": "2026-12-31"}, **options)
        return self.env["acc.report.engine"].with_user(user or self.viewer).get_report(options)

    def _cells(self, data, line_id):
        if line_id in ACCOUNTS:
            line_id = "account-%s" % self.accounts[line_id].id
        return next((line["cells"] for line in data["lines"] if line["id"] == line_id), None)
