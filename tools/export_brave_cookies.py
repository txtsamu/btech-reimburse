#!/usr/bin/env python3
"""Export cookies from a local Brave profile as Netscape cookies.txt on stdout."""

from __future__ import annotations

import argparse
import hashlib
import os
import sqlite3
import subprocess
import sys
import urllib.parse


def matches_host(cookie_domain, target_host):
    domain = cookie_domain.lower().lstrip(".")
    return target_host == domain or target_host.endswith("." + domain)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Export Brave cookies as Netscape cookies.txt to stdout."
    )
    parser.add_argument(
        "--db",
        default=os.path.expanduser("~/.config/BraveSoftware/Brave-Browser/Default/Cookies"),
        help="Path to Brave's Cookies SQLite database.",
    )
    parser.add_argument(
        "--url",
        action="append",
        default=[],
        help="Only export cookies matching this URL's host. Repeat for multiple sites.",
    )
    parser.add_argument(
        "--keyring-application",
        default="brave",
        help="libsecret application name holding the browser encryption secret.",
    )
    args = parser.parse_args(argv)

    target_hosts = set()
    for url in args.url:
        parsed = urllib.parse.urlsplit(url)
        if parsed.hostname:
            target_hosts.add(parsed.hostname.lower())

    try:
        from Crypto.Cipher import AES
        from Crypto.Protocol.KDF import PBKDF2
    except ImportError as exc:
        raise SystemExit("pycryptodome is required (python package: Crypto).") from exc

    if not os.path.isfile(args.db):
        raise SystemExit(f"Brave cookie database not found: {args.db}")

    try:
        secret = subprocess.check_output(
            ["secret-tool", "lookup", "application", args.keyring_application],
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(
            "Could not read the browser key from the system keyring. "
            "Log in to the desktop session where Brave is running."
        ) from exc
    if not secret:
        raise SystemExit("Empty keyring secret for Brave.")

    key = PBKDF2(secret, b"saltysalt", 16, count=1)
    iv = b" " * 16
    connection = sqlite3.connect(
        "file:" + urllib.parse.quote(args.db, safe="/") + "?mode=ro", uri=True
    )
    try:
        rows = connection.execute(
            "select host_key, name, path, expires_utc, is_secure, is_httponly, "
            "value, encrypted_value from cookies"
        ).fetchall()
    finally:
        connection.close()

    lines = ["# Netscape HTTP Cookie File"]
    for host, name, path, expires_utc, secure, httponly, value, encrypted in rows:
        if target_hosts and not any(matches_host(host, target) for target in target_hosts):
            continue
        if not value and encrypted:
            if encrypted[:3] not in (b"v10", b"v11"):
                continue
            try:
                plain = AES.new(key, AES.MODE_CBC, iv).decrypt(encrypted[3:])
                padding = plain[-1]
                if padding < 1 or padding > 16:
                    continue
                plain = plain[:-padding]
                host_hash = hashlib.sha256(host.encode()).digest()
                if plain[:32] == host_hash:
                    plain = plain[32:]
                value = plain.decode("utf-8", "replace")
            except Exception:
                continue
        unix_expiry = int(expires_utc / 1_000_000 - 11644473600) if expires_utc else 0
        include_subdomains = "TRUE" if host.startswith(".") else "FALSE"
        prefix = "#HttpOnly_" if httponly else ""
        lines.append(
            "\t".join(
                [
                    prefix + host,
                    include_subdomains,
                    path,
                    "TRUE" if secure else "FALSE",
                    str(unix_expiry),
                    name,
                    value,
                ]
            )
        )

    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
