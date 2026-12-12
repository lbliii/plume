# Form submissions (Plume gap 5)

Status: draft for Lawrence's review. Branch `plume/form-submissions`.
Owner of the shared client runtime base that live data (gap 6), state across
navigation (gap 7) and Alpine islands (gap 8) build on.

## 1. Goal

A `do = "post"` interaction (send, approve, archive) really posts. With JavaScript the
form or button posts in the background and one named block is swapped with the
server's reply, no full reload. Without JavaScript the same form posts normally
and the server answers with the whole page. Before this, post interactions were
checked and did nothing.

## 2. Interface

### 2.1 In the .plume file

Nothing new is required. The milestone-one declaration now runs:

```
@layout
<form id="send-form" method="post" action="/chat/c/{{ thread }}/send">
  <textarea name="text"></textarea>
  <button>Send</button>
  <p data-plume-error></p>
</form>
{% block messages %}...{% end %}

@interactions
[send]
on      = "submit"                    # submit | click
element = "send-form"
do      = "post"
path    = "/chat/c/{thread}/send"     # may name route parameters of this file
replace = "messages"                  # the block the reply replaces
swap    = "beforeend"                 # optional, default outerHTML
reset   = true                        # optional, new: clear the form after a 2xx
```

Rules added by this gap:

* `path` may contain `{name}` placeholders. In a route tree each must be a route
  parameter of the declaring file's folder (BNG-524). The no-JavaScript check
  (BNG-421) reads `action="/chat/c/{{ thread }}/send"` as the same path.
* `reset` is a bool and only goes with `on = "submit"` (BNG-423).
* A click post should sit on a `<button>` (BNG-424, warning), so that with no
  JavaScript it can live in a plain form, or carry `formaction`.
* `change`/`input` posts are accepted and compiled the same way as submit.
* `set`/`toggle` are unchanged here (gaps 7 and 8).

### 2.2 Where the handler lives

Handlers are ordinary Python, registered by path in an `Actions` registry and
passed to the host:

```python
from plume.actions import Actions, Render, Redirect, Invalid

actions = Actions()

@actions.post("/chat/c/{thread}/send")
def send(form, ctx):              # sync or async
    text = form.get("text", "").strip()
    if not text:
        return Invalid(error="Write something first")   # 422, block re-rendered
    save(ctx.params["thread"], text)
    return Render(sent=text)      # inputs for the declaring file, block re-rendered

app = route_app("my-app", actions=actions)
```

* `form` is a plain `dict[str, str]` (last value wins); `ctx.form_all` has every value.
  Plume's own fields (`_plume_page`, the CSRF field) are removed.
* `ctx` carries `path`, `params` (from the post path), `page` (the URL the form was on), `interaction`, `js` (bool) and `request` (the raw Chirp request).
* Results: `Render(**inputs)` (default when the handler returns None), `Invalid(**inputs)` (the
  same with status 422), `Redirect(url)` (same-site paths only). Render inputs must be
  declared inputs of the file that declares the interaction.
* `plume serve DIR` loads `DIR/actions.py` if it exists and uses its `actions` object.
* A path with no registered handler is left alone: Plume registers no route for it,
  and you can keep writing your own Chirp POST route (the milestone-one way). The
  runtime works with any route that answers with an HTML fragment. `chirp check` still
  warns when neither exists.

### 2.3 The stable handler contract, and what this gap does not own

Other gaps build on this interface (desktop interactive wiring uses it for the
Sunwell composer), so these names and meanings are the contract and only grow:

* `Actions().post(path)` decorator; `Actions.get(path)`, `in`, `paths()`.
* Handler signature `handler(form: Mapping[str, str], ctx: ActionContext)`, sync or async.
* `ActionContext` fields: `path, params, page, interaction, js, form_all, request`. New fields may be added with defaults; none are removed or renamed.
* Results: `Render(**inputs)`, `Invalid(**inputs)` (422), `Redirect(path)`, or `None` (same as `Render()`). Anything else is a TypeError.
* Hosts take `actions=` (`route_app`, `PlumeRoutes`); `plume serve` reads `DIR/actions.py`.
* The wire protocol in 3.3 (headers `X-Plume`, `X-Plume-Page`, `X-Plume-Target`, `X-Plume-Region`, `X-Plume-Redirect`) is part of the contract.

Boundary: this gap owns writes (POST handlers) and the reply they render. It adds
no read-side data API. Data for GET renders, including Python data loaders, is
the `plume/python-data-loaders` gap. `Render(**inputs)` only passes inputs the
page already declares; when loaders land, a handler can return `Render()` and let
the page's loaders read fresh data.

No Chirp change is needed: Plume registers ordinary POST routes, and CSRF uses
Chirp's existing `CSRFMiddleware`. So there is no Chirp branch for this gap.

