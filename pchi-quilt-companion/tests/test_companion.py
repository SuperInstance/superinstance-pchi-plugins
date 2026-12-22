import asyncio
import json
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from pchi_common import Conductor, basic_auth
from pchi_quilt_companion.rules import parse
from pchi_quilt_companion.server import Companion, summarize

EXPORT = {"verifying_key": "k", "count": 2, "receipts": [
    {"receipt_id": f"r{i}", "rule_name": "rule_1", "gate_state": "DENY", "message": "m", "created_unix_ms": i, "state_snapshot_hash": "s", "signature": "x", "decision_hash": f"h{i}", "parent_decision_hash": "h0" if i else None} for i in range(2)]}


def test_rules_are_read_as_the_conductor_numbers_them():
    text = '# c\nharmony(1e-12)\nif a.b > 4.0 then\n  deny("too much")\nend\nif show.entering == "X and Y" and\n  readiness.l != "ready" or m.kick == true\nthen\n  escalate("hm")\n  residual()\nend\n'
    a, b = parse(text, {"rule_1": {"invariant": "limit"}})
    assert (a["label"], a["action"], a["message"], a["terms"][0]["value"]) == ("limit", "deny", "too much", 4.0)
    assert b["rule"] == "rule_2" and [t["value"] for t in b["terms"]] == ["X and Y", "ready", True] and b["connectors"] == ["and", "or"]


def test_the_bundled_kraken_rules_can_be_drawn():
    import os
    if root := os.environ.get("PCHI_STUDIO_DIR"):
        assert len(parse((Path(root) / "pchi-schema/examples/kraken-tentacle.only-pchi").read_text(), {})) == 6


def test_a_broken_link_shows():
    assert summarize(EXPORT)["linked"]
    bad = json.loads(json.dumps(EXPORT))
    bad["receipts"][1]["parent_decision_hash"] = None
    assert not summarize(bad)["linked"]


async def _with(password, check):
    asked = []

    async def route(req):
        asked.append((req.method, req.path, req.headers.get("Authorization")))
        return web.json_response(EXPORT if "gov" in req.path else {"plan": []})

    up = web.Application()
    up.router.add_route("*", "/{x:.*}", route)
    async with TestServer(up) as s, Conductor("127.0.0.1", s.port, 1, password=password or "") as c:
        async with TestClient(TestServer(Companion(c, [], password).app())) as client:
            await check(client, asked)


def test_the_companion_is_no_way_round_the_password():
    async def check(client, asked):
        for path in ("/", "/api/state", "/api/governance", "/api/events"):
            assert (await client.get(path)).status == 401
            assert (await client.get(path, headers={"Authorization": basic_auth("wrong")})).status == 401
        assert not asked
        ok = await client.get("/api/state", headers={"Authorization": basic_auth("pä:ss")})
        assert ok.status == 200 and asked[0][2] == basic_auth("pä:ss")
    asyncio.run(_with("pä:ss", check))


@pytest.mark.parametrize("method", ["post", "put", "delete", "patch"])
def test_nothing_but_get_gets_through(method):
    async def check(client, asked):
        for path in ("/api/state", "/api/governance", "/"):
            assert (await getattr(client, method)(path)).status == 405
        assert (await client.get("/api/state")).status == 200
        assert {m for m, *_ in asked} == {"GET"}
    asyncio.run(_with(None, check))


def test_a_missing_conductor_is_said_not_hidden():
    async def go():
        async with Conductor("127.0.0.1", 1, 1, password="") as c, TestClient(TestServer(Companion(c, [], None).app())) as client:
            r = await client.get("/api/state")
            assert r.status == 502 and "no answer" in (await r.json())["error"]
    asyncio.run(go())
