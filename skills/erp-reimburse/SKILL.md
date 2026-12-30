---
name: erp-reimburse
description: Preview or file the user's monthly ERP Transportasi WFO and Meal Allowance reimbursements from the SharePoint shift schedule using exported browser cookies. Use when the user asks to check, preview, automate, or submit their monthly reimbursement, asks why a reimbursement count/amount differs from the schedule, or mentions Transportasi WFO / Meal Allowance.
---

# Monthly ERP reimbursement

The `erp-reimburse` CLI reads the SharePoint schedule workbook and previews or creates the two monthly ERP records for Tassamu Akhsan Nugroho:

- `Transportasi WFO`: Shift 1 + Shift 2 + Shift 3 days, Rp 40.000/day.
- `Meal Allowance`: Shift 2 + Shift 3 days, Rp 40.000/day.

## Workflow

1. Check the CLI is available:
   ```bash
   command -v erp-reimburse || ls ~/code/projects/erp-reimburse/erp_reimburse.py
   ```
2. Confirm site URLs are configured in `~/.config/erp-reimburse/config.json` (`sp_url`, `odoo_url`), or pass `--sp-url` and `--odoo-url`. Do not hardcode site URLs in the repo.
3. Get cookie files from the user if not provided. Do not read or print their contents.
   - `/tmp/opencode/sp-cookies.txt` from the SharePoint schedule tab.
   - `/tmp/opencode/erp-cookies.txt` from the logged-in ERP tab.
   - Or one combined file passed with `--cookies`.
4. Dry-run first:
   ```bash
   erp-reimburse --sp-cookies /tmp/opencode/sp-cookies.txt --odoo-cookies /tmp/opencode/erp-cookies.txt --dry-run
   ```
   Default month/date is the current month/today. For an older month, pass `--month YYYY-MM --date YYYY-MM-DD` where the date is inside that month and not after today.
5. Read back the actual tool output. It lists the sheet, employee row, shift day numbers, counts, amounts, expected period, and existing ERP records.
6. If the user wants the records filed and the dry-run shows no existing records, run the same command with `--submit` instead of `--dry-run`. Never combine `--dry-run` and `--submit`.
7. Report created record IDs, period, amount, and status. If the tool refuses due to existing records, stop and ask the user; do not bypass the guard.

## Nouride automation

Two scheduled jobs use `automation/erp_reimburse_runner.py` on the automation host:

- `erp-reimburse-schedule-weekly`: Monday 04:15 `Asia/Jakarta`, runs `check`, reports only when the schedule snapshot changes, and fails loudly if browser refresh or download breaks.
- `erp-reimburse-monthly-submit`: 04:00 `Asia/Jakarta` on days 28-31, runs `submit`; it acts only on the last day of the month, requires a complete schedule, refreshes sessions, submits, and relies on the duplicate guard.

Check status with `nouride cron` and `nouride cron runs <job-id>` on the automation host. Do not trigger `submit` just to test it. Deployment details and commands are in `~/code/homelab-research/nouride-erp-reimburse-automation-2026-12-30.md`. When sessions expire or the schedule is incomplete, ask the user to log in in Brave or update the schedule, then rerun the job manually. The automation config outside the repo supplies `schedule_year`, `remote_host`, `remote_cookie_helper`, and `remote_refresh_helper`.

## Safety

- Never include cookie values, tokens, or passwords in chat, logs, commits, or docs.
- Never read browser cookie databases or attempt SSO login unless the user asks.
- Never use `--submit` to test. Dry-run is the test.
- If cookies are expired, ask the user to log in again and export fresh cookies with **[Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)**.
- More detail is in `~/code/projects/erp-reimburse/README.md` and `AGENTS.md`.
