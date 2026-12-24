"""Let local agents read a PCHI show and propose cues for a person to approve."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from .agents import Cudaclaw, LocalLLM, Phrases, Pincher, propose
from .gate import Gate, GateError, McpClient, ToolError, server_command
from .post_show import hook, verify
from .witness import watch


def serve(gate: Gate) -> None:
    """Be the MCP server an agent talks to: pchi-mcp, seen through the gate."""
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            m = json.loads(line)
            method, params = m["method"], m.get("params") or {}
        except (ValueError, KeyError, TypeError):
            reply: dict[str, Any] = {"id": None, "error": {"code": -32700, "message": "that is not a JSON-RPC request"}}
        else:
            if "id" not in m:
                continue
            reply = {"id": m["id"]}
            try:
                if method == "initialize":
                    reply["result"] = gate.client.server
                elif method == "ping":
                    reply["result"] = {}
                elif method == "tools/list":
                    reply["result"] = {"tools": gate.tools()}
                elif method == "tools/call":
                    try:
                        text, bad = gate.call_text(params.get("name", ""), params.get("arguments") or {}), False
                    except (ToolError, GateError) as e:
                        text, bad = str(e), True
                    reply["result"] = {"content": [{"type": "text", "text": text}], "isError": bad}
                else:
                    reply["error"] = {"code": -32601, "message": f"{method} is not supported"}
            except GateError as e:
                reply["error"] = {"code": -32603, "message": str(e)}
        print(json.dumps({"jsonrpc": "2.0", **reply}), flush=True)


def change(a: argparse.Namespace) -> dict[str, Any]:
    c = {"scene": a.scene, "lane": a.lane, "cue": a.cue, "at_ms": a.at_ms, "value": a.value, "said": a.said}
    return {k: v for k, v in c.items() if v is not None}


MATCHERS = {"phrases": Phrases, "cudaclaw": Cudaclaw, "pincher": Pincher}


def store(a: argparse.Namespace, name: str = "") -> Any:
    name = name or a.agent
    return MATCHERS[name](a.pincher_db if name == "pincher" else a.goals)


def main() -> None:
    p = argparse.ArgumentParser(prog="pchi-agent-mcp", description=__doc__,
                                epilog="Environment: PCHI_MCP_BIN, PINCHER_BIN, PCHI_STUDIO_DIR, PCHI_AGENT_KEY and PCHI_TOKEN (if the runtime uses them), SI_LLM_URL, SI_LLM_MODEL, SI_LLM_API_KEY. The operator's PCHI_EDIT_KEY is never passed on.")
    p.add_argument("--runtime", default="127.0.0.1:3100", help="the PCHI runtime (pchi-studio-api) that holds the approval gate")
    p.add_argument("--name", default="superinstance", help="the agent's name in the record")
    p.add_argument("--pincher-db", type=Path, default=Path("pchi-reflexes.db"))
    p.add_argument("--goals", type=Path, default=Path("pchi-goals.json"), help="the phrases that have been taught")
    p.add_argument("--allow-safety-stops", action="store_true", help="also offer pchi_stop_lasers and pchi_stop_motion, which act at once instead of being proposed")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="an MCP server on stdio for any agent that speaks MCP")
    sub.add_parser("config", help="print the MCP client settings that start `serve`")
    sub.add_parser("tools", help="list what an agent is offered")
    for name, text in (("propose", "rehearse and propose one cue change"), ("teach", "teach an agent that a goal means a cue change")):
        s = sub.add_parser(name, help=text)
        if name == "teach":
            s.add_argument("goal")
            s.add_argument("--agent", choices=list(MATCHERS), default="phrases", help="phrases: built in. The others need their own program or package")
        else:
            s.add_argument("--dry-run", action="store_true")
        for f in ("--scene", "--lane", "--cue", "--said"):
            s.add_argument(f, required=True)
        s.add_argument("--at-ms", type=int)
        s.add_argument("--value")
    s = sub.add_parser("run", help="give an agent a goal")
    s.add_argument("goal")
    s.add_argument("--agent", choices=[*MATCHERS, "llm", "auto"], default="auto", help="auto: whatever has been taught the goal, otherwise the local model")
    s.add_argument("--model")
    s.add_argument("--llm-url")
    s = sub.add_parser("post-show", help="pull a governance export and verify it offline")
    s.add_argument("--conductor", metavar="URL", help="default http://127.0.0.1:3000 if neither is given")
    s.add_argument("--from-runtime", metavar="URL", help="the Studio runtime's own chain, where proposals and approvals are recorded")
    s.add_argument("--file", type=Path, help="verify an export already saved")
    s.add_argument("--out", type=Path, default=Path("governance-exports"))
    s.add_argument("--expect-key", help="the verifying key noted at startup")
    s.add_argument("--rules-map", type=Path, help="the .map.json from si-pchi, to name the invariants")
    s.add_argument("--witness", type=Path, help="what `witness` recorded during the show: finds receipts that have gone missing since")
    s = sub.add_parser("witness", help="during the show, on another machine: keep a record of the chain as it grows")
    s.add_argument("--conductor", metavar="URL", help="default http://127.0.0.1:3000 if neither is given")
    s.add_argument("--from-runtime", metavar="URL")
    s.add_argument("--out", type=Path, default=Path("witness.jsonl"))
    s.add_argument("--every", type=float, default=5, metavar="SECONDS")
    a = p.parse_args()

    def show(x: Any) -> None:
        print(json.dumps(x, indent=2, ensure_ascii=False))

    try:
        if a.cmd == "config":
            command = shutil.which("pchi-agent-mcp") or "pchi-agent-mcp"
            return show({"mcpServers": {"pchi": {"command": command, "args": ["--runtime", a.runtime, "--name", a.name, "serve"], "env": {"PCHI_MCP_BIN": shutil.which(server_command("", "")[0]) or "pchi-mcp"}}}})
        if a.cmd == "teach":
            store(a).teach(a.goal, change(a))
            return print("taught")
        if a.cmd == "witness":
            if a.conductor and a.from_runtime:
                p.error("one chain per witness: run a second one for the other")
            return watch(a.from_runtime or a.conductor or "http://127.0.0.1:3000", "runtime" if a.from_runtime else "conductor", a.out, a.every)
        if a.cmd == "post-show":
            if a.file:
                results = [verify(a.file, a.expect_key, a.rules_map, a.witness)]
            else:
                todo = [(u, w) for u, w in ((a.conductor, "conductor"), (a.from_runtime, "runtime")) if u] or [("http://127.0.0.1:3000", "conductor")]
                if (a.expect_key or a.witness) and len(todo) > 1:
                    p.error("--expect-key and --witness go with one export at a time: each chain has its own")
                results = [hook(u, w, a.out, a.expect_key, a.rules_map if w == "conductor" else None, a.witness) for u, w in todo]
            show(results)
            sys.exit(0 if all(r["ok"] for r in results) else 1)

        client = McpClient(server_command(a.runtime, a.name))
        try:
            gate = Gate(client, a.name, a.allow_safety_stops)
            if a.cmd == "serve":
                serve(gate)
            elif a.cmd == "tools":
                show([{"name": t["name"], "description": t["description"]} for t in gate.tools()])
            elif a.cmd == "propose":
                show(propose(gate, change(a), a.dry_run))
            elif a.cmd == "run":
                for name in ["phrases", "pincher"] if a.agent == "auto" else [a.agent] if a.agent in MATCHERS else []:
                    if a.agent == "auto" and not (a.pincher_db if name == "pincher" else a.goals).exists():
                        continue
                    try:
                        known = store(a, name).recall(a.goal)
                    except GateError as e:
                        if a.agent != "auto" or name == "phrases":
                            raise
                        print(f"pchi-agent-mcp: going on without {name}: {e}", file=sys.stderr)
                        continue
                    if known:
                        show({"agent": name, **propose(gate, known)})
                        break
                    if a.agent == name:
                        show({"agent": name, "proposed": False, "answer": "it has not been taught anything that clearly means this"})
                        sys.exit(3)
                else:
                    r = LocalLLM(a.llm_url, a.model).run(gate, a.goal)
                    show({"agent": "llm", **r})
                    sys.exit(0 if r.get("proposed") else 3)
        finally:
            client.close()
    except (GateError, ToolError, ValueError, OSError) as e:
        sys.exit(f"pchi-agent-mcp: {e}")


if __name__ == "__main__":
    main()
