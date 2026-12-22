"""An MCP client for pchi-mcp, and the gate every agent call goes through.

The guarantee that an agent can only propose is PCHI's: pchi-mcp marks each request `agent:<name>` and the runtime
refuses an agent anything else. This gate adds what a client can: a closed list of tools, so one added upstream later is
not offered until somebody has looked at it; no operator credentials anywhere near the agent; and a check that what came
back really is a pending proposal.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
from typing import Any, Optional

READ = {"pchi_describe", "pchi_state", "pchi_show", "pchi_doors_check", "pchi_rehearse", "pchi_proposals", "pchi_report", "pchi_memory_recall"}
PROPOSE = {"pchi_propose", "pchi_propose_cue_change"}
DRAFT = {"pchi_memory_remember"}
SAFETY_STOPS = {"pchi_stop_lasers", "pchi_stop_motion"}

# Any of these would let the process holding it act as a person, a peer runtime or an operator.
PERSONS_ONLY = ("PCHI_EDIT_KEY", "PCHI_ROSTER", "PCHI_FAILOVER_KEY", "PCHI_DASHBOARD_PASSWORD", "PCHI_AUDIENCE_TOKEN", "PCHI_PRIMARY_TOKEN", "PCHI_GOVERNANCE_KEY", "PCHI_SESSIONS", "PCHI_BRIDGE_SECRET")


class GateError(Exception):
    """The gate refused, or something came back that is not a proposal."""


class ToolError(Exception):
    """The tool ran and said no, in words an agent can act on."""


def agent_env() -> dict[str, str]:
    """This process's environment without anything only a person should hold."""
    return {k: v for k, v in os.environ.items() if k not in PERSONS_ONLY}


class McpClient:
    """MCP over stdio: one JSON-RPC message a line."""

    def __init__(self, command: list[str], timeout: float = 30):
        self.timeout, self._id = timeout, 0
        try:
            self._p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", env=agent_env())
        except FileNotFoundError:
            raise GateError(f"{command[0]} not found: build it with `cargo build -p pchi-studio-api` in pchi-studio and set PCHI_MCP_BIN")
        self._lines: queue.Queue[Optional[str]] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.server = self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "superinstance-pchi-agent-mcp", "version": "0.2.0"}})
            self._write({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            self.close()
            raise

    def _read(self) -> None:
        for line in self._p.stdout:
            self._lines.put(line)
        self._lines.put(None)

    def _write(self, msg: dict[str, Any]) -> None:
        try:
            self._p.stdin.write(json.dumps(msg) + "\n")
            self._p.stdin.flush()
        except (BrokenPipeError, ValueError):
            raise GateError("the MCP server has exited")

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._id += 1
        self._write({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        while True:
            try:
                line = self._lines.get(timeout=self.timeout)
            except queue.Empty:
                raise GateError(f"the MCP server did not answer {method} in {self.timeout:g} s")
            if line is None:
                self._lines.put(None)
                raise GateError("the MCP server has exited")
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("id") == self._id:
                if "error" in m:
                    raise GateError(f"{method}: {m['error'].get('message')}")
                return m["result"]

    def close(self) -> None:
        self._p.stdin.close()
        try:
            self._p.wait(3)
        except subprocess.TimeoutExpired:
            self._p.kill()
            self._p.wait()


def server_command(runtime: str, name: str) -> list[str]:
    return [os.environ.get("PCHI_MCP_BIN", "pchi-mcp"), "--runtime", runtime, "--name", name]


class Gate:
    def __init__(self, client: McpClient, name: str, allow_safety_stops: bool = False, max_proposals: int = 5):
        self.client, self.name, self.max_proposals = client, name, max_proposals
        self.allowed = READ | PROPOSE | DRAFT | (SAFETY_STOPS if allow_safety_stops else set())
        self.proposed: list[int] = []
        # Before anything else: does the runtime agree that this is an agent? If not, a "proposal" would be an edit.
        you = self.call("pchi_describe", {}).get("you") or {}
        if you.get("is_agent") is not True:
            raise GateError(f"the runtime takes this client for {you.get('name')!r}, not an agent: an edit would be applied, not proposed")

    def tools(self) -> list[dict[str, Any]]:
        return [t for t in self.client.request("tools/list", {})["tools"] if t["name"] in self.allowed]

    def call_text(self, tool: str, args: dict[str, Any]) -> str:
        if tool not in self.allowed:
            raise GateError(f"{tool} is not open to agents here (allowed: {', '.join(sorted(self.allowed))})")
        dry = args.get("dry_run") is True and tool == "pchi_propose_cue_change"
        if tool in PROPOSE and not dry and len(self.proposed) >= self.max_proposals:
            raise GateError(f"already made {self.max_proposals} proposals: a person has to read each one")
        r = self.client.request("tools/call", {"name": tool, "arguments": args})
        text = "".join(c.get("text", "") for c in r.get("content", []))
        if r.get("isError"):
            raise ToolError(text)
        if tool in PROPOSE and not dry:
            self._must_be_pending(text)
        return text

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        text = self.call_text(tool, args)
        try:
            return json.loads(text)
        except ValueError:
            raise ToolError(f"{tool} answered with something that is not whole JSON (pchi-mcp cuts answers at 24,000 characters)")

    def _must_be_pending(self, text: str) -> None:
        result = json.loads(text)
        if result.get("proposed") is not True or not isinstance(result.get("id"), int):
            raise GateError(f"the runtime did not hold this as a proposal; look at the show now: {text[:300]}")
        self.proposed.append(result["id"])
        try:
            listed = {p["id"]: p for p in self.call("pchi_proposals", {})}
        except ToolError:
            return  # Too many to list. The runtime's own answer above already said it is a proposal.
        mine = listed.get(result["id"])
        if not mine or mine["actor"] != f"agent:{self.name}":
            raise GateError(f"proposal {result['id']} is not on the runtime's list under agent:{self.name}")
