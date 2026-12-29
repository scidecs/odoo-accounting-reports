# -*- coding: utf-8 -*-
"""Reports kept at the moment they were handed over, and what changed in the books since."""
import base64
import json
import zlib
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import format_date

from .report_engine import PARTNER_TYPES, RESULT_TYPES

# Up to this many amounts per entry and account are kept, so a later change can be traced to its entry.
TRACE_LIMIT = 100000


def pack(value):
    """Compressed text: a binary field takes other values in each Odoo version."""
    return base64.b64encode(zlib.compress(json.dumps(value).encode(), 6)).decode()


def unpack(text):
    return json.loads(zlib.decompress(base64.b64decode(text)))


class AccReportSaved(models.Model):
    _name = "acc.report.saved"
    _description = "Saved accounting report"
    _order = "id desc"

    name = fields.Char(required=True, readonly=True)
    report = fields.Char(string="Technical Report", readonly=True, required=True)
    title = fields.Char(string="Report", readonly=True)
    subtitle = fields.Char(string="Period", readonly=True)
    note = fields.Char(string="Handed to", readonly=True)
    date_to = fields.Date(readonly=True)
    user_id = fields.Many2one("res.users", string="Saved by", readonly=True, default=lambda self: self.env.user)
    company_id = fields.Many2one("res.company", required=True, readonly=True, default=lambda self: self.env.company, index=True)
    company_ids = fields.Many2many("res.company", string="Companies", readonly=True)
    # The figures are read through ``_load`` only, which checks the companies.
    figures = fields.Text(readonly=True, groups="base.group_system")
    trace = fields.Text(readonly=True, groups="base.group_system")
    traced = fields.Boolean(string="Entries Kept", readonly=True)

    # ------------------------------------------------------------------ keep
    @api.model
    def _trace_domain(self, options):
        """The journal items a report was made from, those of the period beside it included."""
        Engine, report = self.env["acc.report.engine"], options["report"]
        types = {"profit_loss": RESULT_TYPES, "partner_ledger": PARTNER_TYPES, "aged_receivable": ("asset_receivable",),
                 "aged_payable": ("liability_payable",)}.get(report)
        if report == "profit_loss":
            periods = Engine._statement_columns(options)[1]
            domain = Engine._domain(options, types)
            for first, last in periods:  # one period, or the first or the second
                domain = domain + (["|"] if (first, last) != periods[-1] else []) + ["&", ("date", ">=", first), ("date", "<=", last)]
            return domain
        domain = Engine._domain(options, types, None, options["date_to"])
        if report == "balance_sheet":
            domain.append(("account_id.account_type", "!=", "off_balance"))
        return domain

    @api.model
    def _limits(self, options):
        """Days that divide the report into parts. Another day in the same part changes no figure."""
        Engine, report = self.env["acc.report.engine"], options["report"]
        first, last = fields.Date.to_date(options["date_from"]), fields.Date.to_date(options["date_to"])
        if report in ("profit_loss", "balance_sheet"):
            limits = [limit for start, end in Engine._statement_columns(options)[1] for limit in (start, end + timedelta(days=1))]
        elif report.startswith("aged"):
            limits = [last + timedelta(days=1)]
        else:
            limits = [Engine._fiscal_year(first)[0], first, last + timedelta(days=1)]
        return set(limits)

    @api.model
    def _trace(self, options):
        """``{move id: {"account id-partner id-due date": amount}}``, or ``None`` when there is too much to keep.
        Partner and due date are kept where the report depends on them."""
        aged = options["report"].startswith("aged")
        more = ["partner_id"] if aged or options["report"] == "partner_ledger" else []
        groups = self.env["account.move.line"]._read_group(
            self._trace_domain(options), ["move_id", "account_id", *more, *(["date_maturity:day"] if aged else [])], ["balance:sum"], limit=TRACE_LIMIT + 1)
        if len(groups) > TRACE_LIMIT:
            return None
        trace = {}
        for move, account, *rest, balance in groups:
            key = "|".join([str(account.id), *(str(rest[0].id or 0) for _part in more), *(str(rest[-1] or "")[:10] for _part in ([1] if aged else []))])
            trace.setdefault(str(move.id), {})[key] = round(balance or 0.0, 6)
        return trace

    @api.model
    def save_report(self, options, name, note=False):
        """Keep what the person sees now. Returns the id of the copy."""
        Engine = self.env["acc.report.engine"]
        data = Engine.get_report(options)  # checks the role
        name = str(name or "").strip()[:120]
        if not name:
            raise UserError(self.env._("Give the copy a name, for example: March for the bank."))
        clean = data["options"]
        # "This year" must stay the year it was
        clean = dict(clean, period="custom")
        trace = self._trace(clean)
        moves = {}
        if trace:
            for move in self.env["account.move"].browse([int(move_id) for move_id in trace]):
                moves[str(move.id)] = [move.name if move.name not in (False, "/") else "", fields.Date.to_string(move.date)]
        saved = self.sudo().create({
            "name": name, "note": str(note or "").strip()[:120] or False, "report": clean["report"], "title": data["title"],
            "subtitle": data["subtitle"], "date_to": clean["date_to"], "user_id": self.env.uid,
            "company_id": self.env.company.id, "company_ids": [(6, 0, self.env.companies.ids)],
            "figures": pack(dict(data, options=clean)), "trace": pack({"moves": moves, "amounts": trace or {}}), "traced": trace is not None})
        return saved.id

    # ------------------------------------------------------------------ read
    def _load(self):
        """The figures as saved, and the engine set to the same companies."""
        self.env["acc.report.engine"]._check_user()
        saved = self.sudo().exists()
        if len(saved) != 1:
            raise UserError(self.env._("This copy was deleted."))
        if saved.company_ids - self.env.user.company_ids:
            raise AccessError(self.env._("This copy has figures of a company you have no access to."))
        companies = [saved.company_id.id] + [c for c in saved.company_ids.ids if c != saved.company_id.id]
        return unpack(saved.figures), self.with_context(allowed_company_ids=companies), saved

    @api.model
    def get_saved(self, saved_id):
        """A saved copy, as it was."""
        data, _me, saved = self.browse(self._id(saved_id))._load()
        return dict(data, saved={"id": saved.id, "name": saved.name, "note": saved.note or "", "by": saved.user_id.name,
                                 "on": format_date(self.env, saved.create_date)})

    @api.model
    def _id(self, value):
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    @api.model
    def get_changes(self, saved_id):
        """Compare a saved copy with the books of today."""
        before, me, saved = self.browse(self._id(saved_id))._load()
        Engine = me.env["acc.report.engine"]
        options = Engine._options(before["options"])
        now = Engine.get_report(options)
        zero, digits = Engine._zero, me.env.company.currency_id.decimal_places
        text = lambda amount: Engine._as_text(Engine._round(amount), "amount", digits)
        old = {line["id"]: line for line in before["lines"]}
        new = {line["id"]: line for line in now["lines"]}
        shown = [i for i, column in enumerate(now["columns"]) if column["type"] == "amount" and not column.get("worked_out")]
        lines = []
        for line_id in list(new) + [key for key in old if key not in new]:
            line = new.get(line_id) or old[line_id]
            for index in shown:
                then, today = ((side[line_id]["cells"][index] or 0.0) if line_id in side else 0.0 for side in (old, new))
                if not zero(today - then):
                    lines.append({"id": "%s/%s" % (line_id, index), "line": line_id, "name": line["name"], "kind": line["kind"],
                                  "column": now["columns"][index]["name"] if len(shown) > 1 else "",
                                  "then": text(then), "now": text(today), "change": text(today - then)})
        entries = me._changed_entries(saved, options, text) if saved.traced else None
        traced = entries is not None
        entries = entries or []
        return {"lines": lines, "entries": entries[:PAGE_OF_ENTRIES], "more": max(len(entries) - PAGE_OF_ENTRIES, 0), "traced": traced,
                "columns": len(shown) > 1, "aged": options["report"].startswith("aged"), "currency": me.env.company.currency_id.name}

    def _changed_entries(self, saved, options, text):
        """Which entries were added, removed or edited since the copy was made. ``None`` if there are too many to tell."""
        kept, now = unpack(saved.trace), self._trace(options)
        if now is None:
            return None
        then, Engine = kept["amounts"], self.env["acc.report.engine"]
        Move, Account, Partner = self.env["account.move"], self.env["account.account"], self.env["res.partner"]
        there = {str(move.id): move for move in Move.search([("id", "in", [int(m) for m in set(then) | set(now)])])}
        limits = self._limits(options)
        part = lambda day: sum(limit <= fields.Date.to_date(day) for limit in limits)
        day_before = lambda move_id: kept["moves"].get(move_id, ["", ""])[1]
        entries = []
        for move_id in set(then) | set(now):
            old, new, move = then.get(move_id, {}), now.get(move_id, {}), there.get(move_id)
            moved = bool(old and new and move and day_before(move_id) and part(day_before(move_id)) != part(move.date))
            if old == new and not moved:
                continue
            effects = []
            for key in sorted(set(old) | set(new)):
                change = new.get(key, 0.0) - old.get(key, 0.0)
                if Engine._zero(change) and not moved:
                    continue
                account_id, *rest = key.split("|")
                account = Account.browse(int(account_id)).exists()
                name = Engine._account_name(account) if account else self.env._("Deleted account")
                if rest and int(rest[0]):
                    name = "%s, %s" % (Partner.browse(int(rest[0])).exists().display_name or "", name)
                if len(rest) > 1 and rest[1]:
                    name = self.env._("%(name)s, due %(date)s", name=name, date=Engine._as_text(rest[1], "date", 0))
                effects.append({"name": name, "change": text(new.get(key, 0.0) if moved else change)})
            if not effects:
                continue
            name, date = kept["moves"].get(move_id, ["", ""])
            if move:
                name, date = move.name if move.name not in (False, "/") else name, fields.Date.to_string(move.date)
            entries.append({"move_id": move.id if move else False, "name": name or self.env._("Draft"), "date": Engine._as_text(date, "date", 0),
                            "what": self._what_happened(saved, move, old, new, moved, day_before(move_id)), "effects": effects,
                            "by": move.write_uid.name if move else "",
                            "on": format_date(self.env, move.write_date) if move else "", "sort": (date or "", int(move_id))})
        entries.sort(key=lambda entry: entry.pop("sort"))
        return entries

    def _what_happened(self, saved, move, old, new, moved, day_before):
        """One or a few words for a change. Only what can be told for sure."""
        if not move:
            return self.env._("Deleted")
        if not old:
            if move.create_date > saved.create_date:
                return self.env._("Added")
            return self.env._("Posted, or moved into the report")
        if not new:
            if move.state == "cancel":
                return self.env._("Cancelled")
            if move.state == "draft":
                return self.env._("Set to draft")
            if day_before and fields.Date.to_string(move.date) != day_before:
                return self.env._("Date changed")
            return self.env._("Accounts changed")
        return self.env._("Date changed") if moved else self.env._("Changed")

    def action_open(self):
        self.ensure_one()
        return {"type": "ir.actions.client", "tag": "scidecs_accounting_reports.report", "name": self.name,
                "params": {"saved_id": self.id}, "context": {"acc_report_saved_id": self.id}}


PAGE_OF_ENTRIES = 300
