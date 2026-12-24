"""The built-in versions against the projects they stand in for. Run by the `interop` job in CI, never needed to use the plugins."""

import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

from pchi_agent_mcp.agents import Cudaclaw, Phrases, closeness
from pchi_smartcrdt_bridge.log import ShowLog

if os.environ.get("INTEROP"):  # In CI a missing package is a failure, not a reason to skip.
    import cudaclaw
    import smartcrdt
else:
    cudaclaw = pytest.importorskip("cudaclaw")
    smartcrdt = pytest.importorskip("smartcrdt")

sys.path.insert(0, str(Path(__file__).parent))
from smartcrdt_port import to_smartcrdt  # noqa: E402


def test_the_bridge_reads_a_log_as_smartcrdt_does():
    rnd = random.Random(5)
    for _ in range(200):
        a, b = ShowLog("a"), ShowLog("b")
        for i in range(25):
            key, value = rnd.choice([("current", {"state": f"S{i}", "next_state": None}), ("readiness/x", {"status": "ready", "detail": str(i)})])
            rnd.choice((a, b)).record(key, value, wall_ms=rnd.randint(1, 4))  # Few stamps, so there are many ties.
        (ops, regs, clock), (ops_b, regs_b, clock_b) = to_smartcrdt(a), to_smartcrdt(b)
        ops.merge(ops_b)
        for key, r in regs_b.items():
            regs.setdefault(key, smartcrdt.LWWRegister()).merge(r)
        a.merge(b.missing_from(a.clock))
        assert a.ops == ops.elements() and a.clock == clock.merge(clock_b).to_dict()
        assert a.view() == {k: regs[k].value for k in sorted(regs)}


def test_a_log_file_can_be_handed_over(tmp_path):
    log = ShowLog("a", tmp_path / "show.jsonl")
    log.record("plan", {"show": "Friday", "states": ["INTRO"]})
    log.close()
    before = (tmp_path / "show.jsonl").read_bytes()
    out = json.loads(subprocess.run([sys.executable, Path(__file__).with_name("smartcrdt_port.py"), tmp_path / "show.jsonl"], capture_output=True, text=True, check=True).stdout)
    assert out["registers"]["plan"]["value"]["show"] == "Friday" and (tmp_path / "show.jsonl").read_bytes() == before


GOALS = ["bring the intro lights in later", "bring the intro lights in earlier", "hold the haze", "make the drop brighter", "skip the second chorus"]


@pytest.mark.parametrize("asked", [*GOALS, "could you bring intro lights in later", "bring the intro lights in", "hold haze", "brighter drop", "skip second chorus", "fire the lasers", "...", "the"])
def test_cudaclaw_and_the_built_in_matcher_take_the_same_file_and_agree(tmp_path, asked):
    path = tmp_path / "goals.json"
    for i, goal in enumerate(GOALS):
        Phrases(path).teach(goal, {"scene": "S", "lane": "l", "cue": f"c{i}", "at_ms": i, "said": "x"})
    assert Phrases(path).recall(asked) == Cudaclaw(path).recall(asked)
    for goal in GOALS:
        assert closeness(asked, goal) == pytest.approx(cudaclaw.CudaClaw()._cosine(asked, goal, 2048), abs=0.08)


@pytest.mark.parametrize("name", ["cudaclaw", "smartcrdt"])
def test_the_guide_to_the_original_tools_works_as_written(name):
    text = (Path(__file__).parent.parent / "docs/original-tools.md").read_text()
    (code,) = [block.split("```")[0] for block in text.split("```python\n")[1:] if f"from {name} " in block]
    exec(code, {})
