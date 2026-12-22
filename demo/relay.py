"""Passes bytes between two addresses (HOST:PORT or unix:PATH). In the demo it is the network between two bridges:
kill it and they are partitioned, start it again and the link is back."""

import asyncio
import os
import sys


async def main(listen: str, to: str) -> None:
    async def pump(r, w):
        try:
            while data := await r.read(65536):
                w.write(data)
                await w.drain()
        except OSError:
            pass
        w.close()

    async def accept(r, w):
        try:
            r2, w2 = await (asyncio.open_unix_connection(to[5:]) if to.startswith("unix:") else asyncio.open_connection(*to.rsplit(":", 1)))
        except OSError:
            return w.close()
        await asyncio.gather(pump(r, w2), pump(r2, w))

    if listen.startswith("unix:"):
        if os.path.exists(listen[5:]):
            os.unlink(listen[5:])
        server = await asyncio.start_unix_server(accept, listen[5:])
    else:
        server = await asyncio.start_server(accept, *listen.rsplit(":", 1))
    await server.serve_forever()


try:
    asyncio.run(main(*sys.argv[1:]))
except KeyboardInterrupt:
    pass
