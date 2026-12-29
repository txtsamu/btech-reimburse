# btech-reimburse

CLI tool to preview and file the monthly BTECH ERP reimbursements for **Tassamu Akhsan Nugroho**:

- **Transportasi WFO**: all `Shift 1`, `Shift 2`, and `Shift 3` days in the month.
- **Meal Allowance**: only `Shift 2` and `Shift 3` days in the month.

Both use **Rp 40.000 per day**. The tool reads the monthly sheet from the SharePoint schedule workbook, creates the two ERP records with matching descriptions, and refuses to create duplicates.

## Requirements

- Python 3.10+ and the `requests` package (`python3 -m pip install requests` if missing).
- A browser logged in to both:
  - SharePoint: `btech18.sharepoint.com`
  - ERP: `erp.btech.id` (including the Pangolin/SSO session)
- Browser extension **[Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)** (Chrome/Brave Web Store ID `cclelndahbckbenkjhflpdbgdldlbecc`) to export Netscape-format cookies.

The tool does **not** ask for a password, drive the browser, or store cookies itself. It only reads the cookie files you pass on the command line.

## Install

```bash
git clone https://github.com/txtsamu/btech-reimburse.git ~/code/projects/btech-reimburse
chmod +x ~/code/projects/btech-reimburse/btech_reimburse.py
ln -sf ~/code/projects/btech-reimburse/btech_reimburse.py ~/.local/bin/btech-reimburse
```

Verify the install and run the unit tests:

```bash
btech-reimburse --help
cd ~/code/projects/btech-reimburse && python3 -m unittest discover -s tests -v
```

## Export cookies

Do this while logged in and while the pages are working in the browser.

0. Install **[Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc)** in Chrome or Brave if you have not already.
1. Open the ERP tab (`https://erp.btech.id`). Click the **Get cookies.txt LOCALLY** extension, keep format **Netscape**, and click **Export All Cookies** (or **Export** for the current site). Save the file as `/tmp/opencode/erp-cookies.txt`.
2. Open the SharePoint schedule tab. Do the same and save as `/tmp/opencode/sp-cookies.txt`.
3. Restrict permissions and keep the files out of git:

```bash
chmod 600 /tmp/opencode/erp-cookies.txt /tmp/opencode/sp-cookies.txt
```

Alternatively, put the lines from both exports into one file and pass `--cookies /tmp/opencode/cookies.txt`. The tool filters cookies by the target host, so unrelated cookies are not sent.

Cookie files are equivalent to an active login session. Do not commit them, paste them into chat, or paste them into an issue. Delete them after use if you no longer need them.

## Usage

Preview first (this is also the default and makes no ERP changes):

```bash
btech-reimburse \
  --sp-cookies /tmp/opencode/sp-cookies.txt \
  --odoo-cookies /tmp/opencode/erp-cookies.txt \
  --dry-run
```

Or with one combined export:

```bash
btech-reimburse --cookies /tmp/opencode/cookies.txt --dry-run
```

By default the tool uses the current month and today as the reimburse date. To process an older month, pass both `--month` and a `--date` inside that month:

```bash
btech-reimburse \
  --sp-cookies /tmp/opencode/sp-cookies.txt \
  --odoo-cookies /tmp/opencode/erp-cookies.txt \
  --month 2026-11 --date 2026-11-29 --dry-run
```

After checking the counts, amounts, and duplicate check, submit:

```bash
btech-reimburse \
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
| `--name NAME` | Employee name in column B (default: `Tassamu Akhsan Nugroho`). |
| `--sheet NAME` | Override monthly sheet name if auto-detection fails. |
| `--sp-url URL` | Override the SharePoint workbook URL. |
| `--odoo-url URL` | Override the ERP base URL. |
| `--json` | Machine-readable output. |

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
- **`ERP session expired`**: ERP/Pangolin cookies are missing or expired. Log in again in the browser and re-export cookies for `erp.btech.id`.
- **`Sheet ... not found`**: Check the available sheet list in the error and pass `--sheet` if the workbook uses a different name.
- **`Employee ... not found`**: Confirm the name spelling in column B or pass `--name`.
- **`Existing ERP record(s) already found`**: Open ERP and inspect the listed record IDs before doing anything else. Delete or resolve them manually; the tool will not create duplicates.
- **`--date ... must fall in the schedule month`**: Pass `--date` explicitly inside the month you are processing, for example `--month 2026-12 --date 2026-12-29`.

## Tests

The test suite runs offline with a fake SharePoint/ERP server and covers cookie matching, schedule parsing (including shifted day columns), description generation, submission payloads, duplicate refusal, and expired-session handling:

```bash
python3 -m unittest discover -s tests -v
```
