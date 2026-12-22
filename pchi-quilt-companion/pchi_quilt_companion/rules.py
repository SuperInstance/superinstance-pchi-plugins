"""Reads a rule file far enough to draw it: which rule guards which state, and what it looks at.

Display only. The conductor's verdict is the conductor's; a file it accepts but this cannot read is left off the canvas
and said so.
"""

from __future__ import annotations

import re
from typing import Any

TERM = re.compile(r'(\S+)\s*(==|!=|>=|<=|>|<)\s*("[^"]*"|\S+)')
RULE = re.compile(r"^if\s+(.*?)\s*\bthen\s*$(.*?)^\s*end\s*$", re.M | re.S)
ACTION = re.compile(r'^\s*(deny|escalate|evolve)\((.*)\)\s*$', re.M)


def parse(text: str, names: dict[str, Any]) -> list[dict[str, Any]]:
    text = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    out = []
    # Numbered in file order, which is how the conductor names them in its receipts.
    for i, m in enumerate(RULE.finditer(text), 1):
        terms, connectors, cond, pos = [], [], " ".join(m[1].split()), 0
        while t := TERM.match(cond, pos):
            v = t[3]
            terms.append({"path": t[1], "op": t[2], "value": v[1:-1] if v[0] == '"' else v == "true" if v in ("true", "false") else float(v)})
            pos = t.end()
            if c := re.compile(r"\s+(and|or)\s+").match(cond, pos):
                connectors.append(c[1])
                pos = c.end()
        if pos != len(cond) or not terms:
            raise ValueError(f"rule {i}: cannot read `{cond}`")
        a = ACTION.search(m[2])
        name = f"rule_{i}"
        out.append({"rule": name, "label": names.get(name, {}).get("invariant", name), "terms": terms, "connectors": connectors,
                    "action": a[1] if a else "none", "message": "" if not a else f"Evolves {a[2]}" if a[1] == "evolve" else a[2].strip('"')})
    return out
