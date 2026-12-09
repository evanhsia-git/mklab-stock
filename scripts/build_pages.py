#!/usr/bin/env python3
"""Build the static GitHub Pages site and generate a public PBKDF2 verifier.

The verifier is not server-side access control. It only gates the download UI.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(os.environ.get("PAGES_OUTPUT_DIR", ROOT.parent / (ROOT.name + "-pages-site"))).resolve()
ITERATIONS = 600_000
SALT_BYTES = 16
KEY_BYTES = 32


def main() -> None:
    password = os.environ.get("ADMIN_PASSWORD", "")
    if len(password) < 12:
        raise SystemExit("ADMIN_PASSWORD must be set and contain at least 12 characters.")

    if OUTPUT == ROOT or ROOT in OUTPUT.parents:
        raise SystemExit("PAGES_OUTPUT_DIR must not be the repository root or a child of it.")

    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    OUTPUT.mkdir(parents=True)

    ignored = shutil.ignore_patterns(
        ".git", ".github", ".venv", "venv", "__pycache__", "_site",
        ".pytest_cache", ".mypy_cache", "*.pyc",
    )
    for item in ROOT.iterdir():
        if item.name in {".git", ".github", ".venv", "venv", "__pycache__", "_site"}:
            continue
        target = OUTPUT / item.name
        if item.is_dir():
            shutil.copytree(item, target, ignore=ignored)
        elif item.is_file():
            shutil.copy2(item, target)

    salt = secrets.token_bytes(SALT_BYTES)
    verifier = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, ITERATIONS, dklen=KEY_BYTES
    )
    auth = {
        "algorithm": "PBKDF2-HMAC-SHA256",
        "iterations": ITERATIONS,
        "salt": salt.hex(),
        "verifier": verifier.hex(),
    }
    auth_path = OUTPUT / "assets" / "admin-auth.json"
    auth_path.parent.mkdir(parents=True, exist_ok=True)
    auth_path.write_text(json.dumps(auth, separators=(",", ":")) + "\n", encoding="utf-8")
    (OUTPUT / ".nojekyll").touch()

    html = (OUTPUT / "mklab-stock-status.html").read_text(encoding="utf-8")
    if re.search(r"\\bconst\\s+ADMIN_PASSWORD\\s*=", html):
        raise SystemExit("Build output unexpectedly contains a hard-coded ADMIN_PASSWORD.")
    if "assets/admin-auth.json" not in html:
        raise SystemExit("Status page does not load the generated verifier.")
    print(f"Built Pages site at {OUTPUT}; generated salted verifier ({ITERATIONS} PBKDF2 iterations).")


if __name__ == "__main__":
    main()