## 3. Compile behavior

### 3.1 HTML output

Done as a source rewrite of the layout before Kida compiles the render template
(the checked template is untouched, so line numbers in diagnostics do not move):

* The element named by each post interaction gets
  `data-plume-on`, `data-plume-path`, `data-plume-target`, `data-plume-swap`, optional
  `data-plume-reset`, and `hx-boost="false"` (so a route tree's boosted layout never
  hijacks the post). Path placeholders become Kida expressions, so
  `/chat/c/{thread}/send` renders with the real thread.
* A posting `<form>` gets two hidden things right after its start tag:
  `<input type="hidden" name="_plume_page" value="<current url>">` and the CSRF
  field when CSRF is on. Both work with no JavaScript.
* Every block that a post replaces is rendered between comment markers:
  `<!--plume:messages-->...<!--/plume:messages-->`. Comments are valid in any
  context (inside `<ul>`, `<table>`, `<p>`), add no box, and do not change styling.
  This is the region protocol the runtime base uses (section 7).

### 3.2 The runtime script and how it is served

* One file, `plume/runtime/plume.js`, shipped as package data, no dependencies, no
  build step. Base about 120 lines, post module about 100.
* Route trees serve it at `<prefix>/_plume/plume.js` with a content
  hash in the query (`?v=...`) and a one-year immutable cache header.
