"""Exercise the real Pounce supervisor in both Python build lanes."""

import json
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request, urlopen

import pytest

pytest.importorskip("chirp")
pytest.importorskip("itsdangerous")


@contextmanager
def workers(folder):
    ports = folder / "ports.json"
    if ports.exists():
        ports.unlink()
    log = folder / "workers.log"
    with log.open("wb") as output:
        process = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("live_worker_app.py")), str(folder)],
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 12
            while not ports.exists():
                if process.poll() is not None or time.monotonic() > deadline:
                    pytest.fail(log.read_text()[-2000:])
                time.sleep(0.05)
            urls = [f"http://127.0.0.1:{port}" for port in json.loads(ports.read_text())]
            identities = []
            for url in urls:
                with urlopen(url + "/identity", timeout=5) as response:
                    identities.append(response.read().decode().split("-"))
            assert all(len(identity) == 2 for identity in identities)
            assert identities[0] != identities[1]
            assert (identities[0][0] != identities[1][0]) == sys._is_gil_enabled()
            yield urls
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
                    pytest.fail("Pounce did not drain and stop")
            assert process.returncode == 0, log.read_text()[-2000:]


def frame(stream):
    cursor = None
    for line in stream:
        if line.startswith(b"id: "):
            cursor = line[4:].strip().decode()
        if line.startswith(b"data: "):
            return cursor, json.loads(line[6:])
    pytest.fail("stream ended before the next frame")


def test_delivery_replay_and_restart_across_workers(tmp_path):
    path = "/t/acme"
    with workers(tmp_path) as (url, peer):
        with urlopen(url + path, timeout=4) as page:
            manifest = json.loads(page.read().decode().split("data-plume-live>")[1].split("</script>")[0])
        stream = path + "?plume-live=1&since=0&generation=" + manifest["generation"]
        with urlopen(url + stream, timeout=4) as first, urlopen(peer + stream, timeout=4) as local:
            assert frame(first)[1] == frame(local)[1] == {"m": "hello"}
            with urlopen(Request(peer + "/publish", method="POST"), timeout=4) as response:
                cursor = response.read().decode()
            event = {"m": "append", "s": "tenant_feed", "html": "<li>public update</li>"}
            assert frame(first) == frame(local) == (cursor, event)
        with urlopen(Request(url + "/publish", method="POST"), timeout=4) as response:
            next_id = response.read().decode()
        with urlopen(Request(peer + stream, headers={"Last-Event-ID": cursor}), timeout=4) as second:
            assert frame(second)[1] == {"m": "hello"}
            assert frame(second) == (next_id, event)
    with workers(tmp_path) as (url, peer):
        request = Request(url + stream, headers={"Last-Event-ID": cursor})
        with urlopen(request, timeout=4) as restored:
            assert frame(restored)[1] == {"m": "hello"}
            assert frame(restored) == (next_id, event)


def test_browser_receives_another_workers_update(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workers(tmp_path) as (reader, writer), playwright.sync_playwright() as runtime:
        with runtime.chromium.launch() as browser:
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(reader + "/t/acme")
            page.wait_for_function("window.PlumeLive?.connected")
            with urlopen(Request(writer + "/publish", method="POST"), timeout=4) as response:
                assert response.status == 200
            page.wait_for_selector("#feed li")
            assert page.locator("#feed li").all_text_contents() == ["public update"]
