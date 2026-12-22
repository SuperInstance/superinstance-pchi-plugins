"""The examples are run, so that they stay true."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
SI = os.environ.get("SI_PCHI_BIN") or shutil.which("si-pchi")
needs_si = pytest.mark.skipif(not SI, reason="needs si-pchi (set SI_PCHI_BIN)")


def compile_rules(name, out):
    return subprocess.run([SI, "compile-rules", HERE / "rules" / f"{name}.toml", "--out", out, "--strict"], capture_output=True, text=True)


@needs_si
@pytest.mark.parametrize("name,rules", [("strobe-safety", 3), ("laser-show", 8)])
def test_rule_examples_compile_without_warnings(tmp_path, name, rules):
    r = compile_rules(name, tmp_path / "out")
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith(f"{rules} rule(s)")


@needs_si
def test_the_contradiction_is_explained_and_nothing_is_written(tmp_path):
    r = compile_rules("contradiction", tmp_path / "out")
    assert r.returncode == 1 and not (tmp_path / "out").exists()
    assert "never enter FINALE" in r.stderr and "`crew-in-place`" in r.stderr and "`stage-clear`" in r.stderr


def test_the_department_speaks_pchi():
    r = subprocess.run([sys.executable, HERE / "department.py", "--once"], capture_output=True, text=True, check=True)
    beat, report = json.loads(r.stdout)
    assert beat["type"] == "heartbeat" and report["payload"]["data"]["department"] == "media"


def test_the_agent_finds_the_crowded_cue():
    sys.path.insert(0, str(HERE / "agents"))
    from late_cue_agent import crowded

    cue = lambda i, t: {"id": i, "at_ms": t}  # noqa: E731
    show = {"states": [{"id": "PRE"}, {"id": "INTRO", "timeline": {"lanes": [{"id": "light", "cues": [cue("l1", 500), cue("l2", 5000)]}, {"id": "audio", "cues": [cue("a1", 800)]}]}}]}
    change = crowded(show, 400)
    assert (change["scene"], change["lane"], change["cue"], change["at_ms"]) == ("INTRO", "audio", "a1", 900)
    assert crowded(show, 300) is None
