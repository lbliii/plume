"""Opt-in Chromium sampling of two in-memory static builds on a temporary loopback origin."""

import gzip
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from statistics import median

from plume.browser import BrowserCheckError, check_wide_layout
from plume.site import MIME


@contextmanager
def _serve(bodies, routes):
    responses = {}
    for path, body in bodies.items():
        if path in routes:
            mime = "text/html; charset=utf-8"
        else:
            mime = "font/woff2" if path.endswith(".woff2") else MIME[Path(path).suffix]
        compress = mime != "font/woff2"
        responses[path] = (mime, gzip.compress(body, 6, mtime=0) if compress else body, compress)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            if self.headers.get("Host") != host or self.path not in responses:
                self.send_error(404)
                return
            mime, raw, compress = responses[self.path]
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if compress:
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        request_queue_size = 64

    with Server(("127.0.0.1", 0), Handler) as server:
        host = "127.0.0.1:" + str(server.server_port)
        runner = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        runner.start()
        try:
            yield "http://" + host
        finally:
            server.shutdown()
            runner.join()


_OBSERVE = """()=>{
  window.__plumeSample = {lcp_ms:null,layout_shift:0};
  new PerformanceObserver(list=>{
    for(const e of list.getEntries())window.__plumeSample.lcp_ms=e.startTime;
  }).observe({type:"largest-contentful-paint",buffered:true});
  new PerformanceObserver(list=>{
    for(const e of list.getEntries())if(!e.hadRecentInput)window.__plumeSample.layout_shift+=e.value;
  }).observe({type:"layout-shift",buffered:true});
}"""
_READ = """async()=>{
  await document.fonts.ready;
  await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
  await new Promise(resolve=>setTimeout(resolve,150));
  const [nav]=performance.getEntriesByType("navigation");
  const entries=[nav,...performance.getEntriesByType("resource").filter(e=>e.name.startsWith(location.origin+"/"))];
  return {...window.__plumeSample,load_ms:nav.loadEventEnd,
    fcp_ms:performance.getEntriesByName("first-contentful-paint")[0]?.startTime??null,
    encoded_bytes:entries.reduce((n,e)=>n+e.encodedBodySize,0),
    requests:entries.length};
}"""


def _sample(browser, origin, path, width, height, *, check_layout):
    context = browser.new_context(
        viewport={"width": width, "height": height}, reduced_motion="reduce", service_workers="block"
    )
    try:
        errors = []

        def local(route):
            if route.request.url.startswith(origin + "/") and route.request.method == "GET":
                route.continue_()
            else:
                errors.append("external or non-GET request")
                route.abort()

        context.route("**/*", local)
        context.route_web_socket("**/*", lambda ws: ws.close())
        page = context.new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda _: errors.append("page script error"))
        page.on("response", lambda r: errors.append("resource error") if r.status >= 400 else None)
        page.on("requestfailed", lambda _: errors.append("request failed"))
        page.add_init_script("(" + _OBSERVE + ")()")
        page.goto(origin + path)
        values = page.evaluate(_READ)
        # Resizing can load more assets and change layout-shift scores. Only
        # exercise the last desktop sample, after the cold measurements.
        issue = None
        if check_layout and page.url == origin + path and not errors:
            try:
                check_wide_layout(page)
            except BrowserCheckError as exc:
                issue = str(exc).removeprefix(origin)
        if page.url != origin + path or errors:
            raise ValueError(
                "Browser run could not verify " + path + " (" + (errors[0] if errors else "navigation") + ")"
            )
        return values, issue
    finally:
        context.close()


def measure(original, candidate, paths, *, routes, mobile=False, samples=1):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise ValueError("Install Plume's browser extra and Playwright Chromium for --browser") from None
    if samples not in range(1, 10):
        raise ValueError("Use 1 to 9 samples")
    width, height = (390, 844) if mobile else (1440, 960)
    try:
        with _serve(original, routes) as base, _serve(candidate, routes) as opt, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                results = {}
                issues = []
                for path in paths:
                    runs = {"current": [], "optimized": []}
                    order = [("current", base), ("optimized", opt)]
                    for index in range(samples):
                        for key, origin in order:
                            values, issue = _sample(
                                browser, origin, path, width, height,
                                check_layout=not mobile and index == samples - 1,
                            )
                            runs[key].append(values)
                            if issue:
                                issues.append(f"{key} {issue}")
                        order.reverse()
                    results[path] = {}
                    for key, rows in runs.items():
                        values = {
                            k: round(median(r[k] for r in rows), 4)
                            if all(r[k] is not None for r in rows)
                            else None
                            for k in rows[0]
                        }
                        results[path][key] = {"median": values, "samples": rows}
                return {
                    "engine": "Chromium " + browser.version,
                    "viewport": [width, height],
                    "profile": "loopback-cold-gzip6-v1",
                    "routes": results,
                    "layout_issues": issues,
                }
            finally:
                browser.close()
    except Error:
        raise ValueError(
            "Chromium measurement failed. Check Playwright Chromium and the local app."
        ) from None
