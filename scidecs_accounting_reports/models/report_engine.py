# -*- coding: utf-8 -*-
"""All figures come from here. The app only reads journal items, with the rights of the person who looks.

Every report has the same form, so the screen, Excel, PDF and saved copies can't differ:
``{"title", "subtitle", "columns": [...], "lines": [{"id", "name", "level", "kind", "cells": [...]}], "checks": [...]}``
A cell is a number, a text or ``None``; the column says which.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import format_date, formatLang

USER_GROUP = "scidecs_accounting_reports.group_report_user"
REPORTS = ("profit_loss", "balance_sheet", "trial_balance", "general_ledger", "partner_ledger", "aged_receivable", "aged_payable")
PERIODS = ("month", "quarter", "year", "last_month", "last_quarter", "last_year", "custom")
COMPARE = ("none", "previous", "year")
RESULT_TYPES = ("income", "income_other", "expense", "expense_other", "expense_depreciation", "expense_direct_cost")
PARTNER_TYPES = ("asset_receivable", "liability_payable")
AGES = ((30, "1 - 30"), (60, "31 - 60"), (90, "61 - 90"), (120, "91 - 120"))
PAGE = 200
EXPORT_LIMIT = 20000


class AccReportEngine(models.AbstractModel):
    _name = "acc.report.engine"
    _description = "Accounting Reports: figures"

    # ------------------------------------------------------------------ rights and options
    @api.model
    def _check_user(self):
        if not self.env.user.has_group(USER_GROUP):
            raise AccessError(self.env._("Ask an administrator for the role Accounting Reports: View."))

    @api.model
    def _titles(self):
        return {
            "profit_loss": self.env._("Profit and Loss"), "balance_sheet": self.env._("Balance Sheet"),
            "trial_balance": self.env._("Trial Balance"), "general_ledger": self.env._("General Ledger"),
            "partner_ledger": self.env._("Partner Ledger"), "aged_receivable": self.env._("Aged Receivable"),
            "aged_payable": self.env._("Aged Payable"),
        }

    @api.model
    def _options(self, options):
        """Clean options, whatever the browser or an API client sent."""
        given = options if isinstance(options, dict) else {}
        report = given.get("report")
        if report not in REPORTS:
            raise UserError(self.env._("This report does not exist."))
        period = given.get("period") if given.get("period") in PERIODS else "year"
        today = fields.Date.context_today(self)
        date_from, date_to = self._period_dates(period, today)
        if period == "custom":
            try:
                date_from = fields.Date.to_date(given.get("date_from") or None) or date_from
                date_to = fields.Date.to_date(given.get("date_to") or None) or date_to
            except (TypeError, ValueError) as err:
                raise UserError(self.env._("This is not a date.")) from err
        if report in ("balance_sheet", "aged_receivable", "aged_payable"):
            date_from = self._fiscal_year(date_to)[0]
        if date_from > date_to:
            raise UserError(self.env._("The first day can't be after the last day."))
        journals = [j for j in given.get("journal_ids") or [] if isinstance(j, int) and not isinstance(j, bool)]
        partner = given.get("partner_id")
        return {
            "report": report, "period": period, "date_from": fields.Date.to_string(date_from), "date_to": fields.Date.to_string(date_to),
            "compare": given.get("compare") if given.get("compare") in COMPARE and report in ("profit_loss", "balance_sheet") else "none",
            "draft": bool(given.get("draft")), "journal_ids": journals,
            "partner_id": partner if isinstance(partner, int) and not isinstance(partner, bool) and report in (
                "partner_ledger", "aged_receivable", "aged_payable") else False,
        }

    @api.model
    def _fiscal_year(self, day):
        year = self.env.company.compute_fiscalyear_dates(day)
        return fields.Date.to_date(year["date_from"]), fields.Date.to_date(year["date_to"])

    @api.model
    def _period_dates(self, period, today):
        month = today.replace(day=1)
        quarter = month - relativedelta(months=(month.month - 1) % 3)
        if period == "month":
            return month, month + relativedelta(months=1, days=-1)
        if period == "last_month":
            return month - relativedelta(months=1), month - timedelta(days=1)
        if period == "quarter":
            return quarter, quarter + relativedelta(months=3, days=-1)
        if period == "last_quarter":
            return quarter - relativedelta(months=3), quarter - timedelta(days=1)
        start, end = self._fiscal_year(today)
        if period == "last_year":
            return self._fiscal_year(start - timedelta(days=1))
        return start, end

    @api.model
    def _earlier(self, date_from, date_to, compare):
        """The period to compare with. Whole months stay whole months."""
        after = date_to + timedelta(days=1)
        if compare == "year":
            return date_from - relativedelta(years=1), after - relativedelta(years=1) - timedelta(days=1)
        if date_from.day == 1 and after.day == 1:
            months = (after.year - date_from.year) * 12 + after.month - date_from.month
            return date_from - relativedelta(months=months), date_from - timedelta(days=1)
        return date_from - (after - date_from), date_from - timedelta(days=1)

    @api.model
    def _companies(self):
        """The ticked companies. Amounts in different currencies can't be added up."""
        companies = self.env.companies
        if len(companies.currency_id) > 1:
            raise UserError(self.env._(
                "The ticked companies use different currencies: %s. Choose companies with the same currency in the company menu.",
                ", ".join(companies.currency_id.mapped("name"))))
        if len({(company.fiscalyear_last_month, company.fiscalyear_last_day) for company in companies}) > 1:
            raise UserError(self.env._(
                "The fiscal years of the ticked companies end on different days, so their results can't be added up. Choose one of them in the company menu."))
        return companies

    # ------------------------------------------------------------------ journal items
    @api.model
    def _domain(self, options, types=None, date_from=None, date_to=None):
        domain = [("company_id", "in", self._companies().ids), ("account_id", "!=", False),
                  ("parent_state", "in", ("posted", "draft") if options["draft"] else ("posted",))]
        if types:
            domain.append(("account_id.account_type", "in", list(types)))
        if date_from:
            domain.append(("date", ">=", date_from))
        if date_to:
            domain.append(("date", "<=", date_to))
        if options["journal_ids"]:
            domain.append(("journal_id", "in", options["journal_ids"]))
        if options["partner_id"]:
            domain.append(("partner_id", "=", options["partner_id"]))
        return domain

    @api.model
    def _sums(self, domain, by="account_id"):
        """``{record: (debit, credit, balance)}``"""
        return {record: (debit or 0.0, credit or 0.0, balance or 0.0) for record, debit, credit, balance in
                self.env["account.move.line"]._read_group(domain, [by], ["debit:sum", "credit:sum", "balance:sum"])}

    @api.model
    def _account_name(self, account):
        """Code and name. The code can differ by company from Odoo 18, and be empty in the current one."""
        code = account.code
        if not code and "company_ids" in account._fields:
            company = (account.company_ids & self.env.companies)[:1] or account.sudo().company_ids[:1]
            code = account.with_company(company).code
        return ("%s %s" % (code or "", account.name or "")).strip()

    @api.model
    def _by_code(self, accounts):
        return sorted(accounts, key=lambda account: (self._account_name(account), account.id))

    @api.model
    def _zero(self, amount):
        return self.env.company.currency_id.is_zero(amount or 0.0)

    @api.model
    def _round(self, amount):
        return self.env.company.currency_id.round(amount or 0.0) + 0.0  # never "-0.00"

    # ------------------------------------------------------------------ the public methods
    @api.model
    def get_report(self, options):
        self._check_user()
        options = self._options(options)
        data = getattr(self, "_build_%s" % options["report"])(options)
        data.update(options=options, title=self._titles()[options["report"]], subtitle=self._subtitle(options),
                    checks=data.get("checks", []) + self._checks(options), currency=self.env.company.currency_id.name,
                    companies=", ".join(self._companies().mapped("name")))
        return self._with_text(data)

    @api.model
    def _with_text(self, data):
        """Add each cell as text in the user's language, for the screen and the PDF."""
        digits = self.env.company.currency_id.decimal_places
        for line in data["lines"]:
            line["text"] = [self._as_text(value, column["type"], digits) for value, column in zip(line["cells"], data["columns"])]
            if line["kind"] in ("account", "entry"):  # a page full of 0.00 is hard to read
                line["text"] = ["-" if value == 0 and column["type"] == "amount" else text
                                for value, text, column in zip(line["cells"], line["text"], data["columns"])]
        return data

    @api.model
    def _as_text(self, value, kind, digits):
        if value is None or value is False:
            return ""
        if kind == "amount":
            return formatLang(self.env, value, digits=digits)
        if kind == "percent":
            return "%s %%" % formatLang(self.env, value, digits=1)
        if kind == "date":
            return format_date(self.env, value)
        return str(value)

    @api.model
    def _subtitle(self, options):
        date_from, date_to = format_date(self.env, options["date_from"]), format_date(self.env, options["date_to"])
        if options["report"] in ("balance_sheet", "aged_receivable", "aged_payable"):
            text = self.env._("As of %s", date_to)
        else:
            text = self.env._("%(first)s to %(last)s", first=date_from, last=date_to)
        text += ", " + (self.env._("with drafts") if options["draft"] else self.env._("posted entries only"))
        if options["journal_ids"]:
            journals = self.env["account.journal"].search([("id", "in", options["journal_ids"])])
            text += ", " + self.env._("journals: %s", ", ".join(journals.mapped("name")))
        if options["partner_id"]:
            text += ", " + self.env["res.partner"].browse(options["partner_id"]).display_name
        return text

    @api.model
    def get_filters(self):
        """Choices for the bar above a report."""
        self._check_user()
        journals = self.env["account.journal"].search([("company_id", "parent_of", self.env.companies.ids)])  # a branch uses its parent's
        return {"journals": [{"id": journal.id, "name": journal.name} for journal in journals],
                "titles": self._titles(), "manager": self.env.user.has_group("account.group_account_manager")}

    # ------------------------------------------------------------------ statements
    @api.model
    def _statement_columns(self, options):
        """Columns, and the periods behind the amounts."""
        date_from, date_to = fields.Date.to_date(options["date_from"]), fields.Date.to_date(options["date_to"])
        periods = [(date_from, date_to)]
        if options["compare"] != "none":
            earlier = self._earlier(date_from, date_to, options["compare"])
            if options["report"] == "balance_sheet":
                earlier = (self._fiscal_year(earlier[1])[0], earlier[1])
            periods.append(earlier)
        point = options["report"] == "balance_sheet"
        label = lambda first, last: format_date(self.env, last) if point else "%s - %s" % (format_date(self.env, first), format_date(self.env, last))
        columns = [{"name": label(*period), "type": "amount"} for period in periods]
        if len(periods) > 1:
            columns += [{"name": self.env._("Change"), "type": "amount", "worked_out": True},
                        {"name": self.env._("Change %"), "type": "percent", "worked_out": True}]
        return columns, periods

    @api.model
    def _statement_cells(self, amounts):
        """Amounts per period, then the change. No percentage from zero, and none that crosses zero."""
        amounts = [self._round(amount) for amount in amounts]
        if len(amounts) == 1:
            return amounts
        now, before = amounts
        change = self._round(now - before)
        return amounts + [change, None if self._zero(before) or now * before < 0 else round(change / abs(before) * 100, 1)]

    @api.model
    def _statement(self, options, blocks, sums):
        """Lines for ``blocks``: ``(id, name, account types, sign)`` adds accounts, ``(id, name, ids, None)`` a total
        of earlier blocks, each id with ``-`` in front when it is taken off."""
        lines, totals, count = [], {}, len(sums)
        for block_id, name, what, sign in blocks:
            if sign is None:
                total = [sum((-1 if part[0] == "-" else 1) * totals[part.lstrip("-")][i] for part in what) for i in range(count)]
                totals[block_id] = total
                lines.append({"id": block_id, "name": name, "level": 0, "kind": "total", "cells": self._statement_cells(total)})
                continue
            accounts = {account for period in sums for account in period if account.account_type in what}
            inner = []
            for account in self._by_code(accounts):
                amounts = [sign * period.get(account, (0, 0, 0))[2] for period in sums]
                if not all(self._zero(amount) for amount in amounts):
                    inner.append({"id": "account-%s" % account.id, "name": self._account_name(account), "level": 2, "kind": "account",
                                  "parent": block_id, "cells": self._statement_cells(amounts), "go": True})
            totals[block_id] = [sum(sign * values[2] for account, values in period.items() if account.account_type in what) for period in sums]
            lines.append({"id": block_id, "name": name, "level": 1, "kind": "section", "cells": self._statement_cells(totals[block_id]),
                          "fold": bool(inner)})
            lines += inner
        return lines, totals

    @api.model
    def _build_profit_loss(self, options):
        columns, periods = self._statement_columns(options)
        sums = [self._sums(self._domain(options, RESULT_TYPES, *period)) for period in periods]
        lines, _totals = self._statement(options, [
            ("income", self.env._("Income"), ("income",), -1),
            ("direct", self.env._("Cost of Revenue"), ("expense_direct_cost",), 1),
            ("gross", self.env._("Gross Profit"), ("income", "-direct"), None),
            ("expense", self.env._("Expenses"), ("expense",), 1),
            ("depreciation", self.env._("Depreciation"), ("expense_depreciation",), 1),
            ("operating", self.env._("Operating Profit"), ("gross", "-expense", "-depreciation"), None),
            ("other_income", self.env._("Other Income"), ("income_other",), -1),
            ("other_expense", self.env._("Other Expenses"), ("expense_other",), 1),
            ("net", self.env._("Net Profit"), ("operating", "other_income", "-other_expense"), None),
        ], sums)
        return {"columns": columns, "lines": lines}

    @api.model
    def _build_balance_sheet(self, options):
        columns, periods = self._statement_columns(options)
        balance_types = [key for key, _label in self.env["account.account"]._fields["account_type"]._description_selection(self.env)
                         if key not in RESULT_TYPES and key != "off_balance"]
        sums = [self._sums(self._domain(options, balance_types, None, last)) for _first, last in periods]
        result = lambda first, last: -sum(values[2] for values in self._sums(self._domain(options, RESULT_TYPES, first, last)).values())
        this_year = [result(first, last) for first, last in periods]
        years_before = [result(None, first - timedelta(days=1)) for first, _last in periods]
        blocks = [
            ("cash", self.env._("Bank and Cash"), ("asset_cash",), 1), ("receivable", self.env._("Receivables"), ("asset_receivable",), 1),
            ("current", self.env._("Other Current Assets"), ("asset_current", "asset_prepayments"), 1),
            ("fixed", self.env._("Fixed Assets"), ("asset_fixed",), 1), ("long", self.env._("Other Non-current Assets"), ("asset_non_current",), 1),
            ("assets", self.env._("Total Assets"), ("cash", "receivable", "current", "fixed", "long"), None),
            ("payable", self.env._("Payables"), ("liability_payable",), -1), ("card", self.env._("Credit Cards"), ("liability_credit_card",), -1),
            ("debt", self.env._("Other Current Liabilities"), ("liability_current",), -1),
            ("loans", self.env._("Non-current Liabilities"), ("liability_non_current",), -1),
            ("liabilities", self.env._("Total Liabilities"), ("payable", "card", "debt", "loans"), None),
            ("capital", self.env._("Equity Accounts"), tuple(t for t in balance_types if t.startswith("equity")), -1),
        ]
        lines, totals = self._statement(options, blocks, sums)
        for line_id, name, amounts in (("years_before", self.env._("Results of Earlier Years, Not Closed"), years_before),
                                       ("this_year", self.env._("Result of This Year"), this_year)):
            totals[line_id] = amounts
            lines.append({"id": line_id, "name": name, "level": 1, "kind": "section", "cells": self._statement_cells(amounts), "fold": False})
        equity = [sum(totals[key][i] for key in ("capital", "years_before", "this_year")) for i in range(len(periods))]
        both = [equity[i] + totals["liabilities"][i] for i in range(len(periods))]
        lines.append({"id": "equity", "name": self.env._("Total Equity"), "level": 0, "kind": "total", "cells": self._statement_cells(equity)})
        lines.append({"id": "both", "name": self.env._("Total Liabilities and Equity"), "level": 0, "kind": "total", "cells": self._statement_cells(both)})
        checks = []
        for (_first, last), assets, other in zip(periods, totals["assets"], both):
            if not self._zero(assets - other):
                checks.append({"level": "danger", "text": self.env._(
                    "The balance sheet of %(date)s does not balance. The difference is %(amount)s. Drafts that are not complete, or an off-balance account in a normal entry, can cause this.",
                    date=format_date(self.env, last), amount=self._as_text(self._round(assets - other), "amount", self.env.company.currency_id.decimal_places))})
        return {"columns": columns, "lines": lines, "checks": checks}

    # ------------------------------------------------------------------ balances and ledgers
    @api.model
    def _ledger_columns(self):
        return [{"name": name, "type": "amount"} for name in (
            self.env._("Opening"), self.env._("Debit"), self.env._("Credit"), self.env._("Closing"))]

    @api.model
    def _opening(self, options):
        """Balances before the first day. Income and expenses start at zero each fiscal year; what earlier
        years made is one amount, so debit and credit still match."""
        first = fields.Date.to_date(options["date_from"])
        year = self._fiscal_year(first)[0]
        before = first - timedelta(days=1)
        balance = [("account_id.account_type", "not in", list(RESULT_TYPES))]
        opening = {account: values[2] for account, values in self._sums(self._domain(options, None, None, before) + balance).items()}
        if year <= before:
            opening.update({account: values[2] for account, values in self._sums(self._domain(options, RESULT_TYPES, year, before)).items()})
        earlier = sum(values[2] for values in self._sums(self._domain(options, RESULT_TYPES, None, year - timedelta(days=1))).values())
        return opening, earlier

    @api.model
    def _build_trial_balance(self, options, ledger=False):
        opening, earlier = self._opening(options)
        moves = self._sums(self._domain(options, None, options["date_from"], options["date_to"]))
        lines, total = [], [0.0] * 4
        for account in self._by_code(set(opening) | set(moves)):
            debit, credit, balance = moves.get(account, (0.0, 0.0, 0.0))
            start = opening.get(account, 0.0)
            cells = [start, debit, credit, start + balance]
            if all(self._zero(cell) for cell in cells):
                continue
            total = [a + b for a, b in zip(total, cells)]
            lines.append({"id": "account-%s" % account.id, "name": self._account_name(account), "level": 1, "kind": "account",
                          "cells": [self._round(cell) for cell in cells], "go": True, "entries": ledger})
        if not self._zero(earlier):
            total = [total[0] + earlier, total[1], total[2], total[3] + earlier]
            lines.append({"id": "earlier", "name": self.env._("Results of Earlier Years, Not Closed"), "level": 1, "kind": "account",
                          "cells": [self._round(earlier), 0.0, 0.0, self._round(earlier)]})
        lines.append({"id": "total", "name": self.env._("Total"), "level": 0, "kind": "total", "cells": [self._round(cell) for cell in total]})
        checks = []
        if not self._zero(total[1] - total[2]) or not self._zero(total[3]):
            checks.append({"level": "danger", "text": self.env._(
                "Debit and credit differ by %s. Look for an entry that is not complete.",
                self._as_text(self._round(total[1] - total[2] or total[3]), "amount", self.env.company.currency_id.decimal_places))})
        return {"columns": self._ledger_columns(), "lines": lines, "checks": checks}

    @api.model
    def _build_general_ledger(self, options):
        return self._build_trial_balance(options, ledger=True)

    @api.model
    def _build_partner_ledger(self, options):
        first = fields.Date.to_date(options["date_from"])
        opening = self._sums(self._domain(options, PARTNER_TYPES, None, first - timedelta(days=1)), "partner_id")
        moves = self._sums(self._domain(options, PARTNER_TYPES, options["date_from"], options["date_to"]), "partner_id")
        lines, total = [], [0.0] * 4
        for partner in self._by_name(set(opening) | set(moves)):
            debit, credit, balance = moves.get(partner, (0.0, 0.0, 0.0))
            start = opening.get(partner, (0, 0, 0.0))[2]
            cells = [start, debit, credit, start + balance]
            if all(self._zero(cell) for cell in cells):
                continue
            total = [a + b for a, b in zip(total, cells)]
            lines.append(self._partner_line(partner, cells))
        lines.append({"id": "total", "name": self.env._("Total"), "level": 0, "kind": "total", "cells": [self._round(cell) for cell in total]})
        return {"columns": self._ledger_columns(), "lines": lines}

    @api.model
    def _by_name(self, partners):
        return sorted(partners, key=lambda partner: (not partner, (partner.display_name or "").lower(), partner.id))

    @api.model
    def _partner_line(self, partner, cells):
        return {"id": "partner-%s" % (partner.id or 0), "name": partner.display_name if partner else self.env._("Without a partner"),
                "level": 1, "kind": "account", "cells": [self._round(cell) for cell in cells], "go": True, "entries": True}

    # ------------------------------------------------------------------ ageing
    @api.model
    def _open_items(self, options, partner=None):
        """``[(journal item, amount still open on the day, days late)]``. What was matched after that day, or with an
        entry that is not counted, is added back. From Odoo 19 a payment set to draft stays matched."""
        payable = options["report"] == "aged_payable"
        day = fields.Date.to_date(options["date_to"])
        Partial = self.env["account.partial.reconcile"]
        domain = self._domain(options, ("liability_payable" if payable else "asset_receivable",), None, day)
        if partner is not None:
            domain.append(("partner_id", "=", partner or False))
        states = ("posted", "draft") if options["draft"] else ("posted",)
        items = self.env["account.move.line"].search(domain + [
            "|", "|", "|", "|", ("reconciled", "=", False), ("matched_debit_ids.max_date", ">", day), ("matched_credit_ids.max_date", ">", day),
            ("matched_debit_ids.debit_move_id.parent_state", "not in", states), ("matched_credit_ids.credit_move_id.parent_state", "not in", states)],
            order="date, id")
        later = {}
        for field, other, sign in (("debit_move_id", "credit_move_id", 1), ("credit_move_id", "debit_move_id", -1)):
            for item, amount in Partial._read_group([
                    (field, "in", items.ids), "|", ("max_date", ">", day), (other + ".parent_state", "not in", states)], [field], ["amount:sum"]):
                later[item.id] = later.get(item.id, 0.0) + sign * (amount or 0.0)
        found = []
        for item in items:
            amount = item.amount_residual + later.get(item.id, 0.0)
            if not self._zero(amount):
                found.append((item, -amount if payable else amount, (day - (item.date_maturity or item.date)).days))
        return found

    @api.model
    def _age_index(self, late):
        return 0 if late <= 0 else next((i for i, (days, _label) in enumerate(AGES, 1) if late <= days), len(AGES) + 1)

    @api.model
    def _age_cells(self, items):
        cells = [0.0] * (len(AGES) + 3)
        for _item, amount, late in items:
            cells[self._age_index(late)] += amount
            cells[-1] += amount
        return [self._round(cell) for cell in cells]

    @api.model
    def _build_aged(self, options):
        columns = [{"name": name, "type": "amount"} for name in (
            self.env._("Not Due"), *[label for _days, label in AGES], self.env._("Older"), self.env._("Total"))]
        by_partner = {}
        for entry in self._open_items(options):
            by_partner.setdefault(entry[0].partner_id, []).append(entry)
        lines, everything = [], []
        for partner in self._by_name(by_partner):
            lines.append(self._partner_line(partner, self._age_cells(by_partner[partner])))
            everything += by_partner[partner]
        lines.append({"id": "total", "name": self.env._("Total"), "level": 0, "kind": "total", "cells": self._age_cells(everything)})
        return {"columns": columns, "lines": lines}

    @api.model
    def _build_aged_receivable(self, options):
        return self._build_aged(options)

    @api.model
    def _build_aged_payable(self, options):
        return self._build_aged(options)

    # ------------------------------------------------------------------ entries below a line
    @api.model
    def _line_target(self, line_id):
        """``account-12`` or ``partner-7`` as a pair; anything else is refused."""
        kind, _sep, number = str(line_id or "").partition("-")
        if kind not in ("account", "partner") or not number.isdigit():
            raise UserError(self.env._("This line has no entries."))
        return kind, int(number)

    @api.model
    def get_entries(self, options, line_id, offset=0):
        """Journal items under an account or a partner, one page at a time."""
        self._check_user()
        options = self._options(options)
        offset = offset if isinstance(offset, int) and offset > 0 else 0
        lines, more = self._entries(options, line_id, offset, PAGE)
        columns = self._ledger_columns() if not options["report"].startswith("aged") else [{"type": "amount"}] * (len(AGES) + 3)
        return dict(self._with_text({"columns": columns, "lines": lines}), more=more)

    @api.model
    def _entries(self, options, line_id, offset, limit, opening=None, open_items=None):
        kind, record_id = self._line_target(line_id)
        if options["report"].startswith("aged"):
            if kind != "partner":
                raise UserError(self.env._("This line has no entries."))
            items = self._open_items(options, record_id) if open_items is None else open_items
            page = items[offset:offset + limit]
            return [self._entry_line(line_id, item, self._age_cells([(item, amount, late)])) for item, amount, late in page], len(items) > offset + limit
        if options["report"] not in ("general_ledger", "partner_ledger"):
            raise UserError(self.env._("This line has no entries."))
        own = [("%s_id" % kind, "=", record_id or False)]
        types = PARTNER_TYPES if options["report"] == "partner_ledger" else None
        Item = self.env["account.move.line"]
        domain = self._domain(options, types, options["date_from"], options["date_to"]) + own
        items = Item.search(domain, order="date, id", offset=offset, limit=limit + 1)
        if opening is None:
            first, last = self._column_dates(options, kind, record_id, 0)
            opening = Item._read_group(self._domain(options, types, first, last) + own, [], ["balance:sum"])[0][0] or 0.0
        running = opening
        if offset:
            rows_before = Item._search(domain, order="date, id", limit=offset)
            running += Item._read_group([("id", "in", rows_before)], [], ["balance:sum"])[0][0] or 0.0
        lines = []
        for item in items[:limit]:
            running += item.balance
            lines.append(self._entry_line(line_id, item, [None, self._round(item.debit), self._round(item.credit), self._round(running)]))
        return lines, len(items) > limit

    @api.model
    def _entry_line(self, parent, item, cells):
        kind = self._line_target(parent)[0]
        other = item.partner_id.display_name if kind == "account" else self._account_name(item.account_id)
        parts = [format_date(self.env, item.date), item.move_id.name if item.move_id.name not in (False, "/") else self.env._("Draft"),
                 other, item.name if item.name != item.move_id.name else False]
        return {"id": "item-%s" % item.id, "name": "  ".join(part for part in parts if part), "level": 3, "kind": "entry", "parent": parent,
                "cells": cells, "move_id": item.move_id.id}

    @api.model
    def _column_dates(self, options, kind, record_id, column):
        """First and last day of the entries behind one amount. ``None`` is the beginning of the books."""
        if options["report"] in ("profit_loss", "balance_sheet"):
            periods = self._statement_columns(options)[1]
            if not 0 <= column < len(periods):
                raise UserError(self.env._("This figure has no entries of its own."))
            first, last = periods[column]
            return (None if options["report"] == "balance_sheet" else first), last
        first, last = fields.Date.to_date(options["date_from"]), fields.Date.to_date(options["date_to"])
        beginning = None
        if kind == "account" and self.env["account.account"].browse(record_id).exists().account_type in RESULT_TYPES:
            beginning = self._fiscal_year(first)[0]  # results start at zero each year
        return {0: (beginning, first - timedelta(days=1)), 3: (beginning, last)}.get(column, (first, last))

    @api.model
    def open_items(self, options, line_id, column=0):
        """The journal items behind one amount, as a normal Odoo list."""
        self._check_user()
        options = self._options(options)
        kind, record_id = self._line_target(line_id)
        column = column if isinstance(column, int) and not isinstance(column, bool) else 0
        name = self.env._("Journal Items")
        if options["report"].startswith("aged"):
            domain = [("id", "in", [item.id for item, _amount, late in self._open_items(options, record_id)
                                    if column == len(AGES) + 2 or self._age_index(late) == column])]
        else:
            types = PARTNER_TYPES if options["report"] == "partner_ledger" else None
            domain = self._domain(options, types, *self._column_dates(options, kind, record_id, column))
            domain.append(("%s_id" % kind, "=", record_id or False))
            if options["report"] not in ("profit_loss", "balance_sheet") and column in (1, 2):
                domain.append(("debit" if column == 1 else "credit", "!=", 0))
        return self._items_action(name, domain)

    @api.model
    def _items_action(self, name, domain):
        ref = lambda key: self.env["ir.model.data"]._xmlid_to_res_id("scidecs_accounting_reports.%s" % key)
        view = ref("view_report_items_list")
        return {"type": "ir.actions.act_window", "name": name, "res_model": "account.move.line", "view_mode": "list", "views": [(view, "list")],
                "search_view_id": [ref("view_report_items_search")], "domain": domain, "context": {"create": False}, "target": "current"}

    @api.model
    def open_entry(self, move_id):
        """One entry. Odoo's form shows the debit and credit lines only to its accounting roles; others get them as a list."""
        self._check_user()
        move = self.env["account.move"].browse(move_id if isinstance(move_id, int) and not isinstance(move_id, bool) else 0).exists()
        if not move:
            raise UserError(self.env._("This entry was deleted."))
        if self.env.user.has_group("account.group_account_readonly"):
            return {"type": "ir.actions.act_window", "res_model": "account.move", "res_id": move.id, "view_mode": "form",
                    "views": [(False, "form")], "target": "current"}
        return self._items_action(move.name if move.name not in (False, "/") else self.env._("Draft"), [("move_id", "=", move.id)])

    # ------------------------------------------------------------------ is there anything to know before using this?
    @api.model
    def _checks(self, options):
        Item, checks = self.env["account.move.line"], []
        whole = options["report"] in ("balance_sheet", "aged_receivable", "aged_payable")
        first = None if whole else options["date_from"]
        if not options["draft"]:
            domain = [("company_id", "in", self._companies().ids), ("state", "=", "draft"), ("date", "<=", options["date_to"])]
            if first:
                domain.append(("date", ">=", first))
            if options["journal_ids"]:
                domain.append(("journal_id", "in", options["journal_ids"]))
            drafts = self.env["account.move"].search_count(domain)
            if drafts:
                checks.append({"level": "warning", "go": "drafts", "text": self.env._(
                    "%s entries are still drafts and are not counted.", drafts) if drafts > 1 else self.env._(
                    "1 entry is still a draft and is not counted.")})
        if options["report"] in ("balance_sheet", "trial_balance", "general_ledger"):
            suspense = self.env["account.journal"].search([("company_id", "parent_of", self._companies().ids)]).suspense_account_id
            open_accounts = [account for account, values in self._sums(
                self._domain(options, None, None, options["date_to"]) + [("account_id", "in", suspense.ids)]).items() if not self._zero(values[2])]
            if open_accounts:
                checks.append({"level": "warning", "text": self.env._(
                    "Bank lines are not matched yet. They wait on: %s.", ", ".join(self._account_name(a) for a in self._by_code(open_accounts)))})
        if options["report"] in ("partner_ledger", "aged_receivable", "aged_payable") and not options["partner_id"]:
            types = {"aged_receivable": ("asset_receivable",), "aged_payable": ("liability_payable",)}.get(options["report"], PARTNER_TYPES)
            missing = Item.search_count(self._domain(options, types, first, options["date_to"]) + [("partner_id", "=", False)])
            if missing:
                checks.append({"level": "info", "text": self.env._("%s journal items have no partner. They are in the last line.", missing)})
        return checks

    @api.model
    def open_drafts(self, options):
        self._check_user()
        options = self._options(options)
        domain = [("company_id", "in", self._companies().ids), ("state", "=", "draft"), ("date", "<=", options["date_to"])]
        if options["report"] not in ("balance_sheet", "aged_receivable", "aged_payable"):
            domain.append(("date", ">=", options["date_from"]))
        if options["journal_ids"]:
            domain.append(("journal_id", "in", options["journal_ids"]))
        return {"type": "ir.actions.act_window", "name": self.env._("Drafts"), "res_model": "account.move", "view_mode": "list,form",
                "views": [(False, "list"), (False, "form")], "domain": domain, "target": "current"}
