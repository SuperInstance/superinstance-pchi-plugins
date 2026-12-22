"""A read-only window on a primeswarm-pchi: serves the canvas, and relays the conductor's GET routes to it.

The browser cannot ask the conductor itself: it sends no CORS headers, and its live feed (8889) is a second origin. So
this process holds the dashboard password and asks. It only ever sends GETs, and has no route that changes anything.
"""

from __future__ import annotations

import argparse
import asyncio
import hmac
import ipaddress
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any, Optional

import aiohttp
from aiohttp import web

from pchi_common import Conductor, basic_auth

from .rules import parse

WEB = Path(__file__).parent / "web"
RECENT = 200


def summarize(export: dict[str, Any]) -> dict[str, Any]:
    receipts = export["receipts"]
    links = all(r.get("parent_decision_hash") == p for r, p in zip(receipts, [None, *(x["decision_hash"] for x in receipts)]))
    counts = Counter((r["rule_name"], r["gate_state"]) for r in receipts)
    keep = ("receipt_id", "rule_name", "gate_state", "message", "created_unix_ms", "state_snapshot_hash")
    return {"count": len(receipts), "verifying_key": export["verifying_key"], "linked": links,
            "by_rule": [{"rule": r, "gate": g, "count": n} for (r, g), n in counts.items()],
            "recent": [{k: r[k] for k in keep} for r in receipts[: -RECENT - 1 : -1]]}


class Companion:
    def __init__(self, conductor: Conductor, rules: list[dict[str, Any]], password: Optional[str]):
        self.c, self.rules, self.password = conductor, rules, password
        self.listeners: set[asyncio.Queue] = set()
        self._gov: tuple[float, Any] = (0.0, None)
        self._gov_lock = asyncio.Lock()

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self.guard])
        app.router.add_get("/", self.index)
        app.router.add_get("/api/state", self.relay(lambda: self.c.get("/state")))
        app.router.add_get("/api/governance", self.relay(self.governance))
        app.router.add_get("/api/scene", self.relay(self.scene))
        app.router.add_get("/api/rules", self.relay(self.get_rules))
        app.router.add_get("/api/events", self.events)
        app.router.add_static("/assets", WEB / "assets")

        async def feed(_app: web.Application):
            task = asyncio.create_task(self.c.listen(self.publish))
            yield
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        app.cleanup_ctx.append(feed)
        return app

    @web.middleware
    async def guard(self, request: web.Request, handler):
        # This holds the conductor's password, so it must not be a way round it.
        if self.password:
            given = request.headers.get("Authorization", "")
            if not hmac.compare_digest(given.encode(errors="replace"), basic_auth(self.password).encode()):
                return web.Response(status=401, text="Authentication required", headers={"WWW-Authenticate": 'Basic realm="pchi-quilt-companion"'})
        r = await handler(request)
        if not r.prepared:
            r.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
            r.headers["Cache-Control"] = "no-store"
        return r

    def relay(self, what):
        async def handler(_request: web.Request) -> web.Response:
            try:
                return web.json_response(await what())
            except PermissionError as e:
                return web.json_response({"error": str(e)}, status=502)
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError, KeyError) as e:
                return web.json_response({"error": f"no answer from the conductor at {self.c.base} ({type(e).__name__})"}, status=502)
        return handler

    async def index(self, _request: web.Request) -> web.FileResponse:
        return web.FileResponse(WEB / "index.html")

    async def get_rules(self) -> Any:
        return self.rules

    async def governance(self) -> Any:
        async with self._gov_lock:  # The export is the whole chain, every time. One fetch serves everyone watching.
            if time.monotonic() - self._gov[0] > 0.5:
                self._gov = (time.monotonic(), summarize(await self.c.get("/governance/export")))
            return self._gov[1]

    async def scene(self) -> Any:
        """Tempo and equilibrium, which only /ws on the dashboard port gives: one snapshot on connecting."""
        async with self.c._session.ws_connect(self.c.base.replace("http", "ws", 1) + "/ws", headers=self.c.headers) as ws:
            s = json.loads((await ws.receive(timeout=3)).data)["state"]
        return {"objects": len(s["objects"]), "musical_context": s["musical_context"], "equilibrium": s["equilibrium"]}

    async def publish(self, event: Optional[dict[str, Any]]) -> None:
        kind = event["type"] if event else "connected"
        for q in self.listeners:
            if not q.full():
                q.put_nowait(kind)

    async def events(self, request: web.Request) -> web.StreamResponse:
        r = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
        await r.prepare(request)
        q: asyncio.Queue = asyncio.Queue(50)
        self.listeners.add(q)
        try:
            while True:
                try:
                    await r.write(f"data: {json.dumps(await asyncio.wait_for(q.get(), 15))}\n\n".encode())
                except asyncio.TimeoutError:
                    await r.write(b": still here\n\n")
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self.listeners.discard(q)
        return r


async def run(a: argparse.Namespace) -> None:
    rules: list = []
    if a.rules:
        m = a.rules_map or Path(f"{a.rules}.map.json")
        try:
            rules = parse(a.rules.read_text(), json.loads(m.read_text())["rules"] if m.exists() else {})
        except ValueError as e:
            print(f"rules not drawn: {a.rules}: {e}", flush=True)
    async with Conductor(a.host, a.http_port, a.feed_port) as c:
        runner = web.AppRunner(Companion(c, rules, os.environ.get("PCHI_DASHBOARD_PASSWORD")).app())
        await runner.setup()
        await web.TCPSite(runner, a.bind, a.port).start()
        print(f"quilt companion on http://{a.bind}:{a.port}, watching {c.base}", flush=True)
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()


def main() -> None:
    p = argparse.ArgumentParser(prog="pchi-quilt-companion", description=__doc__.splitlines()[0], epilog="Environment: PCHI_DASHBOARD_PASSWORD. If set, viewers must give it too (user: operator).")
    p.add_argument("--bind", default="127.0.0.1")
    p.add_argument("--port", type=int, default=3200)
    p.add_argument("--host", default="127.0.0.1", help="the conductor")
    p.add_argument("--http-port", type=int, default=3000)
    p.add_argument("--feed-port", type=int, default=8889)
    p.add_argument("--rules", type=Path, default=os.environ.get("PCHI_RULES_FILE"), help="the .only-pchi the conductor runs, to draw its gates")
    p.add_argument("--rules-map", type=Path, help="default: the .map.json beside --rules")
    a = p.parse_args()
    a.rules = Path(a.rules) if a.rules else None
    if not ipaddress.ip_address(a.bind).is_loopback and not os.environ.get("PCHI_DASHBOARD_PASSWORD"):
        p.error("--bind beyond this machine needs PCHI_DASHBOARD_PASSWORD")
    try:
        asyncio.run(run(a))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
