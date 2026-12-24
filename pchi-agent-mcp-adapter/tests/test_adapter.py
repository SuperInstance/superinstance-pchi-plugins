import hashlib
import http.server
import json
import os
import shutil
import sys
import threading
from pathlib import Path

import pytest
from nacl.signing import SigningKey

from pchi_agent_mcp.agents import LocalLLM, Phrases, Pincher, closeness, propose, same_request
from pchi_agent_mcp.gate import Gate, GateError, McpClient, ToolError
from pchi_agent_mcp.post_show import verify
from pchi_agent_mcp.witness import Witness, compare

FAKE = [sys.executable, str(Path(__file__).with_name("fake_mcp.py"))]
CHANGE = {"scene": "INTRO", "lane": "lighting", "cue": "l1", "at_ms": 2500, "said": "it's early"}


@pytest.fixture
def gate(monkeypatch):
    made = []

    def make(mode="", **kw):
        monkeypatch.setenv("FAKE_MODE", mode)
        c = McpClient(FAKE)
        made.append(c)
        return Gate(c, "nova", **kw)

    yield make
    for c in made:
        c.close()


def test_an_agent_is_offered_reading_and_proposing_only(gate):
    g = gate()
    names = {t["name"] for t in g.tools()}
    assert "pchi_propose_cue_change" in names and not names & {"pchi_stop_lasers", "pchi_go_from_the_future"}
    for t in ("pchi_stop_lasers", "pchi_go_from_the_future", "pchi_approve"):
        with pytest.raises(GateError, match="not open to agents"):
            g.call(t, {})
    assert "pchi_stop_lasers" in {t["name"] for t in gate(allow_safety_stops=True).tools()}


def test_operator_credentials_never_reach_the_agent_side(gate, monkeypatch):
    for k in ("PCHI_EDIT_KEY", "PCHI_DASHBOARD_PASSWORD", "PCHI_AGENT_KEY"):
        monkeypatch.setenv(k, "x")
    assert [k for k in gate().call("pchi_describe", {})["env"] if k not in ("PCHI_STUDIO_DIR", "PCHI_BIN_DIR")] == ["PCHI_AGENT_KEY"]


def test_it_stops_if_the_runtime_does_not_treat_it_as_an_agent(gate):
    with pytest.raises(GateError, match="not an agent"):
        gate("person")
    with pytest.raises(GateError, match="did not hold this as a proposal"):
        propose(gate("applies"), CHANGE)


def test_proposals_are_rehearsed_counted_and_capped(gate):
    g = gate(max_proposals=2)
    assert propose(g, CHANGE, dry_run=True) == {"dry_run": True} and g.proposed == []
    assert propose(g, CHANGE)["proposed"] and propose(g, CHANGE)["id"] == 2
    with pytest.raises(GateError, match="already made 2"):
        g.call("pchi_propose_cue_change", CHANGE)
    # Only the cue tool has a dry run; the flag must not be a way round the cap on the other.
    with pytest.raises(GateError, match="already made 2"):
        g.call("pchi_propose", {"show": {}, "said": "x", "dry_run": True})
    g.proposed.clear()
    with pytest.raises(ToolError, match="no cue"):
        g.call("pchi_propose_cue_change", {**CHANGE, "cue": "nope"})


def test_a_server_that_dies_is_an_error_not_a_hang():
    with pytest.raises(GateError, match="has exited"):
        McpClient([sys.executable, "-c", "pass"])


def test_serve_is_an_mcp_server_with_the_gate_in_it(tmp_path, monkeypatch):
    fake = tmp_path / "pchi-mcp"
    fake.write_text(f"#!/bin/sh\nexec {FAKE[0]} {FAKE[1]}\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PCHI_MCP_BIN", str(fake))
    monkeypatch.setenv("FAKE_MODE", "")
    # The same client an agent would use, pointed at the gate instead of at pchi-mcp.
    c = McpClient([sys.executable, "-m", "pchi_agent_mcp.cli", "--name", "nova", "serve"])
    try:
        outer = Gate(c, "nova")
        assert propose(outer, CHANGE)["id"] == 1
        r = c.request("tools/call", {"name": "pchi_stop_lasers", "arguments": {}})
        assert r["isError"] and "not open to agents" in r["content"][0]["text"]
        with pytest.raises(GateError, match="not supported"):
            c.request("resources/list", {})
    finally:
        c.close()


