#!/usr/bin/env python3
"""Nouride-friendly runner for weekly schedule checks and end-of-month filing."""

from __future__ import annotations

import argparse
import calendar
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

import erp_reimburse as tool

DEFAULT_CONFIG = "/srv/nouride/.nouride/workspace/shared/erp-reimburse/config.json"
DEFAULT_SNAPSHOT_DIR = "/srv/nouride/.nouride/workspace/shared/erp-reimburse/snapshots"
JAKARTA = ZoneInfo("Asia/Jakarta")


def load_config(path):
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise RuntimeError(f"Config {path} must be a JSON object.")
    for key in ("sp_url", "odoo_url"):
        if not data.get(key):
            raise RuntimeError(f"Config {path} is missing {key}.")
    return data


def refresh_sessions(config):
    remote_host = config.get("remote_host")
    helper = config.get("remote_refresh_helper")
    if not remote_host or not helper:
        return
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
        remote_host,
        "python3",
        helper,
        "--erp-url",
        config["odoo_url"],
        "--sp-url",
        config["sp_url"],
    ]
    proc = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "unknown error").strip()
        raise RuntimeError("Could not refresh browser sessions: " + detail[-400:])


def extract_cookies(config):
    """Fetch fresh cookies from the configured browser host via ssh."""
    remote_host = config.get("remote_host")
    helper = config.get("remote_cookie_helper")
    if not remote_host or not helper:
        raise RuntimeError("Config needs remote_host and remote_cookie_helper.")
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
        remote_host,
        "python3",
        helper,
        "--url",
        config["sp_url"],
        "--url",
        config["odoo_url"],
    ]
    proc = subprocess.run(command, capture_output=True, text=True, timeout=90)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "unknown error").strip()
        raise RuntimeError("Could not export browser cookies: " + detail[-400:])
    if not proc.stdout.startswith("# Netscape HTTP Cookie File"):
        raise RuntimeError("Cookie export did not return a Netscape cookie file.")
    handle = tempfile.NamedTemporaryFile(
        "w", prefix="erp-reimburse-cookies-", suffix=".txt", delete=False
    )
    try:
        handle.write(proc.stdout)
        handle.close()
        os.chmod(handle.name, 0o600)
    except Exception:
        handle.close()
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise
    return handle.name


def run_tool(config, cookie_path, extra_args):
    tool_path = Path(__file__).with_name("erp_reimburse.py")
    command = [
        sys.executable,
        str(tool_path),
        "--cookies",
        cookie_path,
        "--sp-url",
        config["sp_url"],
        "--odoo-url",
        config["odoo_url"],
    ]
    if config.get("employee_name"):
        command.extend(["--name", config["employee_name"]])
    command.extend(extra_args)
    return subprocess.run(command, capture_output=True, text=True, timeout=180)


def summarize_schedule(schedule, year, month):
    work = schedule["shift_days"]
    wfo = sum(len(work[shift]) for shift in ("Shift 1", "Shift 2", "Shift 3"))
    meal = len(work["Shift 2"]) + len(work["Shift 3"])
    last_day = calendar.monthrange(year, month)[1]
    day_values = schedule["day_values"]
    filled_days = [
        day for day in range(1, last_day + 1) if str(day_values.get(day, "")).strip()
    ]
    blanks = [
        day for day in range(1, last_day + 1) if not str(day_values.get(day, "")).strip()
    ]
    last_filled = max(filled_days) if filled_days else 0
    return {
        "month": f"{year:04d}-{month:02d}",
        "sheet": schedule["sheet"],
        "wfo_days": wfo,
        "meal_days": meal,
        "last_filled_day": last_filled,
        "blank_days": blanks,
        "shift_days": work,
        "other": schedule["other"],
    }


