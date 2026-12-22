"""After the show: pull the governance export, keep it, and have PCHI's own verifier check it offline."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from pchi_common import basic_auth

from .witness import compare


def verifier() -> Path:
    root = os.environ.get("PCHI_STUDIO_DIR")
    if not root:
        raise SystemExit("set PCHI_STUDIO_DIR to a pchi-studio checkout: its scripts/verify_governance_chain.py does the checking")
    p = Path(root) / "scripts" / "verify_governance_chain.py"
    if not p.is_file():
        raise SystemExit(f"{p} is not there")
    return p


def fetch(base: str, what: str) -> bytes:
    headers = {}
    if what == "conductor" and (pw := os.environ.get("PCHI_DASHBOARD_PASSWORD")):
        headers["Authorization"] = basic_auth(pw)
    if what == "runtime" and (t := os.environ.get("PCHI_TOKEN")):
        headers["Authorization"] = f"Bearer {t}"
    try:
        with urllib.request.urlopen(urllib.request.Request(base.rstrip("/") + "/governance/export", headers=headers), timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{base}: {e.code}" + (" (set PCHI_DASHBOARD_PASSWORD, or PCHI_TOKEN for a runtime)" if e.code == 401 else ""))
    except OSError as e:
        raise SystemExit(f"{base}: {e}")


def verify(export: Path, expect_key: Optional[str] = None, rules_map: Optional[Path] = None, witness: Optional[Path] = None) -> dict[str, Any]:
    """The verifier's verdict plus what it does not look at. `ok` needs both."""
    problems: list[str] = []
    data = json.loads(export.read_bytes())
    receipts = data.get("receipts") or []
    r = subprocess.run([sys.executable, str(verifier()), str(export)], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if r.returncode:
        problems.append((r.stderr or r.stdout).strip())
    if not receipts:
        problems.append("the export is empty: the verifier passes it, but there is nothing in it to verify")
    # The export brings its own key, so on its own it proves only that whoever signed it is whoever signed it.
    key = data.get("verifying_key")
    if expect_key and key != expect_key.strip():
        problems.append(f"signed with {key}, expected {expect_key.strip()}")
    if witness:
        problems += compare(data, witness)
    times = [x["created_unix_ms"] for x in receipts]
    if any(b < a for a, b in zip(times, times[1:])):
        problems.append("receipt times go backwards")
    names = json.loads(rules_map.read_text())["rules"] if rules_map else {}
    by = Counter((x["gate_state"], names.get(x["rule_name"], {}).get("invariant", x["rule_name"]), x["message"]) for x in receipts)
    return {"ok": not problems, "export": str(export), "receipts": len(receipts), "verifying_key": key, "key_pinned": bool(expect_key), "witnessed": bool(witness), "problems": problems,
            "decisions": [{"gate": g, "rule": n, "message": m, "times": c} for (g, n, m), c in by.most_common()]}


def hook(base: str, what: str, out_dir: Path, expect_key: Optional[str], rules_map: Optional[Path], witness: Optional[Path] = None) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"governance-{what}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    path.write_bytes(fetch(base, what))
    return verify(path, expect_key, rules_map, witness)
