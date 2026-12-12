# Desktop interactive wiring (desktop blocker 5 of 7)

Status: the eight decisions in section 9 were approved by Lawrence on 2026-12-12 and are implemented here. Branch `plume/desktop-interactive-wiring` in lbliii/plume.

## 1. Goal

Make the Sunwell V2 Plume prototype behave like a working desktop app, not a set of screens:

* **Composer**: posts a message, shows live run status and a streamed transcript, keeps a
  draft per chat across navigation, and hands the draft to Python when the window closes.
* **Tabs**: an open-tab list and per-tab status dots that survive navigation and reloads.
* **Command palette**: a real command list, filtered by Python, with keyboard handling.
* **Panes**: resizable pane widths that survive navigation and reloads.

This gap is composition. Almost everything comes from the sibling gaps. This branch adds only
the two small pieces none of them cover (section 4).

## 2. What each surface is built from

| Surface | Piece | Owner gap |
|---|---|---|
| Composer send | `@interactions` post, `Actions` handler, `Render`/`Invalid`, `plume.js` runtime | form-submissions |
| Composer run status | `@live` replace entry on `chats/{chat}/status` | live-data-subscriptions |
| Transcript streaming | `@live` append entry on `chats/{chat}/stream`, `keep = 200` | live-data-subscriptions |
| Composer draft | `@keep [draft] field = "composer"`, split by chat, cleared on submit | state-across-navigation |
| Draft flush on close | `data-plume-flush` + `wiring.flush_route` | **this gap** |
| Open-tab list | `@keep [open_tabs] field = "open-tabs"`, `by = []`, `clear = "never"` (a form of checkboxes) | state-across-navigation |
| Tab status dots | `@live [tabs]` replace entry on `tabs/status` | live-data-subscriptions |
| Palette results | `@interactions` input post to `/palette`, replacing `palette_results` | form-submissions |
| Palette data | commands, chats and projects as page data | shared-data-folder now, python-data-loaders later |
| Palette open and keys | `data-plume-shortcut`, `data-plume-listbox` | **this gap** |
| Pane widths | `@keep` on a range input per gutter (`insp-w`, `tree-w`) | state-across-navigation |
| Header status refresh after a post | `regions` / `render_regions` | partial-refresh-regions |
| Nested sections, shared components | used as-is when they land; nothing here depends on them | nested-layouts, shared-components |

**Islands.** The palette and the panes were meant to sit on `@islands`. They can't today. Islands
ban loops (so a filtered list of commands can't be an island) and have no drag action (pointer
capture and clamped width). Islands also reject raw Alpine (BNG-731), so the prototype's old
Alpine palette and gutters had to go. The palette is therefore a form post plus the keys module,
and the panes are a kept range input driven by a tiny drag helper in the app. If islands later gain a
`drag` action and a `list` binding, both can move onto islands without changing the page data.

## 3. Interfaces in the prototype

### 3.1 Composer (chats/{chat}/page.plume)

```
<form class="dock" id="composer-form" method="post" action="/chats/{{ chat }}/send"
      data-plume-flush="/_flush/draft">
  <textarea id="composer" name="text"></textarea>   <!-- Enter sends, Shift+Enter is a new line -->
  <button type="submit" class="send" aria-label="Send">…icon…</button>
  <p class="err" data-plume-error role="status"></p>
</form>

@interactions
[send]
on = "submit"
element = "composer-form"
do = "post"
path = "/chats/{chat}/send"
replace = "thread_tail"
swap = "beforeend"
reset = true

@live
[status]      topic = "chats/{chat}/status"  block = "run_status"  element = "run-status"  data = "run_status"
[transcript]  topic = "chats/{chat}/stream"  block = "stream_rows" element = "stream" data = "stream" mode = "append" keep = 200

@keep
[draft]
field = "composer"
```

Python (`actions.py` or the host script):

```python
@actions.post("/chats/{chat}/send")
async def send(form, ctx):
    text = form.get("text", "").strip()
    if not text:
        return Invalid()
    start_run(ctx.params["chat"], text)        # the run publishes status and stream rows to the hub
    return Render(sent=text)                   # the sent bubble is appended to thread_tail

hub.publish(f"chats/{chat}/status", "running")
hub.publish(f"chats/{chat}/stream", ["step 1 · reading the workspace"])
```

