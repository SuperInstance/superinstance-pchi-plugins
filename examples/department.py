#!/usr/bin/env python3
"""Make your own tool a PCHI department, in about twenty lines.

It reports readiness and sends heartbeats, so the conductor can tell "not ready" from "gone". This one watches free disk
space on a media server; put your own check in `check()`.

    python examples/department.py --once     # print the messages instead of sending them
    python examples/department.py            # report to a conductor on this machine until Ctrl+C
"""

import argparse
import json
import shutil
import socket
import time

from pchi_common import heartbeat, show_state

SOURCE = "media_server_1"  # unique per tool: the conductor tracks who is alive by this
DEPARTMENT = "media"  # what rules and people call it: readiness.media


def check() -> tuple[str, str | None]:
    """ready, degraded or not_ready, and why."""
    disk = shutil.disk_usage("/")
    free = disk.free / disk.total
    if free < 0.02:
        return "not_ready", f"only {free:.0%} of the disk is free"
    if free < 0.10:
        return "degraded", f"{free:.0%} of the disk is free"
    return "ready", None


def messages() -> list[dict]:
    status, detail = check()
    return [heartbeat(SOURCE), show_state(SOURCE, kind="readiness", department=DEPARTMENT, status=status, detail=detail)]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8888)
    p.add_argument("--once", action="store_true", help="print one round of messages and stop")
    a = p.parse_args()
    if a.once:
        print(json.dumps(messages(), indent=2))
    else:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            while True:  # well inside the 15 s after which the conductor calls a silent source offline
                for m in messages():
                    sock.sendto(json.dumps(m).encode(), (a.host, a.port))
                time.sleep(4)
        except KeyboardInterrupt:
            pass
