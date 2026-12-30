# erp-reimburse

CLI tool to preview and file the monthly ERP reimbursements for **Tassamu Akhsan Nugroho**:

- **Transportasi WFO**: all `Shift 1`, `Shift 2`, and `Shift 3` days in the month.
- **Meal Allowance**: only `Shift 2` and `Shift 3` days in the month.

Both use **Rp 40.000 per day**. The tool reads the monthly sheet from the SharePoint schedule workbook, creates the two ERP records with matching descriptions, and refuses to create duplicates.

## Requirements

- Python 3.10+ and the `requests` package (`python3 -m pip install requests` if missing).
- A browser logged in to both the SharePoint schedule workbook and the ERP site (including the proxy/SSO session when present).
- Browser extension **[Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)** (Chrome/Brave Web Store ID `cclelndahbckbenkjhflpdbgdldlbecc`) to export Netscape-format cookies.

The tool does **not** ask for a password, drive the browser, or store cookies itself. It only reads the cookie files you pass on the command line. Site URLs are kept in a local config file outside the repo.

## Install

```bash
git clone https://github.com/txtsamu/erp-reimburse.git ~/code/projects/erp-reimburse
chmod +x ~/code/projects/erp-reimburse/erp_reimburse.py
ln -sf ~/code/projects/erp-reimburse/erp_reimburse.py ~/.local/bin/erp-reimburse
```

Verify the install and run the unit tests:

```bash
erp-reimburse --help
cd ~/code/projects/erp-reimburse && python3 -m unittest discover -s tests -v
```

## Configure local URLs

Create `~/.config/erp-reimburse/config.json` with the SharePoint share link for the schedule workbook and the ERP base URL:

```json
{
  "sp_url": "https://<your-sharepoint-site>/<schedule-workbook-share-link>",
  "odoo_url": "https://<your-erp-host>",
  "employee_name": "Tassamu Akhsan Nugroho"
}
```

`sp_url` and `odoo_url` can also be passed per command with `--sp-url` and `--odoo-url`. The config file is outside this repo and is not committed. You can point to a different config path with the `ERP_REIMBURSE_CONFIG` environment variable.

## Export cookies

Do this while logged in and while the pages are working in the browser.

0. Install **[Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)** in Chrome or Brave if you have not already.
1. Open the ERP tab where you are logged in. Click the **Get cookies.txt LOCALLY** extension, keep format **Netscape**, and click **Export All Cookies** (or **Export** for the current site). Save the file as `/tmp/opencode/erp-cookies.txt`.
2. Open the SharePoint schedule tab where the workbook loads. Do the same and save as `/tmp/opencode/sp-cookies.txt`.
3. Restrict permissions and keep the files out of git:

```bash
chmod 600 /tmp/opencode/erp-cookies.txt /tmp/opencode/sp-cookies.txt
```

Alternatively, put the lines from both exports into one file and pass `--cookies /tmp/opencode/cookies.txt`. The tool filters cookies by the target host, so unrelated cookies are not sent.

Cookie files are equivalent to an active login session. Do not commit them, paste them into chat, or paste them into an issue. Delete them after use if you no longer need them.

## Usage

Preview first (this is also the default and makes no ERP changes):

```bash
erp-reimburse \
  --sp-cookies /tmp/opencode/sp-cookies.txt \
  --odoo-cookies /tmp/opencode/erp-cookies.txt \
  --dry-run
```

Or with one combined export:

```bash
erp-reimburse --cookies /tmp/opencode/cookies.txt --dry-run
```

By default the tool uses the current month and today as the reimburse date. To process an older month, pass both `--month` and a `--date` inside that month:

```bash
erp-reimburse \
  --sp-cookies /tmp/opencode/sp-cookies.txt \
  --odoo-cookies /tmp/opencode/erp-cookies.txt \
  --month 2026-11 --date 2026-11-29 --dry-run
```

After checking the counts, amounts, and duplicate check, submit:

```bash
erp-reimburse \
  --sp-cookies /tmp/opencode/sp-cookies.txt \
  --odoo-cookies /tmp/opencode/erp-cookies.txt \
  --submit
```

Useful options:

| Option | Meaning |
|---|---|
| `--dry-run` | Preview only; default. Cannot be combined with `--submit`. |
| `--submit` | Create the WFO and Meal records in ERP. |
| `--month YYYY-MM` | Schedule month to read. |
| `--date YYYY-MM-DD` | ERP reimburse date. Must be today or earlier and inside the schedule month. |
| `--name NAME` | Employee name in column B (default from config, or `Tassamu Akhsan Nugroho`). |
| `--sheet NAME` | Override monthly sheet name if auto-detection fails. |
| `--require-complete` | Fail if any day in the schedule month is blank. Useful for end-of-month automation. |
| `--sp-url URL` | Override the SharePoint workbook URL. |
| `--odoo-url URL` | Override the ERP base URL. |
| `--json` | Machine-readable output. |

## Automation

These optional pieces support scheduled runs without printing cookie values:

