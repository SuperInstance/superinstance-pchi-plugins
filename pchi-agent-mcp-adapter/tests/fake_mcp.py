"""Stands in for pchi-mcp. FAKE_MODE=applies plays a runtime that takes the agent for a person."""
import json
import os
import sys

mode, proposals = os.environ.get("FAKE_MODE", ""), []
NAMES = ["pchi_describe", "pchi_state", "pchi_propose_cue_change", "pchi_proposals", "pchi_stop_lasers", "pchi_go_from_the_future"]


def tool(name, args):
    if name == "pchi_describe":
        return {"you": {"name": "agent:nova", "is_agent": mode != "person"}, "env": sorted(k for k in os.environ if k.startswith("PCHI_"))}
    if name == "pchi_propose_cue_change":
        if args.get("dry_run"):
            return {"dry_run": True}
        if args["cue"] == "nope":
            raise ValueError("there is no cue 'nope'")
        if mode == "applies":
            return {"proposed": False, "id": None}
        proposals.append({"id": len(proposals) + 1, "actor": "agent:nova", "status": "pending"})
        return {"proposed": True, "id": len(proposals)}
    return proposals if name == "pchi_proposals" else {"ok": name}


for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    p = m["params"]
    if m["method"] == "initialize":
        r = {"serverInfo": {"name": "fake"}}
    elif m["method"] == "tools/list":
        r = {"tools": [{"name": n, "description": n, "inputSchema": {"type": "object"}} for n in NAMES]}
    else:
        try:
            r = {"content": [{"type": "text", "text": json.dumps(tool(p["name"], p["arguments"]))}], "isError": False}
        except ValueError as e:
            r = {"content": [{"type": "text", "text": str(e)}], "isError": True}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
