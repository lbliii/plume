"""Cross-tenant leak harness for Plume route trees served by Chirp.

Run: python tests/leak_harness.py [--server]   (prints a JSON report; exit 1 if any leak is found)

Every check compares against isolated renders: a fresh RouteTree per URL, so nothing can be shared.
1. interleaved: one shared tree per app, every URL rendered in shuffled order, three passes
2. threaded: 32 threads over the shared trees, random URLs (true parallelism on free-threaded 3.14)
3. one Chirp app with three trees mounted (/ community, /alpha, /beta: identical file names,
   same-named defs, blocks and set variables), 600 concurrent in-process requests, full and partial
4. --server: the same app on a real socket, 32 client threads, plus cache headers
5. cross-tenant partial swaps: an htmx swap from one tenant to another under the same layout file
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"
# Prefer the installed wheel, including in the child process. A checkout
# without an installed copy can still run the harness directly.
if __name__ == "__main__":
    from importlib.util import find_spec

    if find_spec("plume") is None:
        sys.path.insert(0, str(ROOT / "src"))

from plume.routes import RouteTree  # noqa: E402

TREES = {"community": EX / "tenancy" / "community", "alpha": EX / "tenancy" / "alpha", "beta": EX / "tenancy" / "beta", "dynamic": EX / "dynamic"}
MOUNTS = {"community": "", "alpha": "/alpha", "beta": "/beta"}
MARK = re.compile(r"TENANT-[A-Z]+-SECRET|SECRET-[A-Z]+|data-badge>[^<]+|data-tenant-name>[^<]+|data-page-badge>[^<]+")


def jobs():
    out = []
    for name, d in TREES.items():
        tree = RouteTree.load(d)
        urls, _ = tree.urls()
        for u in urls:
            out.append((name, u, None))
            route, _ = tree.match(u)
            for depth in range(len(route.layouts)):
                out.append((name, u, depth))
    return out


def isolated(job):
    name, url, slot = job
    return RouteTree.load(TREES[name]).render(url, from_slot=slot)


def run_local():
    js = jobs()
    base = {j: isolated(j) for j in js}
    shared = {n: RouteTree.load(d) for n, d in TREES.items()}
    inter = []
    for _ in range(3):
        order = js[:]
        random.shuffle(order)
        for j in order:
            if shared[j[0]].render(j[1], from_slot=j[2]) != base[j]:
                inter.append(j)
    picks = [random.choice(js) for _ in range(4000)]

    def one(j):
        return j, shared[j[0]].render(j[1], from_slot=j[2])

    with ThreadPoolExecutor(32) as pool:
        threaded = [j for j, out in pool.map(one, picks) if out != base[j]]
    return js, base, {"jobs": len(js), "interleaved_mismatches": inter[:5], "threaded_renders": len(picks), "threaded_mismatches": threaded[:5], "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: True)()}


def build_app():
    from chirp import App, AppConfig

    from plume.chirp_plugin import PlumeRoutes

    app = App(config=AppConfig(htmx=True, view_transitions="full"))
    for name, prefix in MOUNTS.items():
        app.mount(prefix or "/", PlumeRoutes(TREES[name]))
    return app


def expected_marks(name, html):
    return sorted(set(MARK.findall(html)))


def run_chirp(base):
    from chirp.testing import TestClient

    try:
        app = build_app()
    except Exception as e:  # noqa: BLE001
        return {"mount_error": f"{type(e).__name__}: {e}"}
    reqs = []
    for (name, url, slot), html in base.items():
        if name not in MOUNTS:
            continue
        path = (MOUNTS[name] + url) if url != "/" else (MOUNTS[name] or "/")
        headers = {}
        if slot is not None:
            headers = {"HX-Request": "true", "HX-Boosted": "true", "HX-Target": f"plume-slot-{slot}", "HX-Current-URL": "http://t" + path}
        reqs.append((name, path, headers, expected_marks(name, html), slot))
    picks = [random.choice(reqs) for _ in range(600)]

    async def go():
        bad, status = [], {}
        async with TestClient(app) as client:
            async def one(r):
                name, path, headers, marks, slot = r
                resp = await client.get(path, headers=headers)
                status[resp.status] = status.get(resp.status, 0) + 1
                got = sorted(set(MARK.findall(resp.text)))
                if resp.status != 200 or got != marks:
                    bad.append({"tenant": name, "path": path, "slot": slot, "status": resp.status, "want": marks, "got": got})
            await asyncio.gather(*(one(r) for r in picks))
        return bad, status

    bad, status = asyncio.run(go())
    return {"requests": len(picks), "statuses": status, "mismatches": bad[:6], "mismatch_count": len(bad)}


def cross_swaps():
    """A boosted click from tenant A to tenant B under the same layout file."""
    from chirp.testing import TestClient

    from plume.chirp_plugin import route_app

    cases = [
        ("community", "/f/lampwork/t/welcome", "/f/synths/t/welcome", 1),
        ("community", "/f/lampwork", "/f/staff", 1),
        ("dynamic", "/as/admin", "/as/guest", 1),
    ]
    out = []
    for app_name, src, dst, slot in cases:
        app = route_app(TREES[app_name])

        async def go():
            async with TestClient(app) as client:
                full = await client.get(dst)
                swap = await client.get(dst, headers={"HX-Request": "true", "HX-Boosted": "true", "HX-Target": f"plume-slot-{slot}", "HX-Current-URL": "http://t" + src})
                return full, swap

        full, swap = asyncio.run(go())
        assert full.status == swap.status == 200
        if app_name == "dynamic":
            roles = r'data-role="([^"]+)"'
            expected_roles = re.findall(roles, full.text)
            assert expected_roles and set(expected_roles) == {"guest"}
            assert re.findall(roles, swap.text) == expected_roles
        if app_name == "community":
            heading = r"<h2 data-tenant-name>([^<]+)</h2>"
            expected = re.findall(heading, full.text)
            assert len(expected) == 1
            assert re.findall(heading, swap.text) == expected, (src, dst)
        chrome_markers = ["data-tenant-name", "data-unread", "data-sister", "data-role="]
        resent = [m for m in chrome_markers if m in full.text and m in swap.text]
        missing = [m for m in chrome_markers if m in full.text and m not in swap.text]
        out.append({"app": app_name, "from": src, "to": dst, "status": swap.status, "redirect": dict((k.lower(), v) for k, v in (swap.headers.items() if hasattr(swap.headers, "items") else swap.headers)).get("hx-redirect"), "chrome_resent": resent, "chrome_left_from_previous_tenant": missing})
    return out


def run_server(base):
    import socket
    import subprocess
    import time
    import urllib.request

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--serve", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            try:
                if proc.poll() is not None:
                    raise RuntimeError("Plume test server exited before accepting traffic")
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1):
                    break
            except OSError:
                time.sleep(0.25)
        else:
            raise TimeoutError("Plume test server never became ready")
        reqs = []
        for (name, url, slot), html in base.items():
            if name in MOUNTS and slot is None:
                path = (MOUNTS[name] + url) if url != "/" else (MOUNTS[name] or "/")
                reqs.append((name, path, expected_marks(name, html)))
        picks = [random.choice(reqs) for _ in range(2000)]

        def one(r):
            name, path, marks = r
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=20) as resp:
                    text = resp.read().decode()
            except Exception as e:  # noqa: BLE001
                return {"tenant": name, "path": path, "error": type(e).__name__}
            got = sorted(set(MARK.findall(text)))
            return None if got == marks else {"tenant": name, "path": path, "want": marks, "got": got}

        with ThreadPoolExecutor(int(__import__("os").environ.get("LEAK_THREADS", "32"))) as pool:
            t0 = time.time()
            results = list(pool.map(one, picks))
            elapsed = round(time.time() - t0, 1)
        errors = [b for b in results if b and "error" in b]
        bad = [b for b in results if b and "error" not in b]
        hdrs = {}
        for label, extra in (("full", {}), ("htmx", {"HX-Request": "true", "HX-Boosted": "true", "HX-Target": "plume-slot-1", "HX-Current-URL": f"http://127.0.0.1:{port}/f/lampwork"})):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/f/synths", headers=extra)
            with urllib.request.urlopen(req, timeout=10) as resp:
                hdrs[label] = {k: v for k, v in resp.headers.items() if k.lower() in ("etag", "cache-control", "vary", "last-modified", "hx-redirect", "content-length")}
        return {"requests": len(picks), "seconds": elapsed, "errors": len(errors), "error_kinds": sorted({e["error"] for e in errors}), "mismatches": bad[:5], "mismatch_count": len(bad), "headers_same_url": hdrs}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def failed(report):
    local = report["local"]
    server = report.get("server")
    return bool(
        local["interleaved_mismatches"]
        or local["threaded_mismatches"]
        or report["chirp_in_process"].get("mismatch_count") != 0
        or not report["cross_tenant_swaps"]
        or any(c["status"] != 200 or c["chrome_left_from_previous_tenant"]
               for c in report["cross_tenant_swaps"])
        or (server is not None and (server["errors"] or server["mismatch_count"]))
    )


def main():
    random.seed(7)
    js, base, local = run_local()
    report = {"local": local, "chirp_in_process": run_chirp(base), "cross_tenant_swaps": cross_swaps()}
    if "--server" in sys.argv:
        report["server"] = run_server(base)
    print(json.dumps(report, indent=1, default=str))
    return int(failed(report))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        build_app().run(host="127.0.0.1", port=int(sys.argv[2]))
    else:
        sys.exit(main())
