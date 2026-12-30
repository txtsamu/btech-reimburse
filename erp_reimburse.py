#!/usr/bin/env python3
"""File monthly ERP Transportasi WFO and Meal Allowance reimbursements."""

from __future__ import annotations

import argparse
import calendar
import collections
import datetime as dt
import io
import json
import os
import posixpath
import re
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

import requests

DEFAULT_NAME = "Tassamu Akhsan Nugroho"
RATE = 40000
WFO_CATEGORY = "Transportasi WFO"
MEAL_CATEGORY = "Meal Allowance"
USER_AGENT = (
    "Mozilla/5.0 (X11; Fedora; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Brave Chrome/131.0 Safari/537.36"
)

INDONESIAN_MONTHS = [
    "",
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
]
MONTH_ABBR = [
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
]
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


class ToolError(RuntimeError):
    """An error that should be shown to the user without a traceback."""


class CookieError(ToolError):
    """Cookies are missing, expired, or rejected by the remote site."""


class OdooError(ToolError):
    """The ERP returned an error."""


class Cookie:
    def __init__(self, domain, include_subdomains, path, secure, expires, name, value):
        self.domain = domain.lower()
        self.include_subdomains = include_subdomains
        self.path = path or "/"
        self.secure = secure
        self.expires = expires
        self.name = name
        self.value = value

    @property
    def match_domain(self):
        return self.domain.lstrip(".")


def load_cookies(path):
    """Parse a Netscape cookies.txt exported by Get cookies.txt LOCALLY."""
    if not path:
        raise CookieError("No cookie file given. Pass --cookies or --sp-cookies/--odoo-cookies.")
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        raise CookieError(f"Cookie file not found: {path}")
    cookies = []
    saw_cookie = False
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\r\n")
            if not line.strip():
                continue
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_"):]
            elif line.startswith("#"):
                continue
            fields = line.split("\t", 6)
            if len(fields) != 7:
                continue
            domain, subdomains, cookie_path, secure, expiry, name, value = fields
            try:
                expires = int(float(expiry)) if expiry else 0
            except ValueError:
                expires = 0
            cookies.append(
                Cookie(
                    domain=domain,
                    include_subdomains=subdomains.upper() == "TRUE" or domain.startswith("."),
                    path=cookie_path,
                    secure=secure.upper() == "TRUE",
                    expires=expires,
                    name=name,
                    value=value,
                )
            )
            saw_cookie = True
    if not saw_cookie:
        raise CookieError(f"No cookies found in {path}. Export a Netscape cookies.txt file.")
    return cookies


def _path_matches(request_path, cookie_path):
    if request_path == cookie_path:
        return True
    if cookie_path == "/":
        return True
    if request_path.startswith(cookie_path):
        return cookie_path.endswith("/") or request_path[len(cookie_path):].startswith("/")
    return False


