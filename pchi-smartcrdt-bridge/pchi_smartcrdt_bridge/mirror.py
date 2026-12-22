"""Pure bridge logic: conductor snapshots in, log entries and PCHI messages out. No sockets, no clock of its own.

`GET /state` is the truth and the event feed is only a doorbell. Taking changes from both would let an old snapshot that
arrives after a newer event be mistaken for a fresh change.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pchi_common import heartbeat, show_state

from .log import ShowLog

PREFIX = "smartcrdt"
HEARTBEAT_EVERY = 4.0  # the conductor calls a source offline after 15 s of silence
VOUCH_FOR = 12.0       # how old a peer's word that a department is alive may be before it is not repeated
RETRY_REFUSED = 30.0
SETTLE = 1.0


def _ms(iso: str) -> int:
    # Rust prints up to nanoseconds; fromisoformat before 3.11 takes only 3 or 6 digits.
    head, _, tail = iso.replace("Z", "+00:00").partition(".")
    if tail:
        digits = tail[: len(tail) - len(tail.lstrip("0123456789"))]
        iso = f"{head}.{digits[:6].ljust(6, '0')}{tail[len(digits):]}"
    else:
        iso = head
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


class Mirror:
    def __init__(self, log: ShowLog, department: Optional[str] = "show-sync"):
        self.log = log
        self.source = f"{PREFIX}:{log.node}"
        self.department = department
        self.peers: dict[str, float] = {}         # configured peer -> when it was last heard
        self.alive: dict[str, float] = {}         # department -> when it was last known to be alive, anywhere
        self.native: set[str] = set()             # departments reporting straight to this conductor
        self.conductor_up = False
        self.refused: Optional[str] = None
        self._first = True
        self._plan: Any = None
        self._entered: Optional[tuple] = None     # (entered_at, next) as last seen
        self._ready: dict[str, tuple] = {}
        self._sent_next: Optional[str] = None
        self._beat: dict[str, float] = {}
        self._sent: dict[str, tuple] = {}
        self._try: Optional[tuple] = None         # (stamp, readiness, latest denial, when) at the last attempt

    def _ours(self, source: str) -> bool:
        return source.startswith(PREFIX + ":")

    # ---- conductor -> log

    def observe(self, snap: dict[str, Any], now: float) -> None:
        """Record what changed on the conductor since the last look, unless this bridge changed it."""
        self.conductor_up = True
        plan = {"show": snap["show"], "states": snap["plan"]} if snap["plan"] else None
        if plan and plan != self._plan and plan != self.log.get("plan"):
            # At startup a plan of unknown age must not outrank one the peers already agreed on.
            self.log.record("plan", plan, wall_ms=1 if self._first else None)
        self._plan = plan

        entered = snap["entered_at"]
        if entered is None:
            self._entered = None
        else:
            last = self._entered[0] if self._entered else None
            fresh = [h for h in reversed(snap["history"]) if (last is None or _ms(h["entered_at"]) > _ms(last)) and not self._ours(h["source_id"])]
            nxt = self._explicit_next(snap)
            for h in fresh:
                value = {"state": h["state"], "next_state": nxt if h["entered_at"] == entered else None}
                stamp = _ms(h["entered_at"])
                # A transition made while this bridge was down is dated when it happened, so it does not beat a later one
                # from a peer. One already in the log (this bridge restarted) is not news.
                if not self._first:
                    self.log.record("current", value)
                elif stamp > self.log.stamp("current")[0] and value != self.log.get("current"):
                    self.log.record("current", value, wall_ms=stamp)
            if not fresh and self._entered and nxt != self._entered[1] and nxt != self._sent_next:
                self.log.record("current", {"state": snap["current"], "next_state": nxt})
            self._entered = (entered, nxt)

        self.native.clear()
        seen: dict[str, tuple] = {}
        for d in snap["departments"]:
            name = d["name"]
            if self._ours(d["source_id"]) or name == self.department:
                continue
            value = (d["reported_status"], d["detail"])
            if d["status"] != "offline":
                self.native.add(name)
                self._heard(name, now - (d["seconds_since_seen"] or 0.0))
                if value != self._ready.get(name) and {"status": value[0], "detail": value[1]} != self.log.get(f"readiness/{name}"):
                    self.log.record(f"readiness/{name}", {"status": value[0], "detail": value[1]})
                seen[name] = value
        self._ready = seen
        self._first = False

    def _explicit_next(self, snap: dict[str, Any]) -> Optional[str]:
        """`next` as sent with the state, or None if it is only the plan's successor (the snapshot does not say which)."""
        plan, cur = snap["plan"], snap["current"]
        i = plan.index(cur) + 1 if cur in plan else len(plan)
        return None if snap["next"] == (plan[i] if i < len(plan) else None) else snap["next"]

    def lost(self) -> None:
        self.conductor_up = False

    # ---- peers

    def _heard(self, dept: str, when: float) -> None:
        self.alive[dept] = max(when, self.alive.get(dept, float("-inf")))

    def ages(self, now: float) -> dict[str, float]:
        """How long ago each department was known alive. Ages, not times: the peers' clocks need not agree."""
        return {d: round(max(0.0, now - t), 3) for d, t in self.alive.items()}

    def hear_peer(self, peer: str, ages: dict[str, float], now: float) -> None:
        self.peers[peer] = now
        for d, age in ages.items():
            if isinstance(age, (int, float)) and age >= 0:
                self._heard(d, now - age)

    # ---- log -> conductor

    def _report(self, dept: str, status: str, detail: Optional[str], now: float, beat: bool) -> list[dict]:
        source = self.source if dept == self.department else f"{self.source}:{dept}"
        due = beat and now - self._beat.get(source, float("-inf")) >= HEARTBEAT_EVERY
        if self._sent.get(dept) == (status, detail) and not due:
            return []
        self._beat[source] = now
        self._sent[dept] = (status, detail)
        out = [show_state(source, kind="readiness", department=dept, status=status, detail=detail)]
        return ([heartbeat(source)] if beat else []) + out

    def actions(self, snap: dict[str, Any], now: float) -> list[dict]:
        """What to tell the conductor so that it shows what the peers agreed on."""
        out: list[dict] = []
        shown = {d["name"]: d for d in snap["departments"]}
        plan = self.log.get("plan")
        if plan and (snap["plan"] != plan["states"] or snap["show"] != plan["show"]):
            out.append(show_state(self.source, kind="plan", **plan))

        for d in self.log.departments():
            if d in self.native:
                self._sent.pop(d, None)
                continue  # It is talking to this conductor itself; nobody here knows better.
            if d not in shown:
                self._sent.pop(d, None)
            v, age = self.log.get(f"readiness/{d}"), now - self.alive.get(d, float("-inf"))
            if age <= VOUCH_FOR:
                out += self._report(d, v["status"], v["detail"], now, beat=True)
            elif self._sent.get(d, ("not_ready",))[0] != "not_ready" or d not in shown:
                # Keeping a heartbeat going for a department nobody has heard would show READY for something that may be
                # dead. Say what is known, once, then go quiet and let the conductor call it offline.
                out += self._report(d, "not_ready", "no recent word from it through the bridge", now, beat=False)

        out += self._enter(snap, now)
        if self.department:
            if self.department not in shown:
                self._sent.pop(self.department, None)
            status, detail = self.health(now)
            out += self._report(self.department, status, detail, now, beat=True)
        return out

    def _enter(self, snap: dict[str, Any], now: float) -> list[dict]:
        want = self.log.get("current")
        same = want and snap["current"] == want["state"]
        if not want or (same and want["next_state"] in (None, self._explicit_next(snap))):
            self._try = self.refused = None
            return []
        readiness = tuple(sorted((d["name"], d["status"]) for d in snap["departments"] if d["name"] != self.department))
        stamp = self.log.stamp("current")
        denial = snap["recent_denials"][-1] if snap["recent_denials"] else None
        if self._try and self._try[0] == stamp:
            waited = now - self._try[3]
            if waited < SETTLE:
                return []
            if denial and denial["at"] != self._try[2]:
                self.refused = f"this conductor's rules refuse {want['state']}: {denial['message']}"
            # Every refusal is another signed DENY and costs confidence, so ask again only when something changed.
            # With no refusal the datagram was lost, and is simply sent again.
            if self.refused and readiness == self._try[1] and waited < RETRY_REFUSED:
                return []
        else:
            self.refused = None
        self._try = (stamp, readiness, denial and denial["at"], now)
        self._sent_next = want["next_state"]
        return [show_state(self.source, kind="enter", **want)]

    def health(self, now: float) -> tuple[str, Optional[str]]:
        gone = sorted(p for p, t in self.peers.items() if now - t > 5.0)
        if gone:
            return "degraded", f"no link to {', '.join(gone)}"
        if self.refused:
            return "degraded", self.refused
        return "ready", None
