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

    # Publish only the static website payload. Never copy repository tooling,
    # tests, plans, or CI configuration into the public Pages artifact.
    for item in ROOT.iterdir():
        if item.is_file() and item.suffix.lower() == ".html":
            shutil.copy2(item, OUTPUT / item.name)
        elif item.is_dir() and item.name in {"assets", "data", "vendor"}:
            shutil.copytree(item, OUTPUT / item.name, ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", ".DS_Store"
            ))
        elif item.is_file() and item.name in {"rss.xml", "robots.txt", "sitemap.xml", "CNAME"}:
            shutil.copy2(item, OUTPUT / item.name)

    required = (
        OUTPUT / "index.html",
        OUTPUT / "mklab-stock-status.html",
        OUTPUT / "assets" / "css" / "mklab-theme.css",
        OUTPUT / "assets" / "js" / "mklab-core.js",
        OUTPUT / "data" / "stocks.json",
    )
    missing = [str(path.relative_to(OUTPUT)) for path in required if not path.is_file()]
    if missing:
        raise SystemExit("Pages website payload is incomplete: " + ", ".join(missing))
    forbidden = ("scripts", "skills", "tests", "docs", ".github")
    leaked = [name for name in forbidden if (OUTPUT / name).exists()]
    if leaked:
        raise SystemExit("Non-website repository content found in Pages output: " + ", ".join(leaked))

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
    if re.search(r"\bconst\s+ADMIN_PASSWORD\s*=", html):
        raise SystemExit("Build output unexpectedly contains a hard-coded ADMIN_PASSWORD.")
    if "assets/admin-auth.json" not in html:
        raise SystemExit("Status page does not load the generated verifier.")
    print(f"Built Pages site at {OUTPUT}; generated salted verifier ({ITERATIONS} PBKDF2 iterations).")


if __name__ == "__main__":
    main()
