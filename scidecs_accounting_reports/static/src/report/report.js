/** @odoo-module **/
// Written for OWL 2 (Odoo 17 to 19) and OWL 3 (Odoo 20): plain hooks, no static props on OWL 3, "this." in templates.
import * as owl from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { downloadFile } from "@web/core/network/download";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";

const ENGINE = "acc.report.engine";
const SAVED = "acc.report.saved";
const MIME = {
    xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    pdf: "application/pdf",
};
const COMPARABLE = ["profit_loss", "balance_sheet"];
const POINT = ["balance_sheet", "aged_receivable", "aged_payable"];
const LEDGERS = ["general_ledger", "partner_ledger", "aged_receivable", "aged_payable"];

export class AccountingReport extends owl.Component {
    static template = "scidecs_accounting_reports.Report";

    setup() {
        if (owl.useProps) {
            this.props = owl.useProps(); // Owl 3 (Odoo 20)
        }
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");
        const action = this.props.action;
        const params = action.params || {};
        const context = action.context || {};
        this.savedId = params.saved_id || context.acc_report_saved_id || false;
        this.state = (owl.proxy || owl.useState)({
            data: false,
            filters: { journals: [], titles: {} },
            options: { report: params.report || "profit_loss", period: "year", compare: "none", draft: false, journal_ids: [] },
            closed: {},
            open: {},
            busy: false,
            error: "",
            tab: "report",
            changes: false,
            saving: false,
            saveName: "",
            saveNote: "",
            withEntries: false,
        });
        this.turn = 0;
        useSetupAction({ getLocalState: () => ({ options: this.plainOptions }) });
        // Coming back from a list of journal items: show what was there
        const before = this.props.state && this.props.state.options;
        if (before && !this.savedId) {
            this.state.options = { ...before };
        }
        owl.onWillStart(async () => {
            this.state.filters = await this.orm.call(ENGINE, "get_filters", []);
            await this.load();
        });
    }

    // ------------------------------------------------------------- loading
    async load() {
        const turn = ++this.turn;
        this.state.busy = true;
        this.state.error = "";
        try {
            const data = this.savedId
                ? await this.orm.call(SAVED, "get_saved", [this.savedId])
                : await this.orm.call(ENGINE, "get_report", [this.plainOptions]);
            if (turn === this.turn) {
                this.state.data = data;
                this.state.open = {};
                Object.assign(this.state.options, data.options);
            }
        } catch (error) {
            if (turn !== this.turn) {
                return;
            }
            const message = error && error.data && error.data.message;
            if (!message) {
                throw error;
            }
            this.state.data = false;
            this.state.error = message;
        } finally {
            if (turn === this.turn) {
                this.state.busy = false;
            }
        }
    }

    get plainOptions() {
        const options = this.state.options;
        return { ...options, journal_ids: [...options.journal_ids] };
    }

    set(name, value) {
        this.state.options[name] = value;
        return this.load();
    }

    setDate(name, ev) {
        if (!ev.target.value) {
            return;
        }
        this.state.options.period = "custom";
        return this.set(name, ev.target.value);
    }

    toggleJournal(id) {
        const chosen = this.state.options.journal_ids;
        return this.set("journal_ids", chosen.includes(id) ? chosen.filter((other) => other !== id) : [...chosen, id]);
    }

    // ------------------------------------------------------------- what the template asks
    get report() {
        return this.state.options.report;
    }
    get isSaved() {
        return Boolean(this.savedId);
    }
    get comparable() {
        return COMPARABLE.includes(this.report);
    }
    get onePoint() {
        return POINT.includes(this.report);
    }
    get hasEntries() {
        return LEDGERS.includes(this.report) && !this.isSaved;
    }
    get periods() {
        return [
            ["month", _t("This month")],
            ["quarter", _t("This quarter")],
            ["year", _t("This fiscal year")],
            ["last_month", _t("Last month")],
            ["last_quarter", _t("Last quarter")],
            ["last_year", _t("Last fiscal year")],
            ["custom", _t("Own dates")],
        ];
    }
    get journalLabel() {
        const count = this.state.options.journal_ids.length;
        return count ? _t("Journals: %s", count) : _t("All journals");
    }
    get savedText() {
        const saved = this.state.data.saved;
        const by = _t("Saved by %(name)s on %(date)s", { name: saved.by, date: saved.on });
        return saved.note ? `${by}. ${_t("Handed to: %s", saved.note)}` : by;
    }