def check_schedule(config, snapshot_dir):
    refresh_sessions(config)
    cookie_path = extract_cookies(config)
    try:
        cookies = tool.load_cookies(cookie_path)
        http = tool.CookieSession(cookies)
        workbook = tool.download_schedule(http, config["sp_url"])
    finally:
        try:
            os.unlink(cookie_path)
        except OSError:
            pass

    today = dt.datetime.now(JAKARTA).date()
    schedule_year = config.get("schedule_year")
    sheets = tool.read_workbook_sheets(workbook)
    month_numbers = {name.casefold(): number for number, name in enumerate(tool.INDONESIAN_MONTHS) if name}
    targets = []
    for sheet_name in sheets:
        lowered = sheet_name.casefold()
        matched = None
        for month_name, month_number in month_numbers.items():
            if month_name in lowered:
                matched = month_number
                break
        if not matched:
            continue
        if schedule_year:
            year = int(schedule_year)
        else:
            year = today.year if matched >= today.month else today.year + 1
        targets.append((year, matched, sheet_name))
    if not targets:
        raise RuntimeError("No monthly sheets found in workbook: " + ", ".join(sheets))

    Path(snapshot_dir).mkdir(parents=True, exist_ok=True)
    changed_summaries = []
    for year, month, sheet_name in sorted(targets):
        schedule = tool.parse_schedule(
            workbook,
            year,
            month,
            config.get("employee_name") or tool.DEFAULT_NAME,
            explicit_sheet=sheet_name,
        )
        summary = summarize_schedule(schedule, year, month)
        hash_input = json.dumps(summary, sort_keys=True, ensure_ascii=False).encode()
        digest = hashlib.sha256(hash_input).hexdigest()
        snapshot_path = Path(snapshot_dir) / f"{year:04d}-{month:02d}.json"
        old_digest = None
        if snapshot_path.exists():
            try:
                old_digest = json.loads(snapshot_path.read_text()).get("digest")
            except (OSError, ValueError):
                old_digest = None
        if old_digest != digest:
            snapshot_path.write_text(
                json.dumps({"digest": digest, **summary}, indent=2) + "\n"
            )
            changed_summaries.append(summary)

    for summary in changed_summaries:
        blanks = summary["blank_days"]
        blank_text = f", {len(blanks)} blank day(s)" if blanks else ""
        print(
            f"Schedule updated for {summary['month']} "
            f"(sheet {summary['sheet']}): "
            f"Transportasi WFO {summary['wfo_days']} day(s), "
            f"Meal Allowance {summary['meal_days']} day(s), "
            f"last filled day {summary['last_filled_day']}{blank_text}."
        )
    return 0


def submit_reimbursement(config):
    now = dt.datetime.now(JAKARTA)
    schedule_year = config.get("schedule_year")
    if schedule_year and now.year != int(schedule_year):
        return 0
    last_day = calendar.monthrange(now.year, now.month)[1]
    if now.day != last_day:
        return 0
    refresh_sessions(config)
    cookie_path = extract_cookies(config)
    try:
        extra = [
            "--month",
            f"{now.year:04d}-{now.month:02d}",
            "--date",
            now.date().isoformat(),
            "--submit",
            "--require-complete",
            "--json",
        ]
        proc = run_tool(config, cookie_path, extra)
    finally:
        try:
            os.unlink(cookie_path)
        except OSError:
            pass
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        print(detail, file=sys.stderr)
        return proc.returncode
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        print(proc.stdout.strip(), file=sys.stderr)
        return 1
    created = result.get("created") or []
    if not created:
        print(result.get("message") or "No reimbursement records were created.")
        return 0
    print(f"Reimbursement submitted for {result['date']} ({result['expected_period']}):")
    for item in created:
        print(
            f"- {item['category']}: #{item['id']}, amount {item['amount']}, "
            f"period {item['periodic']}, status {item['status']}"
        )
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["check", "submit"])
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--snapshot-dir", default=DEFAULT_SNAPSHOT_DIR)
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        if args.mode == "check":
            return check_schedule(config, args.snapshot_dir)
        return submit_reimbursement(config)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
