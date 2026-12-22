import asyncio
import json
import os
import random
import time
from datetime import datetime, timedelta, timezone

import pytest

from pchi_smartcrdt_bridge.log import ShowLog
from pchi_smartcrdt_bridge.mirror import Mirror, _ms
from pchi_smartcrdt_bridge.peers import Peers

T0 = datetime.now(timezone.utc)


class FakeConductor:
    """primeswarm-pchi's show.rs, as far as a bridge can tell. The demo runs the same story on the real one."""

    def __init__(self):
        self.now = 0.0
        self.refuse = lambda c, state: None
        self.restart()

    def restart(self):
        self.show, self.plan, self.current, self.next, self.entered = None, [], None, None, None
        self.depts, self.seen, self.history, self.denials = {}, {}, [], []

    def iso(self):
        return (T0 + timedelta(seconds=self.now)).isoformat().replace("+00:00", "123Z")

    def take(self, msg):
        src, d = msg["source_id"], msg["payload"]["data"]
        self.seen[src] = self.now
        if msg["type"] == "heartbeat":
            return
        if d["kind"] == "plan":
            self.show, self.plan = d["show"], d["states"]
        elif d["kind"] == "readiness":
            self.depts[d["department"]] = (d["status"], d["detail"], src)
        elif d["kind"] == "enter":
            if d["state"] != self.current:
                if why := self.refuse(self, d["state"]):
                    self.denials.append({"at": self.iso(), "message": why})
                    return
                self.now += 0.001
                self.current, self.entered = d["state"], self.iso()
                self.history.insert(0, {"state": d["state"], "entered_at": self.entered, "source_id": src})
                self.next = d["next_state"]
            elif d["next_state"]:
                self.next = d["next_state"]

    def status(self, name):
        s, _, src = self.depts[name]
        return "offline" if self.now - self.seen[src] > 15 else s

    def snap(self):
        i = self.plan.index(self.current) + 1 if self.current in self.plan else 99
        return json.loads(json.dumps({
            "show": self.show, "plan": self.plan, "current": self.current, "entered_at": self.entered,
            "next": self.next or (self.plan[i] if i < len(self.plan) else None), "history": self.history[:10], "recent_denials": self.denials,
            "departments": [{"name": n, "status": self.status(n), "reported_status": s, "detail": d, "source_id": src, "seconds_since_seen": self.now - self.seen[src]} for n, (s, d, src) in self.depts.items()],
        }))


class Node:
    def __init__(self, name, path=None):
        self.c, self.m, self.sent = FakeConductor(), Mirror(ShowLog(name, path)), []

    def tick(self):
        s = self.c.snap()
        self.m.observe(s, self.c.now)
        for a in self.m.actions(s, self.c.now):
            self.sent.append(a["payload"]["data"])
            self.c.take(a)

    def say(self, source, **data):
        data = {"next_state": None, "detail": None, "show": "S", **data}
        self.c.take({"type": "show_state", "source_id": source, "payload": {"data": data}})


def sync(a, b):
    for x, y in ((a, b), (b, a)):
        y.m.log.merge(x.m.log.missing_from(y.m.log.clock.to_dict()))
        y.m.hear_peer(x.m.log.node, x.m.ages(x.c.now), y.c.now)


def run(nodes, seconds, linked=True, each=None):
    for _ in range(seconds):
        for n in nodes:
            n.c.now += 1
            if each:
                each(n)
            n.tick()
        if linked:
            sync(*nodes)


def ready(node, dept, status="ready"):
    node.say(f"src_{dept}", kind="readiness", department=dept, status=status)