### 3.2 Tabs (_layout.plume)

* `<form id="open-tabs">` holds one hidden-from-view checkbox per chat. That form is the kept field, so the open set
  survives swaps, Back and reloads in the tab.
* The strip renders every chat. CSS hides a tab unless its checkbox is checked or it is the current chat.
  A small app script checks the current chat's box on every load and navigation.
* Each tab has an icon-only close control, a `<label for="ot-<slug>">`, so closing works with no script.
* The strip is a live block (`tabs/status`). Python publishes the whole chat list with fresh statuses, so
  every dot updates at once.

### 3.3 Palette (_layout.plume)

* The rail button carries `data-plume-shortcut="mod+k mod+p"`. `mod` is Cmd on macOS and Ctrl elsewhere.
* The palette form is `data-plume-listbox`. Its rows are `data-plume-option`. ArrowUp and ArrowDown move focus with
  wraparound and skip hidden rows. Home and End jump to the ends. Enter opens the focused row, or the
  first row when the search box has focus. Escape closes it (the native popover).
* Typing posts `q` to `/palette`. The Python handler returns `Render(q=...)` and the block filters commands, chats
  and projects. Once python-data-loaders lands, the handler returns ranked hits instead.

### 3.4 Panes

`<input type="range" id="insp-w" min="220" max="520" data-var="--insp-w">` sits next to the gutter and is kept with
`by = []`, `clear = "never"`. Dragging sets the range value and fires `input`. The keep runtime saves it. On restore, keep
fires `input` again and the app sets the CSS variable. A value of 0 means "never resized" and uses the theme
default.

## 4. Library additions on this branch

### 4.1 `plume/runtime/wiring.js` (served at `/_plume/wiring.js`)

Registers as `Plume.use("wiring", …)` when the forms runtime is present, otherwise installs itself. A second load is a no-op.

* **keys**: `data-plume-shortcut` (space-separated chords, `mod`/`alt`/`shift`). It clicks the element, toggles its popover or its
  `popovertarget`, or focuses a field. `data-plume-listbox` gives roving focus over `[data-plume-option]`.
* **flush**: on `pagehide` and on `visibilitychange` to hidden, every `form[data-plume-flush="/path"]` is sent with
  `navigator.sendBeacon`. It sends the form's fields plus `_plume_page` and `_plume_flush` (close, hidden or manual). It sends
  only when something changed since the last flush. Password and file inputs and secret autocomplete fields are never
  sent. Only same-site paths are allowed.

### 4.2 `plume/wiring.py`

* `register(app, prefix)` serves the runtime with an immutable cache header. `script_tag(prefix, nonce)` adds a content hash.
* `flush_route(app, path, save)` is a POST route for beacons. It uses the same same-origin gate as the forms
  posts, a 64 KB body cap (the @keep entry bound) and rejects malformed bodies. Answers: 204 ok, 403 cross-site, 400 bad,
  500 when `save` raises, with no traceback. `save(form, page)` may be sync or async.

Why the flush is separate from `@keep`: keep stores drafts in sessionStorage, which a desktop webview drops when
the window closes. The flush hands the last draft to Python, which owns durable storage. There is no new browser
storage here.

## 5. Failure modes