* The document head gets `<script src="/_plume/plume.js?v=..." defer>` (with the CSP
  nonce when Chirp's CSP middleware is on) and `<meta name="csrf-token">` when CSRF is on.
* In a route tree the script is added to every page when any file in the tree has
  a post interaction, because boosted navigation does not re-run the head.
* `plume build` writes `OUT/_plume/plume.js` next to the pages.

### 3.3 The request and the response shape

Runtime request: `POST <path>`, body urlencoded (multipart when the form says so),
headers `X-Plume: 1`, `X-Plume-Page: <location.pathname>`, `X-Plume-Target: <block>`, `X-CSRF-Token` (from the meta tag, when present), same-origin credentials.

Response to the runtime:

| Result | Status | Body | Headers |
|---|---|---|---|
| Render | 200 | the `replace` block, rendered with the inputs | `X-Plume-Region: <block>`, `Cache-Control: no-store`, `Vary: X-Plume` |
| Invalid | 422 | the same block (shows the errors) | same |
| Redirect | 200 | empty | `X-Plume-Redirect: <path>` |
| unknown route or picked data | 404 | short message | |
| handler raised | 500 | short message, no traceback | |

`X-Plume-Region` lets a handler retarget in future; today it equals `replace`.

Response with no JavaScript: Render and Invalid answer with the whole page the form
was on, re-rendered with the inputs (status 200 or 422). Redirect answers 303.

The page the form was on is found from `X-Plume-Page`, then the hidden `_plume_page`
field, then the Referer path. It must match a route whose chain contains the file
that declares the interaction; otherwise the response falls back to that file's
block rendered with the post path's parameters (JS) or a 303 to the page (no JS).

## 4. CSRF and safety

* **Same-origin gate, always on.** Plume's POST routes reject with 403 a request whose
  `Sec-Fetch-Site` is `cross-site` or `same-site`, or whose `Origin` host differs from `Host`.
  Browsers without those headers fall through to the token check.
* **Token, when the app has sessions.** With Chirp's `SessionMiddleware` and
  `CSRFMiddleware`, forms carry the hidden field and the runtime sends the header from the
  meta tag. Chirp rejects bad tokens before Plume runs. `route_app(..., csrf=True, secret_key=...)` turns both middlewares on.
* **Escaping.** Fragments are rendered by the same autoescaping Kida template as the
  page. The runtime inserts them through a `<template>` element, so scripts inside a
  fragment never run.
* **Redirects** must be same-site paths (start with one `/`); anything else is a 500 on
  the server, and the runtime ignores cross-origin redirect headers.
* **Errors** never echo a traceback to the browser.

## 5. Progressive enhancement

* The form keeps `method="post" action="..."` (BNG-421 warns when missing) and works with
  no JavaScript: the same handler runs and the whole page comes back.
* The runtime only adds behavior to elements that carry `data-plume-on`; if the script
  fails to load, nothing breaks.
* A compile bug degrades to a normal form post.

## 6. Failure modes

| Case | Server | Runtime |
|---|---|---|
| Validation error | handler returns `Invalid(...)` → 422 with the block | swaps the block, sets `data-plume-state="invalid"` on the element |
| Server error | 500, short text | no swap; `data-plume-state="error"`; fills `[data-plume-error]` inside the element with "Something went wrong. Try again."; fires `plume:error` |
| CSRF or origin rejected | 403 | same as server error |
| Double submit | n/a | while a post is in flight the element has `data-plume-busy`, `aria-busy` and its submit buttons are disabled; further submits are ignored |
| Offline / network error | n/a | nothing is retried (posts are not safe to repeat); `data-plume-state="offline"`; message "You're offline. Nothing was sent."; the form keeps what was typed |
| Server redirected the fetch (your own route answered 303) | n/a | the browser goes to the final URL |
| Target block missing on the page | n/a | no swap, `plume:error` with kind `missing-region` |

## 7. The client runtime base and its extension points

The base is the part every client-side gap shares. It is deliberately small:
regions, swap, request, events, init hooks, plugins, navigate. Everything else is
a module that uses only this surface. The post module in the same file is the
first such module.

```js
window.Plume = {
  version,                         // runtime version string
  region(name),                    // {start, end} comment markers of <!--plume:name-->, or null
  swap(name, html, mode),          // insert html into a region; mode is an htmx swap name
  request(url, init),              // fetch with X-Plume, X-Plume-Page, CSRF header, same-origin
  on(type, selector, handler),     // delegated, capture-phase document listener; survives swaps
  init(fn),                        // fn(root) on load, after every swap, after every boosted navigation
  use(name, plugin),               // plugin(Plume) once per name; returns its value
  navigate(url),                   // same-origin only; default location.assign; replaceable
  emit(el, type, detail, cancelable)
}
```

DOM events (bubbling `CustomEvent`s, names prefixed `plume:`):
`init`, `before-request` (cancelable), `after-request`, `before-swap` (cancelable, detail `{region, html, mode}`), `after-swap` (detail `{region, nodes}`), `navigated` (after a boosted htmx navigation settles), `error` (detail `{kind, status}`).

How the other gaps target it:

* **Live data (gap 6):** mark more blocks as regions (same comment protocol), open a
  stream with `EventSource`, and call `Plume.swap(region, html, mode)` per message. Server
  events should carry the region name, matching `X-Plume-Region`.
* **State across navigation (gap 7):** listen for `plume:before-swap` and `plume:navigated` to
  save and restore field values; replace `Plume.navigate` if a redirect should be a boosted
  swap instead of a full load.
* **Alpine islands (gap 8):** register with `Plume.use("islands", ...)` and start islands in
  `Plume.init(root => ...)`, so islands inside swapped fragments start too.
* Modules never patch the base; they only call it. A second `<script>` loading the
  runtime is a no-op (the base guards `window.Plume`).

## 8. Test plan

Python (pytest, every run under a timeout):

* Compile: attributes on the element, hidden fields only on forms, placeholders
  become the real parameter, region markers around replaced blocks only, the
  script tag and the CSRF meta, `plume build` writes the runtime.
* Validation: BNG-421 accepts `{{ param }}` actions, BNG-423 `reset` rules, BNG-424 click
  on a non-button, BNG-524 placeholder that is not a route parameter.
* Server, through Chirp's test client: runtime request gets the fragment and
  headers; no-JS gets the whole page; `Invalid` gives 422 both ways; `Redirect` gives the
  header or 303; parameters reach the handler; handler error is a 500 with no
  traceback; cross-site `Sec-Fetch-Site` and foreign `Origin` are 403; with CSRF on, no
  token is 403 and the page's own token passes; a path with no handler gets no route;
  the runtime is served with the immutable cache header.
* Browser (Playwright, headless Chromium, skipped when not installed): submit swaps
  the block with no navigation; the posted value round-trips; double click sends
  once; a 500 shows the error message; offline shows the offline message; with
  JavaScript disabled the same form posts and the whole page comes back.

## 9. Status on this branch

Implemented and tested: everything above for route trees (`PlumeRoutes`, `route_app`, `plume serve`, `plume build`).
Not yet: the single-page `PlumePlugin` host (pages served through Chirp's own Kida
environment) does not register action routes or add the script, and its pages
are served without the compiled attributes. Its forms still post the plain
no-JavaScript way to a hand-written route. A Chirp follow-up that would help: a
public way to read the CSRF field name (Plume reads a private variable today).

## 10. Decisions for Lawrence

1. Handlers are Python functions registered by path, not anything written in the .plume file.
2. `plume serve` auto-loads `actions.py` from the app folder, which means that folder holds trusted code.
3. Plume ships its own small runtime instead of compiling posts to htmx attributes, so the same output works without htmx and in the later no-runtime build.
4. Swap targets are marked with HTML comments instead of wrapper elements, so they work inside lists and tables.
5. CSRF reuses Chirp's session-based middleware, and Plume adds an always-on same-origin check.
6. Without JavaScript the server answers with the whole page re-rendered, not a redirect, so validation messages survive.
7. Failed posts are never retried automatically.
8. The new optional `reset` key clears a form after it sends.

