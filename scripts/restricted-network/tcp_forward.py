"""Tiny TCP forwarder: lets containers reach the host-only HTTPS proxy.

Listens on 0.0.0.0:<listen_port> and forwards bytes to 127.0.0.1:<target_port>.
Only used for local validation inside the build sandbox; not part of the tasks.
"""
import asyncio, sys

LISTEN_PORT = int(sys.argv[1]); TARGET_PORT = int(sys.argv[2])

async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass

async def handle(client_reader, client_writer):
    try:
        upstream_reader, upstream_writer = await asyncio.open_connection("127.0.0.1", TARGET_PORT)
    except Exception:
        client_writer.close()
        return
    await asyncio.gather(pipe(client_reader, upstream_writer), pipe(upstream_reader, client_writer))

async def main():
    server = await asyncio.start_server(handle, "0.0.0.0", LISTEN_PORT)
    async with server:
        await server.serve_forever()

asyncio.run(main())
