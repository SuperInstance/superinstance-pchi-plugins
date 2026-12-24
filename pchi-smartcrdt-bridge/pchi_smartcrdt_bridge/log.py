"""The replicated log: a grow-only set of show-state changes, read through last-writer-wins registers.

An op is `[origin, seq, stamp, key, value]`. Keys are `plan`, `current` and `readiness/<department>`. The set only
grows and each register keeps the op with the highest (stamp, origin), so any two bridges holding the same ops read the
same show, whatever order the ops arrived in and however often.

`stamp` is a hybrid logical clock: wall-clock milliseconds, pushed past anything already seen. A change made after
seeing another always beats it, even from a machine whose clock is behind; only changes made while the peers could not
see each other are settled by wall clock, so conductors should run NTP.

These are the same data types as in SmartCRDT, and `interop/` checks that they agree and shows how to hand a log over.
The bridge needs so little of them that it carries its own.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Iterable, NamedTuple, Optional

STALE_AFTER = 12 * 3600


def _valid_value(key: str, v: Any) -> bool:
    text = lambda x: x is None or isinstance(x, str)  # noqa: E731
    if not isinstance(v, dict):
        return False
    if key == "plan":
        return text(v.get("show")) and isinstance(v.get("states"), list) and bool(v["states"]) and all(isinstance(s, str) and s for s in v["states"])
    if key == "current":
        return isinstance(v.get("state"), str) and bool(v["state"]) and text(v.get("next_state"))
    return key.startswith("readiness/") and len(key) > 10 and v.get("status") in ("ready", "degraded", "not_ready") and text(v.get("detail"))


def _valid(op: Any) -> bool:
    return (isinstance(op, list) and len(op) == 5 and isinstance(op[0], str) and bool(op[0])
            and all(type(n) is int and n > 0 for n in op[1:3]) and isinstance(op[3], str) and _valid_value(op[3], op[4]))


class Register(NamedTuple):
    """The change that a key was last given, and who gave it when."""

    stamp: int
    origin: str
    value: Any

    def rank(self) -> tuple:
        # Two changes with one stamp from one origin still have to be settled the same way everywhere.
        return self.stamp, self.origin, repr(self.value)


class ShowLog:
    def __init__(self, node: str, path: Optional[Path] = None, stale_after: float = STALE_AFTER):
        self.node = node
        self.path = path
        self.ops: set[str] = set()
        self.clock: dict[str, int] = {}
        self.registers: dict[str, Register] = {}
        self._by_origin: dict[str, list[list]] = {}
        self._last = 0
        self._file = None
        # New with every log file, so a bridge that lost its log cannot reuse sequence numbers its peers already hold.
        self.origin = f"{node}#{uuid.uuid4().hex[:8]}"
        self.archived: Optional[Path] = None
        if path:
            self._open(path, stale_after)

    def _open(self, path: Path, stale_after: float) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        good = 0
        if path.exists():
            if time.time() - path.stat().st_mtime > stale_after:
                # Last night's FINALE must not be replayed into tonight's empty conductor.
                self.archived = path.with_name(f"{path.name}.{int(path.stat().st_mtime)}")
                path.rename(self.archived)
            else:
                for line in path.read_bytes().splitlines(keepends=True):
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        break  # A crash mid-write tears the last line. Everything before it stands.
                    if not line.endswith(b"\n"):
                        break
                    good += len(line)
                    if isinstance(entry, dict):
                        self.origin = entry["origin"]
                    else:
                        self._add(entry)
                os.truncate(path, good)
        self._file = open(path, "a", encoding="utf-8")
        if not good:
            self._write({"origin": self.origin})

    def _write(self, entry: Any) -> None:
        if self._file:
            self._file.write(json.dumps(entry, separators=(",", ":")) + "\n")
            self._file.flush()
            os.fsync(self._file.fileno())

    def _add(self, op: Any) -> bool:
        if not _valid(op):
            return False
        origin, seq, stamp, key, value = op
        # In order and without gaps, or the clock would claim ops this log does not hold.
        if seq != self.clock.get(origin, 0) + 1:
            return False
        self.clock[origin] = seq
        self.ops.add(json.dumps(op, sort_keys=True))
        self._by_origin.setdefault(origin, []).append(op)
        self._last = max(self._last, stamp)
        incoming, held = Register(stamp, origin, value), self.registers.get(key)
        if held is None or incoming.rank() > held.rank():
            self.registers[key] = incoming
        return True

    def record(self, key: str, value: Any, wall_ms: Optional[int] = None) -> list:
        """A change seen on this node's own conductor. `wall_ms` dates one that happened while nobody was watching."""
        stamp = wall_ms if wall_ms is not None else max(int(time.time() * 1000), self._last + 1)
        op = [self.origin, self.clock.get(self.origin, 0) + 1, max(1, stamp), key, value]
        if not self._add(op):
            raise ValueError(f"not a show-state change: {key} {value}")
        self._write(op)
        return op

    def merge(self, ops: Iterable[Any]) -> int:
        """Ops from a peer. Returns how many were new."""
        n = 0
        for op in ops:
            if self._add(op):
                self._write(op)
                n += 1
        return n

    def missing_from(self, clock: dict[str, int]) -> list[list]:
        """What a peer with this clock has not seen, in the order it must be given."""
        return [op for origin, ops in self._by_origin.items() for op in ops[clock.get(origin, 0):]]

    def get(self, key: str) -> Any:
        r = self.registers.get(key)
        return r.value if r else None

    def stamp(self, key: str) -> tuple[int, str]:
        r = self.registers.get(key)
        return (r.stamp, r.origin) if r else (0, "")

    def departments(self) -> list[str]:
        return sorted(k[10:] for k in self.registers if k.startswith("readiness/"))

    def view(self) -> dict[str, Any]:
        return {k: self.get(k) for k in sorted(self.registers)}

    def close(self) -> None:
        if self._file:
            self._file.close()
