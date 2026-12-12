# Plume

Plume is the declarative single-file page format in Lawrence's stack. One
`.plume` file holds a page's typed data, a sandboxed Kida layout, and its
declared interactions. Kida renders the page, and Chirp serves it.

Status: early and unreleased. This is milestone one. Interactions are read and
checked but do not change the page yet.

## File shape

A Plume file has up to four sections, always in this order:

```
@plume 1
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
```

* `@plume 1`: the header, with the title and optional route.
* `@data`: typed data, from a value, a JSON file, or the host.
* `@layout`: plain Kida, compiled in a sandboxed environment.
* `@interactions`: what a click or submit should do.

SPEC.md describes the format in full.

## Install

Needs Python 3.14. The package is not on PyPI yet, so install from this repository:

```
git clone https://github.com/lbliii/plume
cd plume
uv venv --python 3.14 && uv pip install -e ".[dev]"
```

## Command line

```
plume check examples/*.plume                 # validate, with the file line and a hint for each problem
plume render examples/tasks.plume            # render the layout
plume render examples/signup.plume --block status --input message=Thanks
```

From Python:

```python
from plume import Page
page = Page.load("examples/tasks.plume")
html = page.render()
```

In Chirp:

```python
from plume.chirp_plugin import PlumePlugin
app.mount("/", PlumePlugin("pages"))
```

## Samples

`examples/` holds the sample pages:

* `hello.plume`, `tasks.plume`, `signup.plume`: a static page, a data-driven list, and a form.
* `stress/`: five web pages that push styling and layout (store, feed, blog, news, dashboard).
* `desktop/`: five desktop-style apps (file manager, code editor, chat, settings, media player).
* `routes/`: five multi-route apps on the draft route tree (store, blog, dashboard, chat, docs). Try `plume routes examples/routes/docs`, `plume check examples/routes/docs` and `plume build examples/routes/docs out/`. See SPEC section 16.

## Tests

```
.venv/bin/python -m pytest
```

## License

MIT. See LICENSE.
