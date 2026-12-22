#!/usr/bin/env python3
"""An agent of your own, on the proposal gate: it finds cues that crowd each other and proposes to space them out.

There is no model in it. It shows the shape of any agent: read, decide, rehearse, propose, stop.

    python examples/agents/late_cue_agent.py --runtime 127.0.0.1:3100 --min-gap-ms 400
    python examples/agents/late_cue_agent.py --dry-run
"""

import argparse
import json
import sys

from pchi_agent_mcp.agents import propose
from pchi_agent_mcp.gate import Gate, GateError, McpClient, ToolError, server_command


def crowded(show: dict, min_gap_ms: int) -> dict | None:
    """The first cue in the show that starts too soon after another in its scene, moved to where it would not."""
    for scene in show["states"]:
        cues = sorted(
            ((cue["at_ms"], lane["id"], cue["id"]) for lane in (scene.get("timeline") or {}).get("lanes", []) for cue in lane["cues"]),
        )
        for (before, _, first), (at, lane, cue) in zip(cues, cues[1:]):
            if 0 < at - before < min_gap_ms:
                said = f"it starts {at - before} ms after {first}, and this venue wants {min_gap_ms} ms between cues"
                return {"scene": scene["id"], "lane": lane, "cue": cue, "at_ms": before + min_gap_ms, "said": said}
    return None


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--runtime", default="127.0.0.1:3100")
    p.add_argument("--min-gap-ms", type=int, default=400)
    p.add_argument("--dry-run", action="store_true", help="rehearse only")
    a = p.parse_args()
    client = McpClient(server_command(a.runtime, "spacing"))
    try:
        gate = Gate(client, "spacing", max_proposals=1)
        change = crowded(gate.call("pchi_show", {}), a.min_gap_ms)
        if not change:
            return print("Every cue has room. Nothing to propose.")
        print(json.dumps({"change": change, "result": propose(gate, change, a.dry_run)}, indent=2, ensure_ascii=False))
    except (GateError, ToolError) as e:
        sys.exit(f"late_cue_agent: {e}")
    finally:
        client.close()


if __name__ == "__main__":
    main()