| Case | Behavior |
|---|---|
| **Post fails** (500, CSRF, origin) | Forms runtime: no swap, `[data-plume-error]` shows "Something went wrong. Try again.", text stays in the composer. For intercepted submits, the draft stays in storage until a successful response. New edits survive an earlier send. |
| **Offline** | Forms runtime: nothing sent, "You're offline. Nothing was sent.", text kept. Never retried. |
| **Empty message** | `Invalid()` with 422, the block re-renders, nothing is posted to the run. |
| **Stream drops** | The live runtime reconnects with `Last-Event-ID` and replays from the ring. A ring overflow sends a resync that re-renders the block from the latest payload. Status falls back to the server value on the next navigation. |
| **Stale draft** | Keep drops a saved draft when the server's starting value changed, when `version` is bumped, or when `max_age` is past. The Python copy from the flush is one per page. A loader should offer it only when the session copy is empty. |
| **Flush on close lost** | Beacons are best effort. If the window is killed without `pagehide`, the last `visibilitychange` flush (when you switch away) is the fallback. The host can also call `Plume.flush.now()` from a native close hook. |
| **Open-tab set changes shape** (a chat is added or removed) | Keep drops the saved form value (different control set) and only the current chat is open. Reported as a decision below. |
| **Shortcut collides with a field** | Only `mod+`/`alt+` chords are global. Plain keys never fire shortcuts, so typing is safe. |
| **Palette types faster than the server** | **Fixed on this branch.** Input and change posts are latest-wins in the forms runtime: a new keystroke aborts the post in flight and only the newest reply is swapped, so the palette filters on the whole query. Submits and clicks stay one at a time. Belongs on the forms runtime (`plume/form-submissions`, now merged), so this is a follow-up there. |
| **Back or a restore after the page was hidden** | **Fixed on this branch.** The live runtime remembers each stopped stream and the last event it applied. A bfcache restore (`pageshow` with `persisted`) or an htmx history restore re-subscribes from that event, so append feeds neither repeat nor skip rows. A refetched page that brings its own manifest is not subscribed twice. Belongs on the live runtime (`plume/live-data-subscriptions`, now merged). |

## 6. Cross-branch friction found while composing

Each item was found by merging the in-flight branches into a local-only integration branch and running the wired prototype.

1. **window.Plume ownership.** keep.js creates `window.Plume` inline in the head before `plume.js` loads. The forms runtime
   then sees `window.Plume` and skips installing, so every post silently fell back to a full-page post. Local fix: the forms
   base checks for `window.Plume.version` and merges into the existing object. The forms branch should take this.
2. **Plugin API name.** live.js looks for `Plume.extend(name, api)`, but the forms base exposes `Plume.use(name, plugin)`.
3. **Two region protocols.** Forms marks swap targets with `<!--plume:name-->` comments. Partial refresh wraps regions in
   `<div id="plume-region-name">`. A block that is both needs both markers (done locally). The two should converge.
4. **`RouteTree.render_region` name clash.** Forms and partial refresh both define it with different signatures. Locally
   the partial-refresh one is `render_region_at(path, name)`.
5. **Error codes collide.** @keep and @live both use BNG-601 to BNG-614 for different rules.
6. **Section order.** Keep, live and islands each claim the last spot. Locally the order is
   `@interactions, @islands, @live, @keep`. The islands spec says `@keep, @islands`.
7. **Vary on streams.** Partial refresh adds `Vary` to every route-tree answer, and the live `EventStream` has no headers API, so
   streams returned 500. Locally, streams skip Vary.
8. **htmx vs Plume runtime.** Navigation, regions and keep ride htmx (boosted swaps, `hx-preserve`, `HX-Trigger`). Posts and
   live updates ride Plume's own scripts. A post reply can't trigger a region refresh with `HX-Trigger`, because htmx didn't
   send the request. Use `render_regions` in the reply body, or have the forms runtime honor `HX-Trigger`.
9. **Live after Back.** After a bfcache or htmx snapshot restore the chat's live updates did not resume (and a bfcache resume
   replayed the page's first rows again). Fixed here, see section 5.
10. **Islands vs raw Alpine.** Islands reject raw Alpine anywhere in the tree, which broke the prototype's palette and
    gutters until they were rewritten (section 2).

### 6.1 Where each clash fix stands (checked 2026-12-12, 1:32 PM ET, against origin)

A separate pass merges the gap branches, so nothing here is pushed to them. Items 1 to 8 are the eight cross-branch clashes.

| # | Clash | State | Where |
|---|---|---|---|
| 1 | window.Plume ownership | landed | master (forms) |
| 2 | Plugin API name (`use` not `extend`) | landed | master (live registers through `Plume.use`) |
| 3 | Two region markers on one block | **missing** | partial-refresh-regions: wrap the inner HTML with `enhance.mark` before `wrap_region` in both render sites |
| 4 | `render_region` name clash | **missing** | patch `regions-render-region-at-and-stream-vary.patch` |
| 5 | Error code collision | landed | master (keep uses 801 to 814, live 601 to 614) |
| 6 | Section order | **missing** | patch `islands-section-order.patch` |
| 7 | Vary on streams | **missing** | same patch as 4 |
| 8 | A form reply cannot trigger a region refresh | **missing** | patch `forms-hx-trigger-on-reply.patch` (against master; the forms runtime is merged) |

