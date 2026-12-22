"""The integration demo: two real conductors, two bridges, a partition, an agent, and three verified chains.

primeswarm-pchi's ports are fixed (8888, 8889, 3000), so each node runs in its own network namespace, as if on its own
machine. Nothing here touches the host's network. The bridges meet over unix sockets, which cross namespaces.
Any step that does not come out as stated stops the demo with exit code 1.
"""

import argparse
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PCHI = Path(os.environ["PCHI_STUDIO_DIR"])
BIN = Path(os.environ["PCHI_BIN_DIR"])
SI = os.environ["SI_PCHI_BIN"]
PY = sys.executable
SCRIPTS = Path(PY).parent
SHOW = PCHI / "crates/pchi-studio-api/bench/show.pchi"
PASSWORD, OPERATOR_KEY = secrets.token_hex(8), secrets.token_hex(8)
LO_UP = "import fcntl,socket,struct;s=socket.socket();fcntl.ioctl(s,0x8914,struct.pack('16sh',b'lo',73));print('up',flush=True)"
GET = "import json,sys,urllib.request as u;r=u.Request(sys.argv[1],data=sys.argv[3].encode() if len(sys.argv)>3 else None,headers=json.loads(sys.argv[2]))\ntry: a=u.urlopen(r,timeout=3);print(a.status);print(a.read().decode())\nexcept u.HTTPError as e: print(e.code);print(e.read().decode())"
running: list[subprocess.Popen] = []


def step(s: str) -> None:
    print(f"\n== {s}", flush=True)


def ok(s: str) -> None:
    print(f"   ok: {s}", flush=True)


def until(what: str, test, secs: float = 25):
    end, last = time.monotonic() + secs, None
    while time.monotonic() < end:
        try:
            if r := test():
                ok(what)
                return r
        except (ValueError, KeyError, subprocess.SubprocessError) as e:
            last = e
        time.sleep(0.2)
    sys.exit(f"   FAILED after {secs:g} s: {what}" + (f" ({last})" if last else ""))


def must(cond, what: str) -> None:
    if not cond:
        sys.exit(f"   FAILED: {what}")
    ok(what)


class Node:
    def __init__(self, name: str, work: Path):
        self.name, self.dir, self.p = name, work / name, {}
        self.dir.mkdir()
        self.env = {**os.environ, "PCHI_DASHBOARD_PASSWORD": PASSWORD, "PYTHONUNBUFFERED": "1", "RUST_LOG": "warn"}
        self.hold = subprocess.Popen(["unshare", "--user", "--map-root-user", "--net", PY, "-c", LO_UP + ";import time;time.sleep(1e6)"], stdout=subprocess.PIPE, text=True)
        running.append(self.hold)
        if self.hold.stdout.readline().strip() != "up":
            sys.exit("could not make a network namespace. On Ubuntu 23.10 and later they are restricted; to allow them until the next restart:\n  sudo sysctl kernel.apparmor_restrict_unprivileged_userns=0")

    def cmd(self, args) -> list[str]:
        return ["nsenter", "--preserve-credentials", "--user", "--net", "-t", str(self.hold.pid), "--", *map(str, args)]

    def start(self, what: str, *args, env=None, cwd=None) -> None:
        log = open(self.dir / f"{what}.log", "a")
        self.p[what] = subprocess.Popen(self.cmd(args), cwd=cwd or self.dir, env={**self.env, **(env or {})}, stdout=log, stderr=log)
        running.append(self.p[what])

    def stop(self, what: str, hard: bool = False) -> None:
        p = self.p.pop(what)
        p.kill() if hard else p.terminate()
        p.wait()

    def run(self, *args, env=None, check=True) -> subprocess.CompletedProcess:
        r = subprocess.run(self.cmd(args), cwd=self.dir, env={**self.env, **(env or {})}, capture_output=True, text=True, timeout=60)
        if check and r.returncode:
            sys.exit(f"   FAILED: {' '.join(map(str, args))}\n{r.stdout}{r.stderr}")
        return r

    def http(self, url: str, headers=None, body=None) -> tuple[int, str]:
        import base64
        headers = headers or {"Authorization": "Basic " + base64.b64encode(f"operator:{PASSWORD}".encode()).decode()}
        out = self.run(PY, "-c", GET, url, json.dumps(headers), *([body] if body is not None else []), check=False).stdout
        code, _, text = out.partition("\n")
        return int(code), text

    def state(self) -> dict:
        return json.loads(self.http("http://127.0.0.1:3000/state")[1])

    def dept(self, name: str) -> str:
        return next((d["status"] for d in self.state()["departments"] if d["name"] == name), "absent")

    def show(self, *args) -> None:
        self.run(PY, PCHI / "tools/pchi-show/pchi_show.py", *args)

    def conductor(self) -> None:
        self.start("conductor", BIN / "primeswarm-pchi", "--rules", "./generated-rules.only-pchi")
        until(f"{self.name}: conductor is up, behind its password", lambda: self.http("http://127.0.0.1:3000/state")[0] == 200 and self.http("http://127.0.0.1:3000/state", {"X": "y"})[0] == 401)

    def bridge(self, *args) -> None:
        self.start("bridge", SCRIPTS / "pchi-smartcrdt-bridge", "--node", self.name, "--log-dir", self.dir / "log", *args)


