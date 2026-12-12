"""Run a real Pounce supervisor with a separate ephemeral port per worker."""

import asyncio
import json
import os
import signal
import sys
import threading
from pathlib import Path

from chirp import Response
from pounce import ServerConfig
from pounce.net.listener import create_listener
from pounce.supervisor import Supervisor

from plume.chirp_plugin import route_app
from plume.live_sqlite import SQLiteLiveHub


async def serve(folder: Path) -> None:
    hub = SQLiteLiveHub(folder / "live.db", poll_interval=0.025)
    root = Path(__file__).resolve().parents[1] / "examples" / "live" / "runs"
    app = route_app(root, live=hub, managed_assets="bundle")

    @app.route("/identity")
    async def identity():
        return Response(f"{os.getpid()}-{threading.get_native_id()}")

    @app.route("/publish", methods=["POST"])
    async def publish():
        await hub.publish_async("tenants/beta/feed", [{"text": "private"}])
        seq = await hub.publish_async("tenants/acme/feed", [{"text": "public update"}])
        return Response(str(seq))

    app.freeze()
    config = ServerConfig(host="127.0.0.1", port=0, workers=2, worker_mode="async", shutdown_timeout=2)
    supervisor = Supervisor(config, app)
    # Pin each request to a known worker without relying on OS load balancing.
    sockets = [create_listener(config) for _ in range(2)]
    try:
        ports = folder / "ports.tmp"
        ports.write_text(json.dumps([s.getsockname()[1] for s in sockets]))
        ports.replace(folder / "ports.json")
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGTERM, supervisor.shutdown)
        await asyncio.to_thread(supervisor.run, sockets)
    finally:
        for sock in sockets:
            sock.close()


if __name__ == "__main__":
    asyncio.run(serve(Path(sys.argv[1])))
