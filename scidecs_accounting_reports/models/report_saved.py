# -*- coding: utf-8 -*-
"""Reports kept at the moment they were handed over, and what changed in the books since."""
import json
import zlib

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .report_engine import PARTNER_TYPES, RESULT_TYPES

# Up to this many amounts per entry and account are kept, so a later change can be traced to its entry.
TRACE_LIMIT = 100000


def pack(value):
    return zlib.compress(json.dumps(value).encode(), 6)


def unpack(raw):
    return json.loads(zlib.decompress(bytes(raw)))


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
    figures = fields.Binary(attachment=False, readonly=True, groups="base.group_system")
    trace = fields.Binary(attachment=False, readonly=True, groups="base.group_system")
    traced = fields.Boolean(string="Entries Kept", readonly=True)

    # ------------------------------------------------------------------ keep
    @api.model
    def _trace_domain(self, options):
        """The journal items a report was made from."""
        Engine, report = self.env["acc.report.engine"], options["report"]
        types = {"profit_loss": RESULT_TYPES, "partner_ledger": PARTNER_TYPES, "aged_receivable": ("asset_receivable",),
                 "aged_payable": ("liability_payable",)}.get(report)
        domain = Engine._domain(options, types, options["date_from"] if report == "profit_loss" else None, options["date_to"])
        if report == "balance_sheet":
            domain.append(("account_id.account_type", "!=", "off_balance"))
        return domain

    @api.model
    def _trace(self, options):
        """``{move id: {"account id": amount}}``, or ``None`` when there is too much to keep."""
        by_partner = options["report"] in ("partner_ledger", "aged_receivable", "aged_payable")
        groups = self.env["account.move.line"]._read_group(
            self._trace_domain(options), ["move_id", "account_id"] + (["partner_id"] if by_partner else []), ["balance:sum"], limit=TRACE_LIMIT + 1)
        if len(groups) > TRACE_LIMIT:
            return None
        trace = {}
        for move, account, *partner, balance in groups:
            key = "%s-%s" % (account.id, partner[0].id or 0) if by_partner else str(account.id)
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
        return unpack(saved.with_context(bin_size=False).figures), self.with_context(allowed_company_ids=companies), saved

    @api.model
    def get_saved(self, saved_id):
        """A saved copy, as it was."""
        data, _me, saved = self.browse(self._id(saved_id))._load()
        return dict(data, saved={"id": saved.id, "name": saved.name, "note": saved.note or "", "by": saved.user_id.name,
                                 "on": fields.Datetime.to_string(saved.create_date)})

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
        # The last amount for ledgers and ageing (closing balance, total), the first for statements
        index = 0 if options["report"] in ("profit_loss", "balance_sheet") else -1
        old = {line["id"]: line for line in before["lines"]}
        new = {line["id"]: line for line in now["lines"]}
        lines = []
        for line_id in list(new) + [key for key in old if key not in new]:
            line = new.get(line_id) or old[line_id]
            then, today = ((side[line_id]["cells"][index] or 0.0) if line_id in side else 0.0 for side in (old, new))
            if not zero(today - then):
                lines.append({"id": line_id, "name": line["name"], "kind": line["kind"], "then": text(then), "now": text(today),
                              "change": text(today - then), "up": today > then})
        entries = me._changed_entries(saved, options, text) if saved.traced else []
        return {"lines": lines, "entries": entries[:PAGE_OF_ENTRIES], "more": max(len(entries) - PAGE_OF_ENTRIES, 0), "traced": saved.traced,
                "currency": me.env.company.currency_id.name}

    def _changed_entries(self, saved, options, text):
        """Which entries were added, removed or edited since the copy was made."""
        kept = unpack(saved.with_context(bin_size=False).trace)
        then, now = kept["amounts"], self._trace(options)
        if now is None:
            return []
        Engine = self.env["acc.report.engine"]
        touched = [move_id for move_id in set(then) | set(now) if then.get(move_id) != now.get(move_id)]
        Move, Account, Partner = self.env["account.move"], self.env["account.account"], self.env["res.partner"]
        there = {move.id: move for move in Move.search([("id", "in", [int(m) for m in touched])])}
        entries = []
        for move_id in touched:
            old, new, move = then.get(move_id, {}), now.get(move_id, {}), there.get(int(move_id))
            effects = []
            for key in sorted(set(old) | set(new)):
                change = new.get(key, 0.0) - old.get(key, 0.0)
                if Engine._zero(change):
                    continue
                account_id, _sep, partner_id = key.partition("-")
                account = Account.browse(int(account_id)).exists()
                name = Engine._account_name(account) if account else self.env._("Deleted account")
                if partner_id and int(partner_id):
                    name = "%s, %s" % (Partner.browse(int(partner_id)).exists().display_name or "", name)
                effects.append({"name": name, "change": text(change)})
            if not effects:
                continue
            name, date = kept["moves"].get(move_id, ["", ""])
            if move:
                name, date = move.name if move.name not in (False, "/") else name, fields.Date.to_string(move.date)
            if not old:
                what = self.env._("Added")
            elif not new:
                what = self.env._("Deleted") if not move else self.env._("Cancelled") if move.state == "cancel" else self.env._(
                    "Set to draft") if move.state == "draft" else self.env._("Moved out of the period")
            else:
                what = self.env._("Changed")
            entries.append({"move_id": move.id if move else False, "name": name or self.env._("Draft"), "date": Engine._as_text(date, "date", 0),
                            "what": what, "effects": effects, "by": move.write_uid.name if move else "",
                            "on": Engine._as_text(fields.Date.to_date(move.write_date), "date", 0) if move else "", "sort": (date or "", int(move_id))})
        entries.sort(key=lambda entry: entry.pop("sort"))
        return entries

    def action_open(self):
        self.ensure_one()
        return {"type": "ir.actions.client", "tag": "scidecs_accounting_reports.report", "name": self.name,
                "params": {"saved_id": self.id}, "context": {"acc_report_saved_id": self.id}}


PAGE_OF_ENTRIES = 300