class CookieSession:
    """Small requests wrapper that only sends cookies matching the target URL."""

    def __init__(self, cookies, timeout=45):
        self.cookies = cookies
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT

    def cookie_header(self, url):
        parsed = urllib.parse.urlsplit(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path or "/"
        is_https = parsed.scheme.lower() == "https"
        now = time.time()
        matched = []
        for cookie in self.cookies:
            domain = cookie.match_domain
            if not domain:
                continue
            if not (host == domain or host.endswith("." + domain)):
                continue
            if cookie.secure and not is_https:
                continue
            if cookie.expires and cookie.expires > 0 and cookie.expires < now:
                continue
            if not _path_matches(path, cookie.path):
                continue
            matched.append(cookie)
        matched.sort(key=lambda c: len(c.path), reverse=True)
        pairs = []
        seen = set()
        for cookie in matched:
            if cookie.name in seen:
                continue
            seen.add(cookie.name)
            pairs.append(f"{cookie.name}={cookie.value}")
        return "; ".join(pairs)

    def request(self, method, url, **kwargs):
        allow_redirects = kwargs.pop("allow_redirects", True)
        base_headers = dict(kwargs.pop("headers", {}) or {})
        kwargs.setdefault("timeout", self.timeout)
        current_url = url
        current_method = method
        for _ in range(11):
            headers = dict(base_headers)
            cookie_header = self.cookie_header(current_url)
            if cookie_header:
                headers["Cookie"] = cookie_header
            try:
                # Redirects are followed here so the Cookie header is rebuilt for
                # each hop. requests drops manually supplied Cookie headers on redirect.
                response = self.session.request(
                    current_method,
                    current_url,
                    headers=headers,
                    allow_redirects=False,
                    **kwargs,
                )
            except requests.RequestException as exc:
                raise ToolError(f"Request to {current_url} failed: {exc}") from exc
            if not allow_redirects or not response.is_redirect:
                return response
            location = response.headers.get("location")
            if not location:
                return response
            next_url = urllib.parse.urljoin(current_url, location)
            status = response.status_code
            response.close()
            if status in (301, 302, 303) and current_method.upper() not in ("GET", "HEAD"):
                current_method = "GET"
                kwargs.pop("json", None)
                kwargs.pop("data", None)
            current_url = next_url
        raise ToolError(f"Too many redirects while requesting {url}")


class OdooClient:
    def __init__(self, http, base_url):
        self.http = http
        self.base_url = base_url.rstrip("/")

    def rpc(self, model, method, args=None, kwargs=None):
        url = f"{self.base_url}/web/dataset/call_kw/{model}/{method}"
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "model": model,
                "method": method,
                "args": args or [],
                "kwargs": kwargs or {},
            },
        }
        response = self.http.request(
            "POST", url, json=payload, headers={"Content-Type": "application/json"}
        )
        try:
            data = response.json()
        except ValueError as exc:
            raise CookieError(
                f"ERP returned HTTP {response.status_code} without JSON. "
                "Cookies may be missing or expired."
            ) from exc
        if "error" in data:
            error = data["error"]
            detail = error.get("data") or {}
            message = detail.get("message") or error.get("message") or str(error)
            if "session expired" in message.lower() or "sessionexpired" in str(detail.get("name", "")).lower():
                raise CookieError(
                    "ERP session expired. Log in to ERP in the browser and export fresh cookies."
                )
            raise OdooError(f"ERP error in {model}.{method}: {message}")
        if response.status_code != 200:
            raise OdooError(f"ERP returned HTTP {response.status_code}")
        return data.get("result")


def download_schedule(http, share_url):
    separator = "&" if "?" in share_url else "?"
    download_url = share_url
    if "download=" not in share_url:
        download_url = share_url + separator + "download=1"
    response = http.request("GET", download_url)
    content_type = response.headers.get("content-type", "")
    if response.status_code != 200 or not response.content.startswith(b"PK\x03\x04"):
        raise CookieError(
            "SharePoint download failed "
            f"(HTTP {response.status_code}, content-type {content_type!r}). "
            "Log in to the SharePoint workbook in the browser and export fresh cookies."
        )
    return response.content


def _cell_value(cell, shared_strings):
    cell_type = cell.get("t")
    if cell_type == "inlineStr":
        inline = cell.find(NS + "is")
        if inline is None:
            return ""
        return "".join(node.text or "" for node in inline.iter(NS + "t"))
    value_node = cell.find(NS + "v")
    if value_node is None or value_node.text is None:
        return ""
    value = value_node.text
    if cell_type == "s":
        try:
            return shared_strings[int(value)]
        except (ValueError, IndexError):
            return ""
    if cell_type == "b":
        return "TRUE" if value == "1" else "FALSE"
    return value


