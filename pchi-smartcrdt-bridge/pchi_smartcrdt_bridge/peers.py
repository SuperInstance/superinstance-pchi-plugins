"""Bridge-to-bridge links: newline-delimited JSON over TCP or a unix socket.

Every frame carries the sender's vector clock and whatever ops the receiver's last clock lacked, so a link that drops
and comes back needs no special recovery. With a secret, each frame is authenticated against both ends' fresh nonces and
a counter, so it cannot be forged, replayed or reordered. It is not encrypted: cross an untrusted network in a tunnel.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import time
from typing import Callable, Optional

from .mirror import Mirror

log = logging.getLogger("pchi_smartcrdt_bridge")
MAX_FRAME = 8 * 1024 * 1024
OPS_PER_FRAME = 500
SILENT = 6.0


def _local(address: str) -> bool:
    if address.startswith("unix:"):
        return True
    host = address.rsplit(":", 1)[0].strip("[]")
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _host_port(address: str) -> tuple[str, int]:
    host, sep, port = address.rpartition(":")
    if not sep or not port.isdigit():
        raise SystemExit(f"{address!r} is not HOST:PORT or unix:PATH")
    return host.strip("[]"), int(port)


class Peers:
    def __init__(self, mirror: Mirror, session: str, secret: Optional[str], changed: Callable[[], None]):
        self.mirror, self.session, self.changed = mirror, session, changed
        self.key = secret.encode() if secret else None
        self._links: set[asyncio.Event] = set()

    def kick(self) -> None:
        for e in self._links:
            e.set()

    async def serve(self, address: str) -> asyncio.AbstractServer:
        self._require_secret(address)

        async def accept(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
            await self._link(r, w, None)

        if address.startswith("unix:"):
            return await asyncio.start_unix_server(accept, address[5:], limit=MAX_FRAME)
        host, port = _host_port(address)
        return await asyncio.start_server(accept, host, port, limit=MAX_FRAME)

    async def dial(self, address: str) -> None:
        self._require_secret(address)
        self.mirror.peers.setdefault(address, float("-inf"))
        while True:
            try:
                if address.startswith("unix:"):
                    r, w = await asyncio.wait_for(asyncio.open_unix_connection(address[5:], limit=MAX_FRAME), 3)
                else:
                    r, w = await asyncio.wait_for(asyncio.open_connection(*_host_port(address), limit=MAX_FRAME), 3)
                await self._link(r, w, address)
            except (OSError, asyncio.TimeoutError):
                pass
            await asyncio.sleep(1)

    def _require_secret(self, address: str) -> None:
        if not self.key and not _local(address):
            raise SystemExit(f"{address} is reachable from other machines, and whoever connects can move the show: set PCHI_BRIDGE_SECRET (the same on every bridge)")

    def _mac(self, to: str, frm: str, n: int, body: str) -> str:
        return hmac.new(self.key, f"{to}|{frm}|{n}|{body}".encode(), hashlib.sha256).hexdigest() if self.key else ""

    async def _link(self, r: asyncio.StreamReader, w: asyncio.StreamWriter, address: Optional[str]) -> None:
        kicked = asyncio.Event()
        kicked.set()
        clock: Optional[dict[str, int]] = None
        mine = secrets.token_hex(16)

        async def put(obj: dict) -> None:
            w.write(json.dumps(obj, separators=(",", ":")).encode() + b"\n")
            await asyncio.wait_for(w.drain(), SILENT)

        async def send(theirs: str) -> None:
            n = 0
            while True:
                try:
                    await asyncio.wait_for(kicked.wait(), 1.0)
                except asyncio.TimeoutError:
                    pass
                kicked.clear()
                ops = self.mirror.log.missing_from(clock)[:OPS_PER_FRAME] if clock is not None else []
                body = json.dumps({"node": self.mirror.log.node, "session": self.session, "clock": self.mirror.log.clock.to_dict(),
                                   "ages": self.mirror.ages(time.monotonic()), "ops": ops}, separators=(",", ":"))
                await put({"b": body, "m": self._mac(theirs, mine, n, body)})
                n += 1

        async def receive(theirs: str) -> None:
            nonlocal clock
            n = 0
            while line := await asyncio.wait_for(r.readline(), SILENT):
                frame = json.loads(line)
                body = frame["b"]
                if self.key and not hmac.compare_digest(self._mac(mine, theirs, n, body), str(frame["m"])):
                    raise ValueError("a frame that is not signed with this bridge's PCHI_BRIDGE_SECRET")
                n += 1
                m = json.loads(body)
                if m["session"] != self.session:
                    raise ValueError(f"it is in session {m['session']!r}, this bridge is in {self.session!r}")
                if m["node"] == self.mirror.log.node:
                    raise ValueError(f"it is also called {m['node']!r}: every bridge needs its own --node")
                first = clock is None
                clock = {str(k): int(v) for k, v in m["clock"].items()}
                if address:
                    self.mirror.peers.pop(address, None)
                self.mirror.hear_peer(m["node"], m["ages"], time.monotonic())
                if new := self.mirror.log.merge(m["ops"]):
                    log.info("%d change(s) from %s", new, m["node"])
                    self.kick()
                    self.changed()
                elif first:
                    kicked.set()

        tasks: list[asyncio.Task] = []
        try:
            await put({"nonce": mine})
            theirs = str(json.loads(await asyncio.wait_for(r.readline(), SILENT))["nonce"])
            self._links.add(kicked)
            tasks = [asyncio.create_task(send(theirs)), asyncio.create_task(receive(theirs))]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                t.result()
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError):
            pass
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("dropped the link with a peer (%s): %s", address or "incoming", e)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._links.discard(kicked)
            w.close()