- `tools/refresh_browser_sessions.py` uses the `browse` CLI on the machine with the logged-in browser profile to refresh the SharePoint and ERP sessions. If Brave is not running and `browse` is paired, it starts Brave minimized; pass `--display`, `--wayland-display`, and `--xdg-runtime-dir` if the defaults do not match the desktop session.
- `tools/export_brave_cookies.py` exports cookies for the requested hosts from Brave's SQLite database as a Netscape file on stdout. It reads the browser key from the system keyring with `secret-tool` and needs Python `Crypto` (pycryptodome). Do not log its output.
- `automation/erp_reimburse_runner.py check` refreshes sessions, downloads the workbook, summarizes each monthly sheet for the configured employee, and updates JSON snapshots. It prints only when a summary changed; an error exits non-zero.
- `automation/erp_reimburse_runner.py submit` refreshes sessions and runs the CLI with `--submit --require-complete --json`. It acts only on the last day of the month in `Asia/Jakarta` and only when `schedule_year`, if set, matches the current year. It removes the temporary cookie file even when the tool fails.

Extra local config keys for automation:

| Key | Meaning |
|---|---|
| `schedule_year` | Schedule year to extract and submit; prevents running a stale config in another year. |
| `remote_host` | SSH target that holds the logged-in browser profile. |
| `remote_cookie_helper` | Path to `tools/export_brave_cookies.py` on that host. |
| `remote_refresh_helper` | Path to `tools/refresh_browser_sessions.py` on that host. |

The runner stores snapshots in `--snapshot-dir` (default `/srv/nouride/.nouride/workspace/shared/erp-reimburse/snapshots`) as `<YYYY-MM>.json`. Run it with the same Python environment as the CLI:

```bash
python3 automation/erp_reimburse_runner.py check --config /path/to/config.json
python3 automation/erp_reimburse_runner.py submit --config /path/to/config.json
```

Cron expressions used for Nouride (`Asia/Jakarta`): weekly check `15 4 * * 1`, monthly submit `0 4 28-31 * *` (the runner skips non-last days). A non-empty stdout is delivered to the configured chat; failures exit non-zero so the scheduler reports them. Update the config's `sp_url` and `schedule_year` when a new schedule workbook/link is issued.

## How it works

1. Downloads the workbook through the SharePoint sharing link with `&download=1` using the exported SharePoint cookies.
2. Finds the monthly sheet (`Desember`, `Worksheet Desember`, or a year-qualified variant) and locates the employee row by name in column B.
3. Reads day columns from the row 1 day-number headers, so layouts that shift columns (for example September starting at column E) still work. Only exact `Shift 1`, `Shift 2`, `Shift 3` cells count; `OFF`, `Cuti`, `Sakit`, `Standby`, and blanks are ignored for reimbursement.
4. Resolves the employee, categories, and IDR currency from ERP. For a schedule month it expects the server to place the records in the following month's bill (for example December work goes to January 2027).
5. Refuses to submit if ERP already has a matching WFO or Meal record for that month (checked by next-month period and by dates inside the schedule month).
6. Creates the two records:
   - **Transportasi WFO**: explanation lists all present shifts and day numbers; sends `total_wfo`, `amount`, and `is_reimburse_wfo=true`.
   - **Meal Allowance**: explanation lists Shift 2 and Shift 3 days plus `N x 40.000=total`; stores the SharePoint share link in the external evidence URL.
7. Reads the created records back and prints their IDs, period, amount, and status.

The description format matches the most recently filed records:

```text
Transportasi WFO - 13 Hari

Shift 1: 3 hari (Des 6, 19, 20)
Shift 2: 2 hari (Des 26, 27)
Shift 3: 8 hari (Des 1, 7, 14, 15, 21, 22, 28, 29)
```

```text
Shift 2: 2 days (Des 26, 27)
Shift 3: 8 days (Des 1, 7, 14, 15, 21, 22, 28, 29)

10 x 40.000=400.000
```

## Troubleshooting

- **`SharePoint download failed`**: SharePoint cookies are missing or expired, or the export came from the wrong browser profile. Open the schedule in the browser, confirm it loads, then export cookies again from that tab.
- **`ERP session expired`**: ERP/proxy cookies are missing or expired. Log in again in the browser and re-export cookies from the ERP tab.
- **`SharePoint URL is missing` / `ERP URL is missing`**: create the local config file above or pass `--sp-url` / `--odoo-url`.
- **`Sheet ... not found`**: Check the available sheet list in the error and pass `--sheet` if the workbook uses a different name.
- **`Employee ... not found`**: Confirm the name spelling in column B or pass `--name`.
- **`Existing ERP record(s) already found`**: Open ERP and inspect the listed record IDs before doing anything else. Delete or resolve them manually; the tool will not create duplicates.
- **`--date ... must fall in the schedule month`**: Pass `--date` explicitly inside the month you are processing, for example `--month 2026-12 --date 2026-12-29`.

## Tests

The test suite runs offline with a fake SharePoint/ERP server and covers cookie matching, schedule parsing (including shifted day columns), description generation, submission payloads, duplicate refusal, and expired-session handling:

```bash
cd ~/code/projects/erp-reimburse && python3 -m unittest discover -s tests -v
```