def read_workbook_sheets(workbook_bytes):
    """Return {sheet_name: {(row, column_number): text_value}}."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(workbook_bytes))
    except zipfile.BadZipFile as exc:
        raise ToolError("Downloaded file is not a valid .xlsx workbook.") from exc
    with archive:
        names = set(archive.namelist())
        shared_strings = []
        if "xl/sharedStrings.xml" in names:
            shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in shared_root.findall(NS + "si"):
                shared_strings.append("".join(node.text or "" for node in item.iter(NS + "t")))
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        rel_map = {rel.get("Id"): rel.get("Target") for rel in rels}
        sheets = {}
        for sheet in workbook.find(NS + "sheets"):
            name = sheet.get("name")
            rel_id = sheet.get(REL_NS + "id")
            target = rel_map.get(rel_id)
            if not target:
                continue
            if target.startswith("/"):
                path = target.lstrip("/")
            else:
                path = posixpath.normpath(posixpath.join("xl", target))
            if path not in names:
                continue
            root = ET.fromstring(archive.read(path))
            cells = {}
            for cell in root.iter(NS + "c"):
                ref = cell.get("r") or ""
                match = re.match(r"^([A-Z]+)(\d+)$", ref)
                if not match:
                    continue
                col_letters, row_text = match.groups()
                col_num = 0
                for letter in col_letters:
                    col_num = col_num * 26 + (ord(letter) - ord("A") + 1)
                value = _cell_value(cell, shared_strings).strip()
                if value:
                    cells[(int(row_text), col_num)] = value
            sheets[name] = cells
        return sheets


def _find_sheet(sheets, month_number, year, explicit_sheet=None):
    if explicit_sheet:
        for name in sheets:
            if name.strip().casefold() == explicit_sheet.strip().casefold():
                return name
        raise ToolError(
            f"Sheet {explicit_sheet!r} not found. Available sheets: {', '.join(sheets)}"
        )
    month_name = INDONESIAN_MONTHS[month_number]
    candidates = [
        f"Worksheet {month_name}",
        month_name,
        f"Worksheet {month_name} {year}",
        f"{month_name} {year}",
    ]
    lowered = {name.strip().casefold(): name for name in sheets}
    for candidate in candidates:
        found = lowered.get(candidate.casefold())
        if found:
            return found
    # Fall back to a unique sheet whose name contains the month name.
    contains = [
        name
        for name in sheets
        if month_name.casefold() in name.casefold() and str(year) in name
    ]
    if len(contains) == 1:
        return contains[0]
    raise ToolError(
        f"Sheet for {month_name} {year} not found. "
        f"Tried {', '.join(candidates)}. Available sheets: {', '.join(sheets)}. "
        "Use --sheet to pick one explicitly."
    )


def parse_schedule(workbook_bytes, year, month_number, employee_name, explicit_sheet=None):
    sheets = read_workbook_sheets(workbook_bytes)
    sheet_name = _find_sheet(sheets, month_number, year, explicit_sheet)
    cells = sheets[sheet_name]

    day_columns = {}
    for (row, col), value in cells.items():
        if row != 1:
            continue
        match = re.match(r"^(\d+)(?:\.0+)?$", str(value).strip())
        if match:
            day = int(match.group(1))
            if 1 <= day <= 31 and day not in day_columns:
                day_columns[day] = col
    if not day_columns:
        raise ToolError(f"No day-number headers found in row 1 of sheet {sheet_name!r}.")

    target_name = " ".join(employee_name.split()).casefold()
    employee_rows = []
    last_row = max(row for row, _ in cells)
    for row in range(2, last_row + 1):
        value = cells.get((row, 2), "")
        if " ".join(value.split()).casefold() == target_name:
            employee_rows.append(row)
    if not employee_rows:
        raise ToolError(f"Employee {employee_name!r} not found in column B of sheet {sheet_name!r}.")
    if len(employee_rows) > 1:
        raise ToolError(
            f"Employee {employee_name!r} appears in multiple rows of sheet {sheet_name!r}: "
            + ", ".join(str(r) for r in employee_rows)
        )
    employee_row = employee_rows[0]

    shift_days = {"Shift 1": [], "Shift 2": [], "Shift 3": []}
    other_values = collections.Counter()
    day_values = {}
    for day in sorted(day_columns):
        value = cells.get((employee_row, day_columns[day]), "")
        day_values[day] = value
        normalized = " ".join(value.split()).casefold()
        if normalized == "shift 1":
            shift_days["Shift 1"].append(day)
        elif normalized == "shift 2":
            shift_days["Shift 2"].append(day)
        elif normalized == "shift 3":
            shift_days["Shift 3"].append(day)
        else:
            label = value if value else "(blank)"
            other_values[label] += 1

    return {
        "sheet": sheet_name,
        "employee_row": employee_row,
        "shift_days": shift_days,
        "other": dict(other_values),
        "day_values": day_values,
    }


def _join_days(days):
    return ", ".join(str(day) for day in sorted(days))


def build_wfo_explanation(month_number, shift_days):
    all_days = [day for shift in ("Shift 1", "Shift 2", "Shift 3") for day in shift_days[shift]]
    lines = [f"Transportasi WFO - {len(all_days)} Hari", ""]
    month_abbr = MONTH_ABBR[month_number]
    for shift in ("Shift 1", "Shift 2", "Shift 3"):
        days = shift_days[shift]
        if days:
            lines.append(f"{shift}: {len(days)} hari ({month_abbr} {_join_days(days)})")
    return "\n".join(lines)


def build_meal_explanation(month_number, shift_days):
    lines = []
    month_abbr = MONTH_ABBR[month_number]
    total_days = 0
    for shift in ("Shift 2", "Shift 3"):
        days = shift_days[shift]
        if days:
            total_days += len(days)
            lines.append(f"{shift}: {len(days)} days ({month_abbr} {_join_days(days)})")
    amount = total_days * RATE
    amount_text = f"{amount:,}".replace(",", ".")
    lines.extend(["", f"{total_days} x 40.000={amount_text}"])
    return "\n".join(lines)


def resolve_master_data(odoo, employee_name):
    employees = odoo.rpc(
        "hr.employee",
        "search_read",
        [[["name", "=", employee_name]]],
        {"fields": ["id", "name"], "limit": 5},
    )
    if not employees:
        raise ToolError(f"Employee {employee_name!r} not found in ERP.")
    employee = employees[0]

    categories = odoo.rpc(
        "bt_personal_act.category_reimburse",
        "search_read",
        [[["category_name", "in", [WFO_CATEGORY, MEAL_CATEGORY]]]],
        {"fields": ["id", "category_name"]},
    )
    by_name = {category["category_name"]: category for category in categories}
    missing = [name for name in (WFO_CATEGORY, MEAL_CATEGORY) if name not in by_name]
    if missing:
        raise ToolError(f"ERP reimbursement categories not found: {', '.join(missing)}")

    currencies = odoo.rpc(
        "res.currency",
        "search_read",
        [[["name", "=", "IDR"]]],
        {"fields": ["id", "name"], "limit": 5},
    )
    if not currencies:
        raise ToolError("Currency IDR not found in ERP.")
    currency = currencies[0]
    return employee, by_name, currency


def expected_period(year, month_number):
    if month_number == 12:
        next_year, next_month = year + 1, 1
    else:
        next_year, next_month = year, month_number + 1
    return next_year, next_month, f"{calendar.month_name[next_month]} {next_year}"


def find_existing_records(odoo, employee_id, category_ids, year, month_number):
    if not category_ids:
        return []
    start = dt.date(year, month_number, 1).isoformat()
    end = dt.date(year, month_number, calendar.monthrange(year, month_number)[1]).isoformat()
    next_year, next_month, period_label = expected_period(year, month_number)
    fields = ["id", "category_id", "date", "periodic", "amount", "status", "explanation"]
    records = {}
    for domain in (
        [
            ["employee_id", "=", employee_id],
            ["category_id", "in", category_ids],
            ["periodic", "=", period_label],
        ],
        [
            ["employee_id", "=", employee_id],
            ["category_id", "in", category_ids],
            ["date", ">=", start],
            ["date", "<=", end],
        ],
    ):
        rows = odoo.rpc(
            "bt_personal_act.reimburse",
            "search_read",
            [domain],
            {"fields": fields, "order": "id"},
        )
        for row in rows:
            records[row["id"]] = row
    return sorted(records.values(), key=lambda row: row["id"])


def build_plan(schedule, year, month_number, sp_url, employee_id, category_ids, currency_id):
    shift_days = schedule["shift_days"]
    wfo_days = sum(len(shift_days[shift]) for shift in ("Shift 1", "Shift 2", "Shift 3"))
    meal_days = len(shift_days["Shift 2"]) + len(shift_days["Shift 3"])
    plans = []
    if wfo_days:
        plans.append(
            {
                "kind": WFO_CATEGORY,
                "category_id": category_ids[WFO_CATEGORY]["id"],
                "days": wfo_days,
                "amount": wfo_days * RATE,
                "explanation": build_wfo_explanation(month_number, shift_days),
                "values": {
                    "category_id": category_ids[WFO_CATEGORY]["id"],
                    "explanation": build_wfo_explanation(month_number, shift_days),
                    "total_wfo": wfo_days,
                    "amount": wfo_days * RATE,
                    "external": False,
                    "is_reimburse_wfo": True,
                    "employee_id": employee_id,
                    "currency_id": currency_id,
                    "type": "D",
                },
            }
        )
    if meal_days:
        explanation = build_meal_explanation(month_number, shift_days)
        plans.append(
            {
                "kind": MEAL_CATEGORY,
                "category_id": category_ids[MEAL_CATEGORY]["id"],
                "days": meal_days,
                "amount": meal_days * RATE,
                "explanation": explanation,
                "values": {
                    "category_id": category_ids[MEAL_CATEGORY]["id"],
                    "explanation": explanation,
                    "total_wfo": 0,
                    "amount": meal_days * RATE,
                    "external": sp_url,
                    "is_reimburse_wfo": False,
                    "employee_id": employee_id,
                    "currency_id": currency_id,
                    "type": "D",
                },
            }
        )
    return plans


def submit_plans(odoo, plans, date_str):
    created = []
    for plan in plans:
        values = dict(plan["values"])
        values["date"] = date_str
        record_id = odoo.rpc("bt_personal_act.reimburse", "create", [values])
        readback = odoo.rpc(
            "bt_personal_act.reimburse",
            "search_read",
            [[["id", "=", record_id]]],
            {
                "fields": [
                    "id",
                    "category_id",
                    "date",
                    "periodic",
                    "amount",
                    "total_wfo",
                    "status",
                    "type",
                    "employee_id",
                    "currency_id",
                    "external",
                    "totalbill_id",
                ],
                "limit": 1,
            },
        )
        created.append(
            {
                "planned": plan,
                "id": record_id,
                "record": readback[0] if readback else None,
            }
        )
    return created


def parse_month(value):
    match = re.match(r"^(\d{4})-(\d{2})$", value)
    if not match:
        raise ToolError("--month must use YYYY-MM format, for example 2026-12.")
    year, month = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12:
        raise ToolError("--month has an invalid month number.")
    return year, month


def parse_date(value):
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ToolError("--date must use YYYY-MM-DD format, for example 2026-12-29.") from exc


def config_path():
    return os.path.expanduser(
        os.environ.get("ERP_REIMBURSE_CONFIG", "~/.config/erp-reimburse/config.json")
    )


def load_config():
    path = config_path()
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ToolError(f"Could not read config {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ToolError(f"Config {path} must be a JSON object.")
    return data


def build_parser():
    parser = argparse.ArgumentParser(
        description=(
            "Preview or submit monthly ERP Transportasi WFO and Meal Allowance "
            "reimbursements from the SharePoint shift schedule."
        )
    )
    parser.add_argument(
        "--month",
        help="Schedule month in YYYY-MM format. Defaults to the month of --date (or today).",
    )
    parser.add_argument(
        "--date",
        help=(
            "Reimburse date in YYYY-MM-DD format. Defaults to today. "
            "It must fall in the schedule month."
        ),
    )
    parser.add_argument(
        "--name",
        help=f"Employee name (default from config, or {DEFAULT_NAME!r}).",
    )
    parser.add_argument("--sheet", help="Workbook sheet name override, for example 'Worksheet Desember'.")
    parser.add_argument(
        "--require-complete",
        action="store_true",
        help="Fail if any day of the schedule month is blank before planning/submitting.",
    )
    parser.add_argument("--cookies", help="Single Netscape cookies.txt containing both sites.")
    parser.add_argument("--sp-cookies", help="Cookies file exported from SharePoint.")
    parser.add_argument("--odoo-cookies", help="Cookies file exported from ERP.")
    parser.add_argument("--sp-url", help="SharePoint workbook share URL (overrides local config).")
    parser.add_argument("--odoo-url", help="ERP base URL (overrides local config).")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help="Preview only (default).")
    action.add_argument("--submit", action="store_true", help="Create the two ERP records.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    return parser


def run(args):
    today = dt.date.today()
    date_value = parse_date(args.date) if args.date else today
    if args.month:
        year, month = parse_month(args.month)
    else:
        year, month = date_value.year, date_value.month
    if date_value > today:
        raise ToolError("--date cannot be later than today.")
    if (date_value.year, date_value.month) != (year, month):
        raise ToolError(
            f"--date {date_value.isoformat()} must fall in the schedule month {year:04d}-{month:02d}. "
            "Pass --date explicitly when processing an older month."
        )

    sp_cookie_path = args.sp_cookies or args.cookies
    odoo_cookie_path = args.odoo_cookies or args.cookies
    if not sp_cookie_path or not odoo_cookie_path:
        raise ToolError(
            "Cookie files are required. Pass --cookies FILE, or --sp-cookies FILE --odoo-cookies FILE. "
            "Export them with the 'Get cookies.txt LOCALLY' browser extension."
        )

    sp_cookies = load_cookies(sp_cookie_path)
    if odoo_cookie_path == sp_cookie_path:
        odoo_cookies = sp_cookies
    else:
        odoo_cookies = load_cookies(odoo_cookie_path)

    config = load_config()
    sp_url = args.sp_url or config.get("sp_url")
    odoo_url = args.odoo_url or config.get("odoo_url")
    employee_name = args.name or config.get("employee_name") or DEFAULT_NAME
    if not sp_url:
        raise ToolError(
            "SharePoint URL is missing. Pass --sp-url or set sp_url in "
            f"{config_path()}."
        )
    if not odoo_url:
        raise ToolError(
            "ERP URL is missing. Pass --odoo-url or set odoo_url in "
            f"{config_path()}."
        )

    sp_http = CookieSession(sp_cookies)
    odoo_http = CookieSession(odoo_cookies)
    odoo = OdooClient(odoo_http, odoo_url)

    workbook_bytes = download_schedule(sp_http, sp_url)
    schedule = parse_schedule(workbook_bytes, year, month, employee_name, args.sheet)
    if args.require_complete:
        last_day = calendar.monthrange(year, month)[1]
        missing = [
            day
            for day in range(1, last_day + 1)
            if not schedule["day_values"].get(day, "").strip()
        ]
        if missing:
            raise ToolError(
                f"Schedule for {year:04d}-{month:02d} is incomplete; blank days: "
                + ", ".join(str(day) for day in missing)
                + ". Wait for the schedule update before submitting."
            )
    employee, categories, currency = resolve_master_data(odoo, employee_name)
    category_ids = {name: categories[name] for name in (WFO_CATEGORY, MEAL_CATEGORY)}
    plans = build_plan(
        schedule,
        year,
        month,
        sp_url,
        employee["id"],
        category_ids,
        currency["id"],
    )

    planned_category_ids = [plan["category_id"] for plan in plans]
    existing = find_existing_records(
        odoo, employee["id"], planned_category_ids, year, month
    )
    next_year, next_month, period_label = expected_period(year, month)

    result = {
        "mode": "submit" if args.submit else "dry-run",
        "schedule": {
            "sheet": schedule["sheet"],
            "month": f"{year:04d}-{month:02d}",
            "employee": employee["name"],
            "employee_id": employee["id"],
            "employee_row": schedule["employee_row"],
            "shift_days": schedule["shift_days"],
            "other": schedule["other"],
        },
        "date": date_value.isoformat(),
        "expected_period": period_label,
        "planned": [
            {
                "category": plan["kind"],
                "category_id": plan["category_id"],
                "days": plan["days"],
                "amount": plan["amount"],
                "explanation": plan["explanation"],
            }
            for plan in plans
        ],
        "existing": [
            {
                "id": row["id"],
                "category": row["category_id"][1] if row.get("category_id") else None,
                "date": row.get("date"),
                "periodic": row.get("periodic"),
                "amount": row.get("amount"),
                "status": row.get("status"),
            }
            for row in existing
        ],
        "created": [],
    }

    if not plans:
        result["message"] = "No working shifts found for this month; nothing to submit."
    if args.submit and plans and existing:
        raise ToolError(
            "Existing ERP record(s) already found for this month: "
            + ", ".join(
                f"#{row['id']} {row['category_id'][1]} ({row.get('periodic')})"
                for row in existing
            )
            + ". Refusing to create duplicates. Open the ERP to check them."
        )
    if args.submit and plans and not existing:
        created = submit_plans(odoo, plans, date_value.isoformat())
        result["created"] = [
            {
                "id": item["id"],
                "category": item["planned"]["kind"],
                "periodic": (item["record"] or {}).get("periodic"),
                "amount": (item["record"] or {}).get("amount"),
                "status": (item["record"] or {}).get("status"),
                "record": item["record"],
            }
            for item in created
        ]

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return result

    print(f"Schedule: {schedule['sheet']} ({year:04d}-{month:02d})")
    print(f"Employee: {employee['name']} (id {employee['id']}, row {schedule['employee_row']})")
    print(f"Date: {date_value.isoformat()} (server period expected: {period_label})")
    print()
    print("Shift counts:")
    for shift in ("Shift 1", "Shift 2", "Shift 3"):
        days = schedule["shift_days"][shift]
        print(f"  {shift}: {len(days)} day(s) ({_join_days(days) or '-'})")
    if schedule["other"]:
        other_text = ", ".join(f"{key}={value}" for key, value in sorted(schedule["other"].items()))
        print(f"  Other: {other_text}")
    print()
    print("Reimbursements:")
    for plan in plans:
        print(f"  {plan['kind']}: {plan['days']} day(s) x Rp{RATE:,} = Rp{plan['amount']:,}")
    if not plans:
        print("  (none)")
    print()
    if existing:
        print("Existing ERP records for this month:")
        for row in existing:
            category_name = row["category_id"][1] if row.get("category_id") else "?"
            print(
                f"  #{row['id']} {category_name} date={row.get('date')} "
                f"period={row.get('periodic')} amount={row.get('amount')} "
                f"status={row.get('status')}"
            )
        print()
    if args.submit:
        if result["created"]:
            print("Created ERP records:")
            for item in result["created"]:
                print(
                    f"  #{item['id']} {item['category']} period={item['periodic']} "
                    f"amount={item['amount']} status={item['status']}"
                )
        elif plans:
            print("No records created (existing records found).")
        else:
            print("No records created (no working shifts).")
    else:
        print("Dry run only. No ERP changes made. Use --submit to create the records.")
    return result


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        run(args)
    except ToolError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
