"""What every plugin needs to talk to an unmodified primeswarm-pchi: its message shape, its HTTP routes, its feed."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
import time
from typing import Any, Awaitable, Callable, Optional

import aiohttp

def basic_auth(password: str) -> str:
    """The Authorization header for PCHI_DASHBOARD_PASSWORD. The conductor's user name is fixed."""
    return "Basic " + base64.b64encode(f"operator:{password}".encode()).decode()


def message(kind: str, payload_type: str, data: dict[str, Any], source: str) -> dict[str, Any]:
    """The JSON the conductor's UDP loop parses. Snake case: pchi-v2.0-schema.json says camelCase, the Rust types do not."""
    return {
        "version": "2.0.0",
        "type": kind,
        "source_id": source,
        "timestamp": time.time() * 1000,
        "pir_invariants": {
            "equilibrium_check": {"residual": 0.0, "precision": 1e-12, "sign_sequence": []},
            "coherence_gap": 0.0,
            "curvature_signature": "0.0, 0.0, 0.0",
            "residual": 0.0,
        },
        "payload": {"payloadType": payload_type, "data": data},
    }


def show_state(source: str, **data: Any) -> dict[str, Any]:
    return message("show_state", "show_state", data, source)


def heartbeat(source: str) -> dict[str, Any]:
    return message("heartbeat", "control_parameter", {"target_id": source, "parameter": "heartbeat", "value": 1.0}, source)


class Conductor:
    """One primeswarm-pchi. HTTP on 3000 (behind PCHI_DASHBOARD_PASSWORD), events on 8889, messages in on UDP 8888."""

    def __init__(self, host: str = "127.0.0.1", http_port: int = 3000, feed_port: int = 8889, udp_port: int = 8888,
                 password: Optional[str] = None):
        self.base = f"http://{host}:{http_port}"
        self.feed_url = f"ws://{host}:{feed_port}"
        self.udp = (host, udp_port)
        password = os.environ.get("PCHI_DASHBOARD_PASSWORD") if password is None else password
        self.headers = {"Authorization": basic_auth(password)} if password else {}
        self._session: Optional[aiohttp.ClientSession] = None
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    async def __aenter__(self) -> "Conductor":
        self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3))
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self._session.close()
        self._sock.close()

    async def get(self, path: str) -> Any:
        async with self._session.get(self.base + path, headers=self.headers) as r:
            if r.status == 401:
                raise PermissionError("the conductor wants a password: set PCHI_DASHBOARD_PASSWORD")
            r.raise_for_status()
            return await r.json()

    def send(self, msg: dict[str, Any]) -> None:
        try:
            self._sock.sendto(json.dumps(msg).encode(), self.udp)
        except OSError:
            pass  # A conductor that is down refuses datagrams. Whoever polls it notices and says so.

    async def listen(self, on_event: Callable[[Optional[dict[str, Any]]], Awaitable[None]]) -> None:
        """Every event the conductor broadcasts, reconnecting for ever. Called with None on each (re)connection.

        This is port 8889. The /ws route on 3000 sends one snapshot of scene objects and then only answers `get_state`;
        it carries no show state and pushes nothing.
        """
        while True:
            try:
                async with self._session.ws_connect(self.feed_url, timeout=aiohttp.ClientWSTimeout(ws_close=2)) as ws:
                    await on_event(None)
                    async for m in ws:
                        try:
                            event = json.loads(m.data)
                        except (ValueError, TypeError):
                            continue
                        if isinstance(event, dict):
                            await on_event(event)
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
                pass
            await asyncio.sleep(1)