    get lines() {
        const lines = [];
        for (const line of this.state.data.lines) {
            if (line.parent && this.state.closed[line.parent]) {
                continue;
            }
            lines.push(line);
            const inner = this.state.open[line.id];
            if (inner) {
                lines.push(...inner.lines);
                if (inner.more) {
                    lines.push({ id: `more-${line.id}`, more: line, name: _t("Show more entries"), level: 3, kind: "more", text: line.text.map(() => "") });
                }
            }
        }
        return lines;
    }

    isOpen(line) {
        return line.fold ? !this.state.closed[line.id] : Boolean(this.state.open[line.id]);
    }
    canToggle(line) {
        return line.fold || (line.entries && this.hasEntries);
    }
    indent(line) {
        return `padding-left: ${8 + 18 * Math.max(line.level - 1, 0)}px;`;
    }
    rowClass(line) {
        return {
            total: "o_acc_report_total",
            section: "o_acc_report_section",
            entry: "text-muted",
        }[line.kind];
    }
    alertClass(check) {
        return `alert alert-${check.level} py-2 mb-2`;
    }

    // ------------------------------------------------------------- clicks
    async toggle(line) {
        if (line.fold) {
            this.state.closed[line.id] = !this.state.closed[line.id];
            return;
        }
        if (this.state.open[line.id]) {
            delete this.state.open[line.id];
            return;
        }
        const turn = this.turn;
        const entries = await this.orm.call(ENGINE, "get_entries", [this.plainOptions, line.id]);
        if (turn === this.turn) {
            this.state.open[line.id] = entries; // not if the period was changed in the meantime
        }
    }

    async more(line) {
        const turn = this.turn;
        const known = this.state.open[line.id];
        const next = await this.orm.call(ENGINE, "get_entries", [this.plainOptions, line.id, known.lines.length]);
        if (turn !== this.turn) {
            return;
        }
        this.state.open[line.id] = { lines: [...known.lines, ...next.lines], more: next.more };
    }

    press(line) {
        if (line.more) {
            return this.more(line.more);
        }
        if (line.move_id) {
            return this.openMove(line.move_id);
        }
        if (this.canToggle(line)) {
            return this.toggle(line);
        }
    }

    canDrill(line, index) {
        return line.go && !this.isSaved && line.cells[index] && !this.state.data.columns[index].worked_out;
    }

    async drill(line, index) {
        if (line.go && !this.isSaved) {
            this.actionService.doAction(await this.orm.call(ENGINE, "open_items", [this.plainOptions, line.id, index]));
        }
    }

    openMove(id) {
        return this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "account.move",
            res_id: id,
            views: [[false, "form"]],
        });
    }

    async pressCheck(check) {
        if (check.go === "drafts" && !this.isSaved) {
            this.actionService.doAction(await this.orm.call(ENGINE, "open_drafts", [this.plainOptions]));
        }
    }

    async export(kind) {
        this.state.busy = true;
        try {
            const file = await this.orm.call(ENGINE, `export_${kind}`, [
                this.plainOptions,
                this.state.withEntries && this.hasEntries,
                this.savedId,
            ]);
            const bytes = Uint8Array.from(atob(file.content), (char) => char.charCodeAt(0));
            downloadFile(new Blob([bytes], { type: MIME[kind] }), file.name, MIME[kind]);
        } finally {
            this.state.busy = false;
        }
    }

    async save() {
        const id = await this.orm.call(SAVED, "save_report", [this.plainOptions, this.state.saveName, this.state.saveNote]);
        this.state.saving = false;
        this.state.saveName = this.state.saveNote = "";
        this.notification.add(_t("Saved. Open it under Saved Reports to see later what changed."), { type: "success" });
        return id;
    }

    async showTab(tab) {
        this.state.tab = tab;
        if (tab === "changes" && !this.state.changes) {
            this.state.busy = true;
            try {
                this.state.changes = await this.orm.call(SAVED, "get_changes", [this.savedId]);
            } finally {
                this.state.busy = false;
            }
        }
    }
}

if (!owl.useProps) {
    AccountingReport.props = ["*"];
}

registry.category("actions").add("scidecs_accounting_reports.report", AccountingReport);
