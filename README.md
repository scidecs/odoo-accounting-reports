# Accounting Reports

Profit and loss, balance sheet, trial balance, ledgers and ageing for Odoo Community. Keep a copy when you hand a report
over, and see later what changed in the books since. Free, LGPL-3, for Odoo 17, 18, 19 and 20.
Published by [Scidecs](https://www.scidecs.com).

## Install

Copy `scidecs_accounting_reports` into your addons folder, restart Odoo, update the apps list and install
**Accounting Reports**. The reports have their own menu.

## Who can see them

These reports show salaries and every other cost. People need the role *Accounting Reports: View*. Accounting administrators
have it automatically; give it to others in their user form. The role is for reading: it does not allow any change to an entry.

## Reports

| Report | Shows |
|---|---|
| Profit and Loss | Income, cost of revenue, gross, operating and net profit, beside the previous period or last year |
| Balance Sheet | Assets, liabilities and equity on any day |
| Trial Balance | Opening, debit, credit and closing per account |
| General Ledger | The same, with the entries of each account and a running balance |
| Partner Ledger | Receivable and payable per customer and vendor, with entries |
| Aged Receivable, Aged Payable | Open amounts by days late, also as of a past day |

Choose a period, journals and whether drafts count. Click a name to unfold it, and an amount to open its journal items.
*Excel* and *PDF* give what is on the screen; tick *Files with entries* to add every entry of a ledger.

## What changed

1. Press **Save a Copy** when you hand a report to a bank, an auditor or a partner.
2. Open it later under **Saved Reports**. *As Saved* shows the report as it was.
3. *What Changed* compares it with the books of today: the figures that moved, and the entries that were added, edited,
   set to draft, given another date or deleted. If invoices and payments were only matched differently, it says so.

A copy can't be edited. Only accounting administrators can delete one. Up to 100,000 amounts per copy are kept entry by
entry; above that only the figures can be compared.

## How the figures are made

- They come from Odoo's journal items and account types. The app never writes an accounting entry.
- The year follows the fiscal year in Odoo's accounting settings.
- Results that were not closed to equity are shown on the balance sheet as *Results of Earlier Years* and *Result of This
  Year*, so it balances without a closing entry. A closing entry made by hand is counted once.
- Income and expense accounts open at zero each fiscal year in the trial balance and general ledger.
- Ageing on a past day adds back what was paid or matched after it, and what was matched with an entry that is not counted.
- Several companies can be shown together when they use the same currency and the same fiscal year. Amounts between them are not eliminated.

## Limits to know about

- No cash flow statement, tax return, budget or own report layout.
- All amounts are in the company currency.
- An account with the wrong type in Odoo is shown in the wrong place. Check your chart of accounts once.
- An Excel or PDF file holds at most 20,000 entries.

## Development

`scripts/make_series.py <17|18|19|20> <dest>` writes the module for one Odoo version. The figures in the tests were worked
out by hand.

## Usage reporting and update alerts

After an install or upgrade from Apps, an administrator is asked once for an email or phone number for update alerts and
set-up help. *Skip* sends no contact details and is not asked again.

The app checks once a day for updates and critical fixes and shows them in *Accounting Reports > Updates & Alerts*. The daily report
contains an install ID, the Odoo address, company names and country, Odoo and app versions, user counts,
record counts for this app and an alert contact if you entered one. Never account names, partners, amounts, entries or the content of a report.
Turn it off on the same screen. Each administrator gets one to-do per new version, removed after the upgrade.