Patches are in `docs/design/desktop-interactive-wiring-patches/`. Each was applied to a scratch copy of its owning branch and the branch's own tests passed.
Item 3 has no patch file because it needs forms and regions together; it is two lines (regions-branch `routes.py`, both the layout and page render sites):
`blocks[n] = wrap_region(n, url, enhance.mark(n, inner) if n in enhance.targets(doc) else inner)`.
Items 9 (live after Back) and the palette fix are fixed on this branch and listed in section 5.

## 7. Dependencies

* Merged to master already: form-submissions, live-data-subscriptions, state-across-navigation, shared-components. This branch has master merged in.
  Still to merge: partial-refresh-regions, alpine-islands (for the raw-Alpine check and later islands), plus the clash fixes in 6.1.
  The local resolution of everything is `local/wiring-integration` on the Mac mini and is not pushed.
* Shimmed: python-data-loaders. The palette and the tab list read file data, and the send handler fakes a run. When the
  loader lands, `chat_index`, commands and the saved Python draft come from loaders.
* Not yet reconciled: the main V2 folder moved its fixtures into `_data/` with `shared = "…"`. The wiring copy still uses
  per-folder JSON and needs the same move.

## 8. Tests

Library (`tests/test_wiring.py`):

* Same-origin gate (cross-site, same-site, foreign Origin refused; same-origin and old browsers pass).
* Flush parsing: fields kept, reserved fields removed, bad page path, bad reason, bad bytes and oversized bodies refused.
* The script tag is versioned, prefixed and carries the nonce. Unsafe flush paths are refused at setup.
* Through Chirp: the runtime is served immutable, and flush answers 204, 403, 400 and 500 without leaking the error.
* Browser (Chromium): `mod+k` toggles the popover, listbox focus skips hidden rows and wraps, End and Enter open the last row,
  `pagehide` sends one beacon (none when unchanged) with the CSRF hidden field and without the password.

Prototype browser check (`check_wired.py` against fake Python handlers in `serve_wired.py`): the draft survives a swap, the next
chat starts empty, the draft returns on Back, a close flush reaches Python, Enter sends without navigating, the bubble
appears and the composer clears, a failed send shows the error and keeps the text, the palette opens on Cmd+K, filters and
opens with the keyboard, closing a tab survives a reload, and a dragged pane width survives navigation and reload.

Added with the fixes: browser tests for latest-wins typing posts and for a superseded post being aborted (`tests/test_form_browser.py`), HX-Trigger
stays as a patch, live resume after a bfcache or htmx restore with a fake EventSource (`tests/test_live_browser.py`), and in the prototype checks
(`check_fixes.py`): a multi-letter palette query filters on the whole query, Back and bfcache restores keep the feed with no repeats, and the
inspector composer sends, streams, flushes on close and shows a failed send.
Browser tests cover draft persistence across reload after offline and server errors, successful sends, and edits during a send. The open-tab shape change remains to test.

## 9. Decisions (approved by Lawrence, 2026-12-12)

1. **Decided.** Plume gets a small `wiring.js` (shortcuts, listbox keys, flush on close) instead of putting these in islands or in each app.
2. **Decided.** Closing the window hands the draft to Python by beacon, so Python owns durable drafts and the browser keeps only the per-tab copy.
3. **Decided.** The palette filters on the server through a form post on every keystroke, not in the browser. The newest keystroke wins (section 5).
4. **Decided.** The open-tab list is kept per window or tab, as a form of checkboxes. Adding or removing a chat resets the open set to just the current chat.
5. **Decided.** Pane widths are kept per window (session storage) and shared across all chats, not saved per chat or to Python.
6. **Decided.** Only Cmd, Ctrl or Alt chords are global shortcuts. Plain keys never are.
7. **Decided.** The palette and panes stay off islands until islands gain a list binding and a drag action.
8. **Decided.** The cross-branch clash fixes in section 6 go back to their owning branches, not into this one. Where each stands is in 6.1.
