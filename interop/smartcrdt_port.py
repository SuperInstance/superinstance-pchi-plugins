"""A bridge's log as SmartCRDT objects, for tools that speak those: `python interop/smartcrdt_port.py show.jsonl`.

Needs `pip install '.[smartcrdt]'`. The bridge itself does not.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

from smartcrdt import GSet, LWWRegister, VectorClock

from pchi_smartcrdt_bridge.log import ShowLog


def to_smartcrdt(log: ShowLog) -> tuple[GSet, dict[str, LWWRegister], VectorClock]:
    """The changes, what each key was last given, and what the log has seen. Merge them as SmartCRDT does."""
    registers: dict[str, LWWRegister] = {}
    for op in map(json.loads, log.ops):
        origin, _, stamp, key, value = op
        one: LWWRegister = LWWRegister()
        one.set(value, timestamp=stamp, node=origin)
        registers.setdefault(key, LWWRegister()).merge(one)
    return GSet.from_dict({"elements": log.ops}), registers, VectorClock.from_dict(log.clock)


def main(path: str) -> None:
    with tempfile.TemporaryDirectory() as d:  # Opening a log takes it into use, so work on a copy.
        copy = shutil.copy2(path, Path(d) / "log")
        log = ShowLog("port", Path(copy), stale_after=float("inf"))
        ops, registers, clock = to_smartcrdt(log)
        log.close()
    print(json.dumps({"ops": ops.to_dict(), "registers": {k: r.to_dict() for k, r in sorted(registers.items())}, "clock": clock.to_dict()}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main(*sys.argv[1:])