def receipts(n: Node) -> list[dict]:
    return json.loads(n.http("http://127.0.0.1:3000/governance/export")[1])["receipts"]


def show_of(s: dict) -> tuple:
    return s["show"], s["plan"], s["current"], sorted((d["name"], d["status"]) for d in s["departments"] if d["name"] != "show-sync")


def git(*a: str) -> str:
    return subprocess.run(["git", "-C", str(PCHI), *a], capture_output=True, text=True, check=True).stdout


def main(hold: bool, work: Path) -> None:
    before = git("rev-parse", "HEAD") + git("status", "--porcelain", "--ignored")

    step("Compile the venue's constraints")
    rules = work / "generated-rules.only-pchi"
    print("   " + subprocess.run([SI, "compile-rules", ROOT / "pchi-constraint-compiler/examples/venue.toml", "--out", rules, "--strict"], check=True, capture_output=True, text=True).stdout.strip())

    step("Start two conductors on the compiled rules, each with a bridge")
    a, b = Node("a", work), Node("b", work)
    for n in (a, b):
        shutil.copy(rules, n.dir)
        shutil.copy(f"{rules}.map.json", n.dir)
        n.conductor()
        n.start("witness", SCRIPTS / "pchi-agent-mcp", "witness", "--out", work / f"witness-{n.name}.jsonl", "--every", "0.5")
    a_sock, link = f"unix:{work}/a.sock", f"unix:{work}/link.sock"

    def connect():
        p = subprocess.Popen([PY, ROOT / "demo/relay.py", link, a_sock])
        running.append(p)
        return p

    a.bridge("--listen", a_sock)
    network = connect()
    b.bridge("--peer", link)
    a.start("lasers", PY, PCHI / "tools/pchi-show/pchi_show.py", "dept", "lasers", "--source", "sim_lasers", "--status", "degraded", "--detail", "warming up")
    b.start("visuals", PY, PCHI / "tools/pchi-show/pchi_show.py", "dept", "visuals", "--source", "sim_visuals")
    a.show("plan", "PRESHOW,BUILD,DROP,FINALE", "--show", "Integration demo")
    a.show("enter", "PRESHOW")
    until("both conductors show the same plan, state and departments", lambda: show_of(a.state()) == show_of(b.state()) and a.state()["current"] == "PRESHOW" and len(a.state()["departments"]) == 3)

    step("The compiled rules at work")
    a.start("preflight", SI, "preflight", "--rules", "./generated-rules.only-pchi")
    send = "import socket,sys;socket.socket(socket.AF_INET,socket.SOCK_DGRAM).sendto(sys.stdin.buffer.read() if len(sys.argv)<3 else sys.argv[2].encode(),('127.0.0.1',int(sys.argv[1])))"
    from pchi_common import message
    strobe = json.dumps(message("control_parameter", "control_parameter", {"target_id": "strobe", "parameter": "rate_hz", "value": 9}, "demo"))
    until("preflight is listening", lambda: "preflight:" in (a.dir / "preflight.log").read_text())
    a.run(PY, "-c", send, 8890, strobe)
    until("9 Hz strobe through preflight: held back", lambda: '"denied"' in (a.dir / "preflight.log").read_text())
    must(not receipts(a), "the conductor never saw it")
    a.run(PY, "-c", send, 8888, strobe)
    until("the same message straight to the conductor: a signed DENY", lambda: [r for r in receipts(a) if r["gate_state"] == "DENY" and "3 Hz" in r["message"]])
    a.show("enter", "FINALE")
    until("FINALE with lasers degraded: refused", lambda: any("FINALE needs lasers" in r["message"] for r in receipts(a)))
    must(a.state()["current"] == "PRESHOW", "the show stayed in PRESHOW")

    step("Partition: cut the link, and let both sides move")
    network.kill()
    network.wait()
    a.show("enter", "BUILD")
    until("A is in BUILD", lambda: a.state()["current"] == "BUILD")
    time.sleep(0.5)
    b.show("enter", "DROP")
    until("B is in DROP", lambda: b.state()["current"] == "DROP")
    until("B stops vouching for A's lasers", lambda: b.dept("lasers") in ("not_ready", "offline"))
    until("both bridges report the lost link", lambda: a.dept("show-sync") == b.dept("show-sync") == "degraded")
    must((a.state()["current"], b.state()["current"]) == ("BUILD", "DROP"), "the two sides disagree, as they must")
    a.stop("bridge", hard=True)
    a.bridge("--listen", a_sock)
    until("bridge A killed and restarted: it picked up its log", lambda: "picked up" in (a.dir / "bridge.log").read_text())

    step("Heal: restore the link")
    network = connect()
    until("both converge on the later change, DROP, with every department back", lambda: show_of(a.state()) == show_of(b.state()) and a.state()["current"] == "DROP" and b.dept("lasers") == "degraded" and a.dept("visuals") == "ready")
    until("both bridges report ready", lambda: a.dept("show-sync") == b.dept("show-sync") == "ready")

    step("Kill conductor B: it keeps nothing in memory, the bridge gives it the show back")
    b.stop("conductor", hard=True)
    b.conductor()
    until("B has the plan, the state and the departments again", lambda: show_of(a.state()) == show_of(b.state()))

    step("An agent proposes a cue")
    runtime = "http://127.0.0.1:3100"
    a.start("runtime", BIN / "pchi-studio-api", SHOW, "--governance", a.dir / "runtime-governance", env={"PCHI_EDIT_KEY": OPERATOR_KEY})
    until("the PCHI runtime, which holds the approval gate, is up", lambda: a.http(runtime + "/state", {"X": "y"})[0] == 200)
    env = {"PCHI_MCP_BIN": str(BIN / "pchi-mcp"), "PCHI_EDIT_KEY": OPERATOR_KEY}
    agent = [SCRIPTS / "pchi-agent-mcp", "--name", "pincher", "--pincher-db", a.dir / "reflexes.db"]
    definition = json.loads(a.http(runtime + "/state", {"X": "y"})[1])["definition"]
    change = ["--scene", "INTRO", "--lane", "lighting", "--cue", "l1", "--at-ms", "2500", "--said", "the haze needs two more seconds to settle"]
    a.run(*agent, "teach", "bring the intro lights in later", "--agent", "cudaclaw", *change, env=env)
    vague = a.run(*agent, "run", "do something nice", "--agent", "cudaclaw", env=env, check=False)
    must(vague.returncode == 3 and json.loads(vague.stdout)["proposed"] is False, "cudaclaw, asked something it was not taught: no proposal")
    if os.environ.get("PINCHER_BIN"):
        a.run(*agent, "teach", "bring the intro lights in later", *change, env=env)
        out = a.run(*agent, "run", "bring the intro lights in later", "--agent", "pincher", env=env).stdout
    else:
        print("   (PINCHER_BIN is not set: proposing directly)")
        out = a.run(*agent, "propose", *change, env=env).stdout
    made = json.loads(out)
    must(made["proposed"] is True, f"proposal {made['id']}: {made['changes'][0]}")
    waiting = json.loads(a.http(runtime + "/proposals", {"X": "y"})[1])
    must([(p["status"], p["actor"]) for p in waiting] == [("pending", "agent:pincher")], "it is pending, under the agent's name")
    second = json.loads(a.run(SCRIPTS / "pchi-agent-mcp", "--name", "cudaclaw", "run", "could you bring intro lights in later", "--agent", "cudaclaw", env=env).stdout)
    must(second["proposed"] is True, f"cudaclaw, asked in other words, makes the same proposal: number {second['id']}")
    must(json.loads(a.http(runtime + "/state", {"X": "y"})[1])["definition"] == definition, "the show is unchanged")
    code, _ = a.http(f"{runtime}/proposals/{made['id']}/approve", {"X-Pchi-Actor": "agent:pincher", "X-Pchi-Edit-Key": OPERATOR_KEY}, "")
    must(code == 403, "the runtime refuses the agent's own approval, even with the operator's key")
    print("   It is left waiting: approving it is a person's decision, so the demo does not play that part.")

    step("After the show: verify every chain offline with PCHI's own verifier")
    for n in (a, b):
        key = re.search(r"verifying_key: (\w+)", (n.dir / "conductor.log").read_text())[1]
        r = json.loads(n.run(SCRIPTS / "pchi-agent-mcp", "post-show", "--conductor", "http://127.0.0.1:3000", "--expect-key", key, "--rules-map", f"{rules}.map.json", *(["--witness", work / "witness-a.jsonl"] if n is a else []), check=False).stdout)[0]
        if n is a or r["receipts"]:
            must(r["ok"] and (n is b or r["witnessed"]), f"conductor {n.name}: {r['receipts']} receipt(s), key as noted at startup, all the witness saw still there")
            for d in r["decisions"]:
                print(f"       {d['times']} x {d['gate']} {d['rule']}: {d['message']}")
        else:
            ok(f"conductor {n.name}: no rule fired there, nothing to verify")
    key = re.search(r"verifying key (\w+)", (a.dir / "runtime.log").read_text())[1]
    r = json.loads(a.run(SCRIPTS / "pchi-agent-mcp", "post-show", "--from-runtime", runtime, "--expect-key", key, check=False).stdout)[0]
    must(r["ok"] and any("proposed" in d["message"] for d in r["decisions"]), f"runtime: {r['receipts']} receipt(s), the proposal and the refused approval among them")

    step("pchi-studio is as it was")
    must(git("rev-parse", "HEAD") + git("status", "--porcelain", "--ignored") == before, f"{PCHI}: same commit, no file added or changed")

    for n in (a, b):
        n.start("companion", SCRIPTS / "pchi-quilt-companion", "--rules", "./generated-rules.only-pchi")
        until(f"quilt companion {n.name} serves the canvas", lambda: n.http("http://127.0.0.1:3200/api/rules")[0] == 200)
    print("\nDemo passed.")
    if hold:
        for port, n in ((3200, a), (3201, b)):
            n.start("window", PY, ROOT / "demo/relay.py", f"unix:{work}/{n.name}-web.sock", "127.0.0.1:3200")
            running.append(subprocess.Popen([PY, ROOT / "demo/relay.py", f"127.0.0.1:{port}", f"unix:{work}/{n.name}-web.sock"]))
        print(f"\nHolding. Companions: A http://127.0.0.1:3200, B http://127.0.0.1:3201 (user operator, password {PASSWORD}). Ctrl+C to stop.", flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--hold", action="store_true", help="keep it running afterwards, with the companions open to this machine")
    args = p.parse_args()
    # Short, because a unix socket's path may not pass 107 bytes.
    where = Path(tempfile.mkdtemp(prefix="pchi-demo-"))
    passed = False
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        main(args.hold, where)
        passed = True
    finally:
        for proc in reversed(running):
            if proc.poll() is None:
                proc.kill()
        for proc in running:
            proc.wait()
        if passed:
            shutil.rmtree(where, ignore_errors=True)
        else:
            print(f"logs: {where}", file=sys.stderr)
