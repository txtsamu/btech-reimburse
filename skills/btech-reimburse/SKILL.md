---
name: btech-reimburse
description: Preview or file the user's monthly BTECH ERP Transportasi WFO and Meal Allowance reimbursements from the SharePoint shift schedule using exported browser cookies. Use when the user asks to check, preview, automate, or submit their monthly BTECH reimbursement, asks why a reimbursement count/amount differs from the schedule, or mentions Transportasi WFO / Meal Allowance.
---

# BTECH monthly reimbursement

The `btech-reimburse` CLI reads the SharePoint schedule workbook and previews or creates the two monthly ERP records for Tassamu Akhsan Nugroho:

- `Transportasi WFO`: Shift 1 + Shift 2 + Shift 3 days, Rp 40.000/day.
- `Meal Allowance`: Shift 2 + Shift 3 days, Rp 40.000/day.

## Workflow

1. Check the CLI is available:
   ```bash
   command -v btech-reimburse || ls ~/code/projects/btech-reimburse/btech_reimburse.py
   ```
2. Get cookie files from the user if not provided. Do not read or print their contents.
   - `/tmp/opencode/sp-cookies.txt` from the SharePoint schedule tab.
   - `/tmp/opencode/erp-cookies.txt` from the logged-in `erp.btech.id` tab.
   - Or one combined file passed with `--cookies`.
3. Dry-run first:
   ```bash
   btech-reimburse --sp-cookies /tmp/opencode/sp-cookies.txt --odoo-cookies /tmp/opencode/erp-cookies.txt --dry-run
   ```
   Default month/date is the current month/today. For an older month, pass `--month YYYY-MM --date YYYY-MM-DD` where the date is inside that month and not after today.
4. Read back the actual tool output. It lists the sheet, employee row, shift day numbers, counts, amounts, expected period, and existing ERP records.
5. If the user wants the records filed and the dry-run shows no existing records, run the same command with `--submit` instead of `--dry-run`. Never combine `--dry-run` and `--submit`.
6. Report created record IDs, period, amount, and status. If the tool refuses due to existing records, stop and ask the user; do not bypass the guard.

## Safety

- Never include cookie values, tokens, or passwords in chat, logs, commits, or docs.
- Never read browser cookie databases or attempt SSO login unless the user asks.
- Never use `--submit` to test. Dry-run is the test.
- If cookies are expired, ask the user to log in again and export fresh cookies with **[Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)**.
- More detail is in `~/code/projects/btech-reimburse/README.md` and `AGENTS.md`.
