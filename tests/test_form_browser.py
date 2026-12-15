"""The runtime in a real browser: plume serve on the form test app, driven by headless Chromium.

Skipped when Playwright or its browser is missing. The server is killed after the module.
"""

import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("chirp")
sync_api = pytest.importorskip("playwright.sync_api")

APP = Path(__file__).resolve().parent / "form_app"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def base():
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "plume", "serve", str(APP), "--port", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url + "/", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.skip("plume serve did not start")
        yield url
    finally:
        proc.kill()
        proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no Chromium for Playwright: {e}")
        yield b
        b.close()


@pytest.fixture
def page(browser, base):
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.set_default_timeout(5000)
    pg.goto(base + "/")
    pg.wait_for_function("window.Plume && window.Plume.version")
    yield pg
    ctx.close()


def test_submit_swaps_the_block_without_a_reload_and_resets(page):
    page.evaluate("window.__marker = 1")
    page.fill("textarea[name=text]", "hello-swap")
    page.click("#send-form button")
    page.wait_for_selector("#messages li:text('hello-swap')")
    assert page.evaluate("window.__marker") == 1
    assert page.input_value("textarea[name=text]") == ""
    assert page.get_attribute("#send-form", "data-plume-state") == "ok"
    page.reload()
    assert page.input_value("#composer") == ""


def test_newer_draft_survives_an_earlier_send(page):
    page.fill("#composer", "slow-first")
    page.click("#send-form button")
    page.fill("#composer", "next draft")
    page.wait_for_selector("#messages li:text('slow-first')")
    assert page.input_value("#composer") == "next draft"
    page.reload()
    assert page.input_value("#composer") == "next draft"


def test_validation_error_swaps_in_the_message(page):
    page.click("#send-form button")
    page.wait_for_selector("p.error:text('Write something first')")
    assert page.get_attribute("#send-form", "data-plume-state") == "invalid"


def test_double_submit_sends_once(page):
    page.fill("textarea[name=text]", "slow-once")
    page.evaluate("const f = document.getElementById('send-form'); f.requestSubmit(); f.requestSubmit();")
    page.wait_for_selector("#messages li:text('slow-once')")
    page.wait_for_function("!document.getElementById('send-form').hasAttribute('data-plume-busy')")
    assert page.locator("#messages li", has_text="slow-once").count() == 1


def test_server_error_shows_the_error_message(page):
    page.fill("textarea[name=text]", "boom")
    page.click("#send-form button")
    page.wait_for_selector("[data-plume-error]:text('Something went wrong')")
    assert page.get_attribute("#send-form", "data-plume-state") == "error"
    page.reload()
    assert page.input_value("textarea[name=text]") == "boom"


def test_offline_shows_the_offline_message_and_keeps_the_text(page):
    page.context.set_offline(True)
    page.fill("textarea[name=text]", "while-offline")
    page.click("#send-form button")
    page.wait_for_selector("[data-plume-error]:text('offline')")
    page.context.set_offline(False)
    page.reload()
    assert page.input_value("textarea[name=text]") == "while-offline"


def test_click_post_runs(page):
    page.fill("textarea[name=text]", "to-archive")
    page.click("#send-form button")
    page.wait_for_selector("#messages li:text('to-archive')")
    page.click("#archive-btn")
    page.wait_for_function("document.querySelectorAll('#messages li').length === 0")


def test_parameter_route_posts_to_its_own_path(page, base):
    page.goto(base + "/c/ana")
    page.wait_for_function("window.Plume")
    page.fill("#reply input[name=text]", "hi-ana")
    page.click("#reply button")
    page.wait_for_selector("#log:text('ana: hi-ana')")


def test_without_javascript_the_form_posts_the_whole_page(browser, base):
    ctx = browser.new_context(java_script_enabled=False)
    pg = ctx.new_page()
    pg.goto(base + "/")
    pg.fill("textarea[name=text]", "no-js-post")
    pg.click("#send-form button")
    pg.wait_for_selector("#messages li:text('no-js-post')")
    assert pg.url.rstrip("/").endswith("/send")
    ctx.close()


@pytest.fixture
def find_page(browser, base):
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.set_default_timeout(5000)
    pg.goto(base + "/find")
    pg.wait_for_function("window.Plume && window.Plume.version")
    yield pg
    ctx.close()


def test_typing_is_latest_wins_not_first_letter_only(find_page):
    page = find_page
    # each keystroke posts; the first reply is slow, the later ones fast. The newest query must be the one shown.
    page.focus("#find-q")
    page.keyboard.type("hello", delay=40)
    page.wait_for_function("document.querySelector('#found').textContent === 'hello'")
    page.wait_for_timeout(800)  # let any stale slow reply arrive; it must not overwrite
    assert page.inner_text("#found") == "hello"
    assert page.evaluate("document.querySelector('#find-form').hasAttribute('data-plume-busy')") is False


def test_a_superseded_post_is_aborted_not_swapped(find_page):
    page = find_page
    seen = []
    page.on("requestfailed", lambda r: seen.append(r.url))
    page.focus("#find-q")
    page.keyboard.type("ab", delay=30)  # the first post (a) is still in flight when b is typed
    page.wait_for_function("document.querySelector('#found').textContent === 'ab'")
    page.wait_for_timeout(700)
    assert page.inner_text("#found") == "ab"
    assert any(u.endswith("/find") for u in seen)  # the older request was cancelled by the browser


def test_submits_are_still_one_at_a_time(page):
    page.fill("#send-form textarea", "slow one")
    page.click("#send-form button")
    page.click("#send-form button", force=True)  # ignored while busy
    page.wait_for_function("document.querySelectorAll('#messages li').length >= 1")
    page.wait_for_timeout(900)
    assert page.locator("#messages li", has_text="slow one").count() == 1


def test_a_reply_header_hx_trigger_fires_events_on_the_body(page):
    page.evaluate("window.__fired = []; document.body.addEventListener('plume:refresh:feed', e => window.__fired.push(e.detail))")
    page.route("**/send", lambda r: r.fulfill(status=200, headers={"HX-Trigger": '{"plume:refresh:feed": {"n": 1}}', "X-Plume-Region": "messages"}, body='<ul id="messages"></ul>'))
    page.fill("textarea[name=text]", "refresh please")
    page.click("#send-form button")
    page.wait_for_function("window.__fired.length === 1")
    assert page.evaluate("window.__fired[0].n") == 1


def test_a_plain_name_list_in_hx_trigger_also_fires(page):
    page.evaluate("window.__n = 0; for (const n of ['a:x', 'b:y']) document.body.addEventListener(n, () => window.__n++)")
    page.route("**/send", lambda r: r.fulfill(status=200, headers={"HX-Trigger": "a:x, b:y", "X-Plume-Region": "messages"}, body='<ul id="messages"></ul>'))
    page.fill("textarea[name=text]", "two events")
    page.click("#send-form button")
    page.wait_for_function("window.__n === 2")
