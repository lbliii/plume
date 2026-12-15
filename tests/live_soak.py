"""Exercise the real two-worker SSE app. Run with free-threaded Python and PYTHON_GIL=0."""

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
from contextlib import AsyncExitStack
from pathlib import Path

import httpx

from test_live_workers import workers


async def frame(lines):
    cursor = None
    async for line in lines:
        if line.startswith("id: "):
            cursor = line[4:]
        if line.startswith("data: "):
            return cursor, json.loads(line[6:])
    raise AssertionError("live stream ended early")


async def soak(urls, clients, seconds):
    async with httpx.AsyncClient(timeout=10, trust_env=False,
                                  limits=httpx.Limits(max_connections=clients + 4)) as client, AsyncExitStack() as stack:
        async def get(url):
            response = await client.get(url)
            response.raise_for_status()
            return response.text

        pid = int((await get(urls[0] + "/identity")).split("-")[0])
        page = await get(urls[0] + "/t/acme")
        generation = json.loads(page.split("data-plume-live>")[1].split("</script>")[0])["generation"]
        path = f"/t/acme?plume-live=1&since=0&generation={generation}"
        streams = []
        for i in range(clients):
            response = await stack.enter_async_context(client.stream("GET", urls[i % 2] + path))
            response.raise_for_status()
            lines = response.aiter_lines()
            assert (await frame(lines))[1] == {"m": "hello"}
            streams.append(lines)
        clock = asyncio.get_running_loop().time
        start = sample = clock()
        rounds = 0
        rss = []
        while clock() - start < seconds:
            reply = await client.post(urls[rounds % 2] + "/publish")
            reply.raise_for_status()
            expected = (reply.text, {"m": "append", "s": "tenant_feed", "html": "<li>public update</li>"})
            events = await asyncio.gather(*(frame(stream) for stream in streams))
            assert events == [expected] * clients, "missed, duplicated or misdirected event"
            rounds += 1
            if clock() >= sample:
                rss.append(int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)])))
                sample += 10
            await asyncio.sleep(0.25)
        print(json.dumps(dict(clients=clients, seconds=seconds, rounds=rounds, server_rss_kib=rss)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", type=int, default=48)
    parser.add_argument("--seconds", type=int, default=120)
    args = parser.parse_args()
    if sys._is_gil_enabled() or args.clients < 2 or args.seconds < 1:
        parser.error("use Python 3.14t with PYTHON_GIL=0, at least two clients and a positive duration")
    with tempfile.TemporaryDirectory() as folder, workers(Path(folder)) as urls:
        asyncio.run(asyncio.wait_for(soak(urls, args.clients, args.seconds), args.seconds + 25))
