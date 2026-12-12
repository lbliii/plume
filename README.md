# Bangle

One file for one page: its data, its layout and its interactions. An AI can write
the file; a checker tells it exactly what is wrong; Kida renders it; Chirp serves it.

Status: local draft, milestone one. Not published, no GitHub repo yet. Where it
should live is an open decision in SPEC.md.

    @bangle 1
    title = "Join the newsletter"
    route = "/signup"

    @data
    [message]
    type = "str?"
    input = true

    @layout
    <main>
      <form id="signup-form" method="post" action="/subscribe">
        <input name="email" type="email" required>
        <button type="submit">Subscribe</button>
      </form>
      {% block status %}<p id="status">{% if message %}{{ message }}{% end %}</p>{% end %}
    </main>

    @interactions
    [subscribe]
    on = "submit"
    element = "signup-form"
    do = "post"
    path = "/subscribe"
    replace = "status"

## What is here

* SPEC.md: the format, in plain language, with the open decisions.
* examples/: three samples. hello.bangle (static page), tasks.bangle (data-driven list), signup.bangle (form with one interaction).
* src/bangle/: the reader. Parses a file into typed objects, validates it, and hands the layout and data to Kida.
* src/bangle/chirp_plugin.py: hosts pages in a Chirp app as ordinary templates and plugs into chirp check.
* tests/: the rules and the samples.

## Try it

Needs Python 3.14 and kida-templates 0.14 (the package pulls it in).

    uv venv --python 3.14 && uv pip install -e ".[dev]"
    .venv/bin/bangle check examples/*.bangle
    .venv/bin/bangle render examples/tasks.bangle
    .venv/bin/bangle render examples/signup.bangle --block status --input message=Thanks
    .venv/bin/python -m pytest

From Python:

    from bangle import Page
    page = Page.load("examples/tasks.bangle")
    html = page.render()                  # the layout
    doc = page.render_document()          # inside a minimal HTML document
    part = page.render_block("task_list") # one block, for fragments

In Chirp:

    from bangle.chirp_plugin import BanglePlugin
    app.mount("/", BanglePlugin("pages"))   # routes, loader and chirp check rules

A broken file reports every problem at once, with the file line and a hint:

    page.bangle:9: error BNG-311: layout reads 'taks' but @data does not declare it
        hint: did you mean 'tasks'?

## What milestone one does not do

Interactions are read and checked but do not change the page yet; that is milestone
two. There is no data source other than values written in the file, JSON files and
values the host passes in.
