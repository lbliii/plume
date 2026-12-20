"""Optional browser journey on the local demos only. Uses disposable SQLite databases."""

from contextlib import contextmanager
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


@contextmanager
def demo(name):
    with TemporaryDirectory() as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        flag = "--db" if name == "alder" else "--database"
        cmd = [
            sys.executable,
            "app.py",
            flag,
            str(Path(tmp) / "demo.db"),
            "--port",
            str(port),
        ]
        server = subprocess.Popen(cmd, cwd=Path(__file__).resolve().parent / name)
        try:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError("Demo exited early")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise TimeoutError(name)
            yield f"http://127.0.0.1:{port}"
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=10)


def exercise(browser, name, origin):
    page = browser.new_page(viewport={"width": 1280, "height": 960})
    page.route(
        "**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith(origin + "/")
            else route.abort()
        ),
    )
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def visit(path):
        response = page.goto(origin + path)
        assert response.ok and urlsplit(page.url).path == path, page.url

    def submit(action, **data):
        form = page.locator(f'form[action="/actions/{action}"]').first
        for field, value in data.items():
            form.locator(f'[name="{field}"]').fill(value)
        with page.expect_navigation():
            form.locator("button").last.click()
        assert page.locator("body").inner_text().strip()

    def capture(label):
        if len(sys.argv) > 1:
            page.screenshot(
                path=str(Path(sys.argv[1]) / f"{name}-{label}.png"), full_page=True
            )

    visit("/")
    capture("home")
    visit("/sign-up")
    submit("signUp", email="person@example.org", password="synthetic-old")
    assert urlsplit(page.url).path == "/dashboard", page.url
    visit("/dashboard/general")
    submit("updateAccount", name="Taylor", email="person@example.org")
    visit("/dashboard/general")
    assert page.locator('input[name="name"]').input_value() == "Taylor"
    visit("/dashboard/security")
    submit(
        "updatePassword",
        currentPassword="synthetic-old",
        newPassword="synthetic-new",
        confirmPassword="synthetic-new",
    )
    page.context.clear_cookies()
    visit("/sign-in")
    submit("signIn", email="person@example.org", password="synthetic-new")
    assert urlsplit(page.url).path == "/dashboard", page.url
    visit("/pricing")
    capture("pricing")
    submit("checkoutAction")
    assert urlsplit(page.url).path == "/dashboard", page.url
    assert "Base" in page.locator("body").inner_text()
    submit("inviteTeamMember", email="colleague@example.org")
    visit("/dashboard")
    assert "colleague@example.org" in page.locator("body").inner_text()
    capture("team")
    visit("/dashboard/activity")
    capture("activity")
    for path in [
        "/",
        "/pricing",
        "/sign-in",
        "/sign-up",
        "/dashboard",
        "/dashboard/activity",
        "/dashboard/general",
        "/dashboard/security",
    ]:
        page.set_viewport_size({"width": 390, "height": 844})
        visit(path)
        if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
            print(name, "horizontal overflow", path)
    assert not errors, errors
    page.close()
    print(name, "journey complete")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for name in ("cedar", "alder"):
                with demo(name) as origin:
                    exercise(browser, name, origin)
        finally:
            browser.close()
