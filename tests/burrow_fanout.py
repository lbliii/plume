"""Run with PYTHON_GIL=0 python tests/burrow_fanout.py."""
import json
import sqlite3
import sys
from contextlib import ExitStack, closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import Request, urlopen

from chirp.data import shape
from chirp.data._burrow import SharedRows, Window
from pounce.testing import TestServer
import test_burrow as demo

from plume.page import Page

WINDOW = Window("notes", "tenant", "room", ("id", "body"), 50)


@shape(WINDOW.sql, scope=WINDOW.tenant)
@dataclass(frozen=True, slots=True)
class BenchmarkNote:
    id: int
    body: str


def read(response):
    size = 0
    data = None
    while True:
        line = response.readline()
        if not line:
            raise EOFError("Lost subscriber")
        size += len(line)
        if line.startswith(b"data:"):
            data = json.loads(line[5:])
        if not line.strip():
            if data is not None:
                return data, size
            size = 0


def trial(viewers, version):
    with TemporaryDirectory() as directory, ExitStack() as stack:
        root, path = demo.setup(Path(directory), window=WINDOW)
        db = stack.enter_context(closing(sqlite3.connect(path)))
        with db:
            db.executemany("INSERT INTO notes VALUES (?,1,1,?)", [(i, f"note {i}") for i in range(4, 52)])
        host = demo.Host(path, window=WINDOW, model=BenchmarkNote)
        stack.callback(lambda: demo.run(host.db.disconnect()))
        app = demo.route_app(root, managed_assets="bundle", **host.options())
        server = stack.enter_context(TestServer(app, worker_mode="async", shutdown_timeout=2))
        clients = []
        for i in range(viewers):
            req = Request(server.url + "/a?plume-live=" + version, headers={"viewer": str(i)})
            response = stack.enter_context(urlopen(req, timeout=8))
            assert read(response)[0]["m"] == "hello"
            snapshot, _ = read(response)
            assert snapshot["html"].count("<li>") == 50 and "other tenant" not in snapshot["html"]
            clients.append(response)
        assert host.opened == ["notes/a"]
        total = 0
        rows = stack.enter_context(patch.object(SharedRows, "_render_cell", autospec=True, side_effect=SharedRows._render_cell))
        full = stack.enter_context(patch.object(Page, "render_live", autospec=True, side_effect=Page.render_live))
        for i in range(5):
            value = f"changed-{i}"
            with db:
                db.execute("UPDATE notes SET body=? WHERE id=1", (value,))
            for client in clients:
                msg, size = read(client)
                assert value in str(msg) and "other tenant" not in str(msg)
                if version == "2":
                    assert msg["edits"] == [[49, f"<li><b>1</b> {value}</li>"]]
                else:
                    assert msg["html"].count("<li>") == 50
                total += size
        assert (full.call_count, rows.call_count) == ((viewers * 5, 0) if version == "1" else (0, 5))
        print(viewers, version, full.call_count, rows.call_count, total, flush=True)


if __name__ == "__main__":
    assert not sys._is_gil_enabled()
    print("viewers protocol full_renders row_renders sse_bytes")
    for viewers in (1, 4, 16, 64):
        for protocol in ("1", "2"):
            trial(viewers, protocol)
