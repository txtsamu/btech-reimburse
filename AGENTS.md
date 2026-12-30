# Agent instructions: monthly ERP reimbursements

Use this tool when the user asks to check, preview, automate, or submit their monthly ERP reimbursements (Transportasi WFO and Meal Allowance).

## Quick workflow

1. Confirm the command is installed: `command -v erp-reimburse`. If missing, use `~/code/projects/erp-reimburse/erp_reimburse.py` directly or create the symlink described in `README.md`.
2. Site URLs come from `~/.config/erp-reimburse/config.json` (`sp_url`, `odoo_url`, optional `employee_name`). If config is missing, ask the user for the SharePoint schedule link and ERP base URL or pass `--sp-url` / `--odoo-url`. Do not hardcode site URLs in the repo.
3. Ask the user for fresh cookie exports if they are not already available. Do **not** open or print cookie contents. Recommended paths:
   - `/tmp/opencode/sp-cookies.txt` exported from the SharePoint workbook tab.
   - `/tmp/opencode/erp-cookies.txt` exported from the logged-in ERP tab.
   - If the user provides one combined file, use `--cookies PATH`.
4. Run a dry-run first and inspect its output:
   ```bash
   erp-reimburse --sp-cookies /tmp/opencode/sp-cookies.txt --odoo-cookies /tmp/opencode/erp-cookies.txt --dry-run
   ```
   For an older month, pass both flags:
   ```bash
   erp-reimburse --sp-cookies /tmp/opencode/sp-cookies.txt --odoo-cookies /tmp/opencode/erp-cookies.txt --month YYYY-MM --date YYYY-MM-DD --dry-run
   ```
   `--date` must be on or before today and inside the schedule month.
5. Present the tool's actual output to the user: sheet name, shift counts, WFO days/amount, Meal days/amount, expected period, and any existing ERP records.
6. Only run `--submit` when the user explicitly asks to submit/file the reimbursements, and only if the dry-run shows no existing ERP records for that month:
   ```bash
   erp-reimburse --sp-cookies /tmp/opencode/sp-cookies.txt --odoo-cookies /tmp/opencode/erp-cookies.txt --submit
   ```
7. Report the created record IDs, period, amounts, and statuses from the tool output. If the tool refuses because records already exist, stop and ask the user how to proceed; never try to bypass the duplicate check.

## Nouride automation

- Scheduled jobs run `automation/erp_reimburse_runner.py` in `check` (weekly) and `submit` (last day of month at 04:00 Asia/Jakarta) modes. The `submit` mode is guarded by `schedule_year`, the last-day check, `--require-complete`, and the CLI duplicate guard.
- The runner refreshes browser sessions with `tools/refresh_browser_sessions.py` and exports cookies with `tools/export_brave_cookies.py` over SSH from the automation host. It writes cookies to a `0600` temporary file and removes it after the run. Never print cookie output or commit the config.
- Do not fire the `submit` job just to test it. Use `check`, inspect Nouride cron history, and run unit tests instead. If a job reports expired sessions or an incomplete schedule, ask the user to log in in Brave or update the schedule link, then rerun the job manually.
- Deployment paths, Nouride job IDs, and test commands are documented in `~/code/homelab-research/nouride-erp-reimburse-automation-2026-12-30.md`.

## Rules

- Never commit, read aloud, log, or echo cookie values, session tokens, passwords, or other credentials. Only check that the cookie file path exists and has restricted permissions (`chmod 600`).
- Do not attempt to log in, solve CAPTCHA/MFA, or extract cookies from the browser database unless the user explicitly asks. The supported path is the **[Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)** browser extension.
- Never print or invent reimbursement counts yourself when the tool can report them. Use `--json` if you need to parse structured output.
- A dry-run makes no ERP changes. Do not use `--submit` as a test.
- If SharePoint or ERP says cookies expired, ask the user to log in again in the browser and re-export fresh cookies.
- Keep the tool's repo free of credential files. Cookie files belong in `/tmp/opencode/` and should be deleted after use when no longer needed.
- The tool determines the server period from the reimburse date. For current workflow, end-of-month filing places the records in the following month's bill (for example December work → January 2027).
