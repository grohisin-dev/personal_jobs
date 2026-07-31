#!/usr/bin/env python3
"""Prompt for a password and emit a Cloudflare-compatible PBKDF2 hash."""

import getpass
import hashlib
import secrets


password = getpass.getpass("New Cloudflare password: ")
confirmation = getpass.getpass("Confirm password: ")
if len(password) < 8:
    raise SystemExit("Password must contain at least 8 characters.")
if password != confirmation:
    raise SystemExit("Passwords do not match.")
salt = secrets.token_bytes(16)
digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)
print(f"{salt.hex()}:{digest.hex()}")
