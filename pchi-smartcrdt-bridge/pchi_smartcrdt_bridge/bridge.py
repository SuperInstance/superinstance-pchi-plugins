"""Keep the show state of several primeswarm-pchi conductors in step, over links that come and go."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import socket
import time
from pathlib import Path

import aiohttp

from pchi_common import Conductor

from .log import ShowLog
from .mirror import Mirror
from .peers import Peers

log = logging.getLogger("pchi_smartcrdt_bridge")
POLL_EVERY = 1.0
MIN_GAP = 0.05


async def run(args: argparse.Namespace) -> None:
    path = Path(args.log_dir) / f"{args.session}.{args.node}.jsonl"
    book = ShowLog(args.node, path, args.stale_hours * 3600)
    if book.archived:
        log.warning("the log was more than %g h old: set aside as %s, starting empty", args.stale_hours, book.archived.name)
    elif book.registers:
        log.info("picked up %d change(s) from %s", len(book.ops), path)
    mirror = Mirror(book, args.department or None)
    bell = asyncio.Event()
    peers = Peers(mirror, args.session, os.environ.get("PCHI_BRIDGE_SECRET"), bell.set)

    async def on_event(_event: object) -> None:
        bell.set()

    async def drive(conductor: Conductor) -> None:
        up = None
        while True:
            try:
                await asyncio.wait_for(bell.wait(), POLL_EVERY)
            except asyncio.TimeoutError:
                pass
            bell.clear()
            try:
                snap = await conductor.get("/state")
            except PermissionError as e:
                raise SystemExit(str(e))
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError) as e:
                if up is not False:
                    log.warning("no conductor at %s (%s): the log keeps syncing, and is played back when it returns", conductor.base, type(e).__name__)
                up = False
                mirror.lost()
                await asyncio.sleep(MIN_GAP)
                continue
            if not up:
                log.info("conductor at %s is up", conductor.base)
            up = True
            before, was = len(book.ops), mirror.refused
            mirror.observe(snap, time.monotonic())
            if len(book.ops) != before:
                log.info("%d change(s) from the conductor", len(book.ops) - before)
                peers.kick()
            for m in mirror.actions(snap, time.monotonic()):
                conductor.send(m)
                data = m["payload"]["data"]
                if data.get("kind") in ("plan", "enter"):
                    log.info("-> conductor: %s %s", data["kind"], data.get("state") or data.get("states"))
            if mirror.refused and mirror.refused != was:
                log.warning("%s", mirror.refused)
            await asyncio.sleep(MIN_GAP)  # A burst of events needs one look, not one each.

    stop = asyncio.Event()
    for s in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(s, stop.set)
    async with Conductor(args.host, args.http_port, args.feed_port, args.udp_port) as conductor:
        server = await peers.serve(args.listen) if args.listen else None
        tasks = [asyncio.create_task(c) for c in (stop.wait(), drive(conductor), conductor.listen(on_event), *map(peers.dial, args.peer))]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                t.result()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if server:
                server.close()
            book.close()


def main() -> None:
    p = argparse.ArgumentParser(prog="pchi-smartcrdt-bridge", description=__doc__, epilog="Environment: PCHI_DASHBOARD_PASSWORD (the conductor's), PCHI_BRIDGE_SECRET (shared by all bridges; required beyond this machine).")
    p.add_argument("--node", default=socket.gethostname(), help="this bridge's name, unique among its peers")
    p.add_argument("--session", default="show", help="peers must match; use a new one per show")
    p.add_argument("--listen", metavar="ADDR", help="HOST:PORT or unix:PATH for peers to connect to")
    p.add_argument("--peer", metavar="ADDR", action="append", default=[], help="a peer's --listen address (repeatable)")
    p.add_argument("--log-dir", default="./smartcrdt-log")
    p.add_argument("--stale-hours", type=float, default=12, help="set aside a log untouched for this long instead of replaying it")
    p.add_argument("--department", default="show-sync", help="the department this bridge reports its own health as ('' for none)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--http-port", type=int, default=3000)
    p.add_argument("--feed-port", type=int, default=8889)
    p.add_argument("--udp-port", type=int, default=8888)
    args = p.parse_args()
    for name in (args.node, args.session):
        if not name or not all(c.isalnum() or c in "-_." for c in name):
            p.error(f"{name!r}: use letters, digits, '-', '_' and '.'")
    logging.basicConfig(level=logging.INFO, format=f"%(asctime)s [{args.node}] %(message)s")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
