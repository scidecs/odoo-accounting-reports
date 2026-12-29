/** @odoo-module **/
// Odoo 17: the same as the file it replaces, with the address this version uses.
import { useSetupAction } from "@web/webclient/actions/action_hook";

/** Remember the filters, so that Back from a list of journal items shows the same report. */
export function keepState(getLocalState) {
    useSetupAction({ getLocalState });
}