@pytest.fixture
def model():
    """An OpenAI-compatible endpoint that plays back a script."""
    script, seen = [], []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            step = script.pop(0)
            m = {"content": step} if isinstance(step, str) else {"content": None, "tool_calls": [{"id": "c", "type": "function", "function": {"name": step[0], "arguments": step[1] if isinstance(step[1], str) else json.dumps(step[1])}}]}
            body = json.dumps({"choices": [{"message": m}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield LocalLLM(f"http://127.0.0.1:{s.server_port}/v1", "test", steps=6), script, seen
    s.shutdown()


def test_the_model_loop_ends_at_a_proposal_and_survives_a_model_that_misbehaves(gate, model):
    llm, script, seen = model
    script += [("pchi_stop_lasers", {}), ("pchi_state", "not json"), ("pchi_propose_cue_change", {**CHANGE, "cue": "nope"}), ("pchi_propose_cue_change", CHANGE), "never asked"]
    g = gate()
    assert llm.run(g, "later lights")["id"] == 1
    results = [m["content"] for m in seen[-1]["messages"] if m["role"] == "tool"]
    assert "not open to agents" in results[0] and results[1].startswith("refused") and "no cue" in results[2]
    assert script == ["never asked"]
    assert "pchi_stop_lasers" not in {t["function"]["name"] for t in seen[0]["tools"]}


def test_the_model_may_decline_and_cannot_loop_for_ever(gate, model):
    llm, script, _ = model
    script += ["nothing to change"]
    assert llm.run(gate(), "x") == {"proposed": False, "answer": "nothing to change"}
    script += [("pchi_state", {})] * 6
    assert "6 steps" in llm.run(gate(), "x")["answer"]


needs_pincher = pytest.mark.skipif(not (os.environ.get("PINCHER_BIN") or shutil.which("pincher")), reason="needs pincher")
GOAL = "bring the intro lights in later"


@pytest.fixture(params=[pytest.param(Pincher, marks=needs_pincher), Phrases])
def store(request, tmp_path):
    return request.param(tmp_path / "sub" / "store")


def test_a_taught_agent_returns_what_it_was_taught_and_never_guesses(store):
    with pytest.raises(GateError, match="teach a goal first"):
        store.recall(GOAL)
    store.teach(GOAL, {**CHANGE, "at_ms": 1})
    store.teach(GOAL, CHANGE)
    store.teach("--json hold the haze", {**CHANGE, "cue": "h1"})
    assert store.recall(GOAL) == CHANGE, "teaching again replaces"
    assert store.recall("--json hold the haze")["cue"] == "h1", "a goal is never read as a flag"
    assert store.recall("fire the lasers now") is None
    with pytest.raises(ValueError):
        store.teach("x", {"scene": "INTRO"})


def test_the_built_in_matcher_asks_rather_than_choose_between_two(tmp_path):
    c = Phrases(tmp_path / "g.json")
    c.teach("bring the intro lights in later", CHANGE)
    c.teach("bring the intro lights in earlier", {**CHANGE, "at_ms": 0})
    assert c.recall("could you bring intro lights in later") == CHANGE
    assert c.recall("bring the intro lights in") is None
    assert c.recall("...") is None and closeness("Lights, LATER!", "later lights") == pytest.approx(1)


@pytest.mark.parametrize("asked", [
    "bring the intro lights in earlier", "bring the intro lights in sooner", "do not bring the intro lights in later", "don\u2019t bring the intro lights in later",
    "never bring the intro lights in later", "bring the outro lights in later", "bring the intro lasers in later", "bring the intro lights in", "bring 2 intro lights in later",
])
def test_a_request_that_is_close_and_means_something_else_is_not_proposed(store, asked):
    store.teach(GOAL, CHANGE)  # Alone, so that there is no second candidate to make it hesitate.
    assert store.recall(asked) is None
    assert store.recall(GOAL) == CHANGE


def test_politeness_and_a_plural_make_no_difference(tmp_path):
    c = Phrases(tmp_path / "g.json")
    c.teach(GOAL, CHANGE)
    assert c.recall("Please, could you bring the intro light in later?") == CHANGE


@pytest.mark.parametrize("a, b", [("fade red to blue", "fade blue to red"), ("lasers on", "lasers off"), ("go to cue 12", "go to cue 13"), ("", ""), ("please", "the")])
def test_word_order_and_numbers_count(a, b):
    assert not same_request(a, b)


@needs_pincher
def test_pincher_never_runs_what_it_finds(tmp_path):
    """Its built-ins and any shell action are in reach of `match`. None of them is a cue change, so none gets further."""
    p = Pincher(tmp_path / "r.db")
    p.teach(GOAL, CHANGE)
    p._run("teach", "--pattern=make a mark", f"--action=$ touch {tmp_path}/ran")
    for goal in ("make a mark", "process.kill", "system.info"):
        with pytest.raises(GateError, match="not a cue change"):
            p.recall(goal)
    assert not (tmp_path / "ran").exists()


# ---- the post-show hook, against PCHI's real verifier

needs_pchi = pytest.mark.skipif(not os.environ.get("PCHI_STUDIO_DIR"), reason="needs PCHI_STUDIO_DIR")


def chain(n, key=SigningKey(b"k" * 32)):
    out, parent = [], None
    for i in range(n):
        core = {"gate_state": "DENY", "message": f"m{i}", "rule_name": "rule_1", "state_snapshot_hash": "s"}
        h = hashlib.sha256(json.dumps(core, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        out.append({**core, "receipt_id": f"rcpt_{h[:16]}", "decision_hash": h, "parent_decision_hash": parent, "signature": key.sign(h.encode()).signature.hex(), "created_unix_ms": 1000 + i})
        parent = h
    return {"receipts": out, "count": n, "verifying_key": key.verify_key.encode().hex()}


def check(tmp_path, export, **kw):
    f = tmp_path / "e.json"
    f.write_text(json.dumps(export))
    return verify(f, **kw)


@needs_pchi
def test_the_hook_checks_what_the_verifier_does_and_does_not(tmp_path):
    good = chain(3)
    assert check(tmp_path, good, expect_key=good["verifying_key"])["ok"]
    forged = chain(3, SigningKey(b"x" * 32))
    assert check(tmp_path, forged)["ok"], "self-consistent, so only a pinned key can tell"
    assert "expected" in check(tmp_path, forged, expect_key=good["verifying_key"])["problems"][0]
    assert not check(tmp_path, chain(0))["ok"]
    bad = chain(3)
    bad["receipts"][1]["message"] = "edited"
    assert "decision_hash does not match" in check(tmp_path, bad)["problems"][0]


# ---- the witness


def test_a_witness_notices_whatever_it_saw_going_missing(tmp_path):
    w = Witness(tmp_path / "w.jsonl")
    assert w.see(chain(0)) is None
    assert [bool(w.see(chain(n))) for n in (2, 2, 4)] == [True, False, True], "it writes only when the chain grows"
    assert compare(chain(6), w.path) == [], "receipts added since are fine"
    assert "saw 4 receipts, and this export has 3" in compare(chain(3), w.path)[0]
    edited = chain(6)
    edited["receipts"][3]["created_unix_ms"] += 1
    assert "not the ones" in compare(edited, w.path)[0], "every field counts"
    assert "signed with" in compare(chain(6, SigningKey(b"x" * 32)), w.path)[0]
    with pytest.raises(ValueError):
        w.see(chain(3))


def test_a_witness_survives_a_restart_and_a_torn_line(tmp_path):
    p = tmp_path / "w.jsonl"
    Witness(p).see(chain(2))
    with open(p, "a") as f:
        f.write('{"key": "to')
    w = Witness(p)
    assert w.last["count"] == 2 and w.see(chain(3))["count"] == 3
    assert compare(chain(3), p) == []
    p.write_text("junk\n" + p.read_text())
    with pytest.raises(ValueError, match="damaged"):
        compare(chain(3), p)


@needs_pchi
def test_the_hook_uses_the_witness(tmp_path):
    w = Witness(tmp_path / "w.jsonl")
    w.see(chain(3))
    assert check(tmp_path, chain(3), witness=w.path)["ok"]
    assert not check(tmp_path, chain(2), witness=w.path)["ok"]