def test_converges_through_a_partition_in_which_both_sides_moved():
    a, b = Node("a"), Node("b")
    a.say("op", kind="plan", states=["PRE", "BUILD", "DROP", "FINALE"])
    a.say("op", kind="enter", state="PRE")
    lasers = lambda n: n is a and ready(a, "lasers")  # noqa: E731
    run([a, b], 5, each=lasers)
    assert b.c.plan == a.c.plan and b.c.current == "PRE" and b.c.status("lasers") == "ready"

    a.say("op", kind="enter", state="BUILD")
    run([a, b], 1, linked=False, each=lasers)
    time.sleep(0.003)
    b.say("op", kind="enter", state="DROP")
    run([a, b], 20, linked=False, each=lasers)
    assert (a.c.current, b.c.current) == ("BUILD", "DROP")
    assert b.c.status("lasers") != "ready", "B must not vouch for lasers it has not heard about"
    assert b.m.health(b.c.now)[0] == "degraded"

    run([a, b], 5, each=lasers)
    assert a.c.current == b.c.current == "DROP", "the later change wins on both"
    assert b.c.status("lasers") == "ready"
    assert a.m.log.view() == b.m.log.view()
    quiet = [len(n.sent) for n in (a, b)], [len(n.c.history) for n in (a, b)]
    run([a, b], 30, each=lasers)
    assert [len(n.c.history) for n in (a, b)] == quiet[1], "no echo"


def test_a_department_that_dies_is_not_kept_alive_by_the_bridge():
    a, b = Node("a"), Node("b")
    ready(a, "lasers")
    run([a, b], 3)
    assert b.c.status("lasers") == "ready"
    run([a, b], 14)
    assert a.c.status("lasers") == "offline" and b.c.status("lasers") != "ready"


def test_remote_departments_never_lapse_while_they_are_alive():
    a, b = Node("a"), Node("b")

    def every_five(n):
        if n is a and n.c.now % 5 == 0:
            ready(a, "lasers")
        if n is b and n.c.now > 8:
            assert n.c.status("lasers") == "ready", n.c.now

    run([a, b], 120, each=every_five)


def test_a_local_refusal_is_reported_not_hammered_and_retried_when_readiness_changes():
    a, b = Node("a"), Node("b")
    b.c.refuse = lambda c, s: "lasers not ready" if s == "FINALE" and ("lasers" not in c.depts or c.status("lasers") != "ready") else None
    a.say("op", kind="enter", state="FINALE")
    run([a, b], 20)
    assert b.c.current is None and a.c.current == "FINALE", "one conductor's rules do not undo the other"
    assert len(b.c.denials) == 1
    assert "lasers not ready" in b.m.health(b.c.now)[1]
    run([a, b], 6, each=lambda n: n is a and ready(a, "lasers"))
    assert b.c.current == "FINALE" and b.m.health(b.c.now) == ("ready", None)


def test_a_restarted_conductor_gets_its_show_back():
    a = Node("a")
    a.say("op", kind="plan", states=["PRE", "BUILD"])
    a.say("op", kind="enter", state="BUILD", next_state="ENCORE")
    run([a], 3, linked=False)
    a.c.restart()
    run([a], 3, linked=False)
    assert (a.c.plan, a.c.current, a.c.next) == (["PRE", "BUILD"], "BUILD", "ENCORE")


def test_a_restarted_bridge_resumes_and_dates_what_it_missed(tmp_path):
    p = tmp_path / "log"
    a = Node("a", p)
    a.say("op", kind="enter", state="PRE")
    run([a], 2, linked=False)
    origin, n = a.m.log.origin, len(a.m.log.ops)
    a.m.log.close()
    with open(p, "a") as f:
        f.write('["torn')

    conductor, a = a.c, Node("a", p)
    a.c = conductor
    assert a.m.log.origin == origin
    run([a], 2, linked=False)
    assert len(a.m.log.ops) == n, "what it already knew is not news"
    a.m.log.close()

    # Moves on while the bridge is down; a peer moved later still. The peer wins.
    a.say("op", kind="enter", state="MISSED")
    conductor, a = a.c, Node("a", p)
    a.c = conductor
    b = Node("b")
    b.m.log.record("current", {"state": "LATER", "next_state": None}, wall_ms=int(time.time() * 1000) + 3_600_000)
    run([a, b], 5)
    assert a.c.current == b.c.current == "LATER"
    assert "MISSED" in str(a.m.log.missing_from({})), "but it is in the record"


def test_an_old_log_is_set_aside(tmp_path):
    p = tmp_path / "log"
    ShowLog("a", p).record("current", {"state": "FINALE", "next_state": None})
    os.utime(p, (time.time() - 86400,) * 2)
    log = ShowLog("a", p)
    assert log.get("current") is None and log.archived.exists()


