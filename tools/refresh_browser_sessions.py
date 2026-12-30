#!/usr/bin/env python3
"""Refresh browser sessions for the configured schedule and ERP via browse CLI."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time


def browse(args, timeout=60):
    proc = subprocess.run(
        ["browse"] + args, capture_output=True, text=True, timeout=timeout
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip() or "browse failed")
    return proc.stdout


def status():
    return json.loads(browse(["status", "--json"], timeout=20))


def ensure_browser(args):
    try:
        current = status()
        if current.get("connected"):
            return
    except Exception:
        current = None

    browser_command = args.browser_command or shutil.which("brave-browser")
    if not browser_command:
        raise RuntimeError("Browser is not connected and no browser command was found.")
    env = os.environ.copy()
    env["DISPLAY"] = args.display
    env["WAYLAND_DISPLAY"] = args.wayland_display
    env["XDG_RUNTIME_DIR"] = args.xdg_runtime_dir
    subprocess.Popen(
        [browser_command, "--no-first-run", "--start-minimized"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )
    deadline = time.time() + args.wait_seconds
    while time.time() < deadline:
        time.sleep(1)
        try:
            if status().get("connected"):
                return
        except Exception:
            pass
    raise RuntimeError("Browser did not connect to the browse relay in time.")


def close_tab(tab):
    if tab is None:
        return
    try:
        browse(["tabs", "close", "--tab", str(tab)], timeout=20)
    except Exception:
        pass


def refresh_erp(url, args):
    nav = json.loads(browse(["navigate", url, "--group", "erp-reimburse-refresh"]))
    tab = nav.get("tab")
    try:
        snapshot = browse(["snapshot", "--tab", str(tab)])
        match = re.search(r"Login with Microsoft.*?\[ref=(e\d+)\]", snapshot)
        if match:
            clicked = browse(["click", match.group(1), "--tab", str(tab)])
            clicked_data = json.loads(clicked)
            final_url = clicked_data.get("url", "")
            if "login.microsoftonline.com" in final_url or "/web/login" in final_url:
                raise RuntimeError(
                    "ERP login needs a manual sign-in in the browser; automated SSO did not complete."
                )
            time.sleep(1)
        elif "login.microsoftonline.com" in nav.get("url", ""):
            raise RuntimeError("ERP redirected to Microsoft login; manual sign-in is needed.")
    finally:
        close_tab(tab)


def refresh_sharepoint(url, args):
    nav = json.loads(browse(["navigate", url, "--group", "erp-reimburse-refresh"]))
    tab = nav.get("tab")
    try:
        final_url = nav.get("url", "")
        title = nav.get("title", "")
        if "login.microsoftonline.com" in final_url or title.strip() == "Sign in to your account":
            snapshot = browse(["snapshot", "--tab", str(tab)])
            if "Sign in to your account" in snapshot or "login.microsoftonline.com" in final_url:
                raise RuntimeError(
                    "SharePoint login needs a manual sign-in in the browser."
                )
        time.sleep(1)
    finally:
        close_tab(tab)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--erp-url", default="")
    parser.add_argument("--sp-url", default="")
    parser.add_argument("--display", default=os.environ.get("DISPLAY", ":1"))
    parser.add_argument(
        "--wayland-display",
        default=os.environ.get("WAYLAND_DISPLAY", "wayland-1"),
    )
    parser.add_argument(
        "--xdg-runtime-dir",
        default=os.environ.get("XDG_RUNTIME_DIR", "/run/user/1000"),
    )
    parser.add_argument("--browser-command")
    parser.add_argument("--wait-seconds", type=int, default=30)
    args = parser.parse_args(argv)

    try:
        ensure_browser(args)
        if args.erp_url:
            refresh_erp(args.erp_url, args)
        if args.sp_url:
            refresh_sharepoint(args.sp_url, args)
        time.sleep(2)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
