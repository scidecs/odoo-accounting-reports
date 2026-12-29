/** @odoo-module **/
// In a file of its own: Odoo 17 has this helper at another address (see overlays/17).
import { useSetupAction } from "@web/search/action_hook";

/** Remember the filters, so that Back from a list of journal items shows the same report. */
export function keepState(getLocalState) {
    useSetupAction({ getLocalState });
}
