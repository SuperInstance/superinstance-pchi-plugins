"""A second record of a governance chain, kept somewhere else while the show runs.

A verifier can say that every receipt in an export is genuine. It cannot say what is no longer in the export. A witness
can: it writes down how long the chain was and a hash of all of it, every time it grows. Compared afterwards, an export
that has lost, gained, changed or reordered anything the witness saw does not match.

Keep the witness on a machine the conductor's operator cannot write to. It is only as independent as that.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Iterator, Optional


def heads(receipts: list[dict[str, Any]]) -> Iterator[str]:
    """After each receipt, a hash of everything so far: whole receipts, every field, in order."""
    h = ""
    for r in receipts:
        h = hashlib.sha256((h + json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=False)).encode()).hexdigest()
        yield h


def read(path: Path) -> list[dict[str, Any]]:
    out = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        try:
            e = json.loads(line)
            out.append({"key": e["key"], "count": e["count"], "head": e["head"], "seen": e["seen"]})
        except (ValueError, KeyError, TypeError):
            if i != len(lines) - 1:  # A crash can tear the last line. Anywhere else, somebody has been at it.
                raise ValueError(f"{path}: line {i + 1} is damaged")
    return out


def compare(export: dict[str, Any], path: Path) -> list[str]:
    """What the witness saw that this export contradicts."""
    seen = read(path)
    if not seen:
        return [f"{path} is empty: the witness saw nothing"]
    now = list(heads(export["receipts"]))
    when = lambda e: time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(e["seen"]))  # noqa: E731
    for e in seen:
        if e["key"] != export["verifying_key"]:
            return [f"the witness watched a chain signed with {e['key']}, and this one is signed with {export['verifying_key']}"]
        if e["count"] > len(now):
            return [f"at {when(e)} the witness saw {e['count']} receipts, and this export has {len(now)}"]
        if now[e["count"] - 1] != e["head"]:
            return [f"the first {e['count']} receipts are not the ones the witness saw at {when(e)}"]
    return []


class Witness:
    def __init__(self, path: Path):
        self.path = path
        self.last: Optional[dict[str, Any]] = None
        if path.exists():
            entries = read(path)
            self.last = entries[-1] if entries else None
            good = "".join(json.dumps(e) + "\n" for e in entries)
            if good != path.read_text(encoding="utf-8"):  # drop a torn last line before appending after it
                path.write_text(good, encoding="utf-8")

    def see(self, export: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Record the chain if it has grown. Raises if it no longer contains what was seen before."""
        if self.last and (wrong := compare(export, self.path)):
            raise ValueError(wrong[0])
        n = len(export["receipts"])
        if n == (self.last["count"] if self.last else 0):
            return None
        self.last = {"key": export["verifying_key"], "count": n, "head": list(heads(export["receipts"]))[-1], "seen": int(time.time())}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(self.last) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return self.last


def watch(base: str, what: str, path: Path, every: float) -> None:
    from .post_show import fetch

    w, up = Witness(path), True
    print(f"witnessing {base} in {path}" + (f", from receipt {w.last['count']}" if w.last else ""), flush=True)
    try:
        while True:
            try:
                export = json.loads(fetch(base, what))
            except SystemExit as e:  # A conductor that restarts keeps its chain, so wait for it.
                if up:
                    print(f"no answer: {e}", flush=True)
                up = False
            else:
                up = True
                if e := w.see(export):
                    print(f"{e['count']} receipt(s), {e['head'][:16]}", flush=True)
            time.sleep(every)
    except KeyboardInterrupt:
        pass
    except ValueError as e:
        raise SystemExit(f"THE CHAIN HAS CHANGED: {e}. The record in {path} is left as it was")