def test_a_lost_log_does_not_reuse_sequence_numbers():
    b = ShowLog("b")
    for state in ("ONE", "TWO"):
        a = ShowLog("a")  # the same node with a fresh log each time
        a.record("current", {"state": state, "next_state": None})
        assert b.merge(a.missing_from(b.clock.to_dict())) == 1


def test_any_order_any_repetition_same_show():
    rnd = random.Random(1)
    for _ in range(50):
        logs = [ShowLog(n) for n in "abc"]
        for i in range(30):
            l = rnd.choice(logs)
            key, value = rnd.choice([("current", {"state": f"S{i}", "next_state": None}), (f"readiness/{rnd.choice('xy')}", {"status": "ready", "detail": str(i)}), ("plan", {"show": None, "states": [f"P{i}"]})])
            l.record(key, value, wall_ms=rnd.choice([None, rnd.randint(1, 5)]))
            x, y = rnd.sample(logs, 2)
            if rnd.random() < 0.4:
                ops = x.missing_from({} if rnd.random() < 0.5 else y.clock.to_dict())
                y.merge(ops[: rnd.randint(0, len(ops))])
        for _ in range(3):
            for x in logs:
                for y in logs:
                    y.merge(x.missing_from(y.clock.to_dict()))
        assert logs[0].view() == logs[1].view() == logs[2].view() and logs[0].ops == logs[1].ops == logs[2].ops


@pytest.mark.parametrize("op", [None, [], ["a", 1, 1, "current", {}], ["a", 1, 1, "current", {"state": 3}], ["a", True, 1, "plan", {"show": None, "states": ["X"]}],
                                ["a", 2, 1, "plan", {"show": None, "states": ["X"]}], ["a", 1, 1, "nope", {"state": "X"}], ["a", 1, 1, "readiness/x", {"status": "great"}]])
def test_a_peer_cannot_insert_nonsense(op):
    assert ShowLog("b").merge([op]) == 0


def test_rust_timestamps():
    assert _ms("2026-11-12T20:00:00Z") + 123 == _ms("2026-11-12T20:00:00.123456789Z") == _ms("2026-11-12T20:00:00.123Z")


async def _pair(tmp_path, secrets, sessions=("s", "s")):
    a, b = (Mirror(ShowLog(n)) for n in "ab")
    a.log.record("current", {"state": "X", "next_state": None})
    pa, pb = (Peers(m, s, k, lambda: None) for m, s, k in zip((a, b), sessions, secrets))
    server = await pa.serve(f"unix:{tmp_path}/a")
    dial = asyncio.create_task(pb.dial(f"unix:{tmp_path}/a"))
    await asyncio.sleep(0.4)
    a.log.record("current", {"state": "Y", "next_state": None})
    pa.kick()
    await asyncio.sleep(0.2)
    dial.cancel()
    server.close()
    return b.log.get("current"), b


@pytest.mark.parametrize("secrets,sessions,ok", [((None, None), ("s", "s"), True), (("k", "k"), ("s", "s"), True), (("k", "wrong"), ("s", "s"), False),
                                                 (("k", None), ("s", "s"), False), (("k", "k"), ("s", "other"), False)])
def test_links_carry_changes_only_between_bridges_that_belong_together(tmp_path, secrets, sessions, ok):
    got, b = asyncio.run(_pair(tmp_path, secrets, sessions))
    if secrets == ("k", None):  # a keyless bridge cannot tell, but the keyed one accepts nothing from it
        return
    assert (got == {"state": "Y", "next_state": None}) is ok
    assert ("a" in b.peers) is ok


def test_a_reachable_address_needs_a_secret():
    m = Mirror(ShowLog("a"))
    for address in ("0.0.0.0:9", "10.0.0.4:9", "conductor-b:9"):
        with pytest.raises(SystemExit, match="PCHI_BRIDGE_SECRET"):
            Peers(m, "s", None, lambda: None)._require_secret(address)
    Peers(m, "s", None, lambda: None)._require_secret("127.0.0.1:9")
