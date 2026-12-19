# Live data subscriptions (gap 6 of 8)

Status: draft for Lawrence's review. Implemented on branch `plume/live-data-subscriptions` in lbliii/plume.
Sample app: `examples/live/runs/`. Tests: `tests/test_live.py`, `tests/test_live_chirp.py`.

## 1. What it does

A region of a Plume page stays current while the page is open. The app publishes to a
topic, and every open page that shows that topic re-renders one named block on the server
and swaps it into the browser. Two shapes cover the cases we have:

* **replace**: a run's status badge, a chat header's presence dot. The newest value wins.
* **append**: terminal output, an activity feed. New rows go to the end; the browser keeps
  at most `keep` rows.

Scope boundary. This gap owns push and subscriptions only: topics, the hub, the stream and
the browser code that applies updates. It does not add a data source. A published payload
fills a data entry the page already declares, and the page's own block re-renders with it.
Read-side Python loaders belong to `plume/python-data-loaders`; carrying streams through
the desktop shell belongs to `chirp/desktop-plume-app-wiring` (section 9 is the interface
it mounts).

## 2. Interface

### 2.1 In the .plume file: the @live section

An optional section after `@interactions` and before `@keep`.
TOML, one table per subscription.

```
@data
[types.Run]
id = "str"
status = "str"

[types.Line]
n = "int"
text = "str"

[run_id]
type = "str"
input = true            # the {run_id} route parameter

[run]
type = "Run"
file = "runs.json"
pick = "run_id"         # first paint comes from the normal data source

[lines]
type = "list[Line]"
value = []

@layout
<p id="run-status">{% block status %}<span>{{ run.status }}</span>{% end %}</p>
<div id="terminal" role="log">{% block terminal %}{% for line in lines %}<div>{{ line.text }}</div>{% end %}{% end %}</div>

@live
[status_feed]
topic   = "runs/{run_id}/status"
block   = "status"       # the block that re-renders
element = "run-status"   # the element whose content is replaced or appended to
data    = "run"          # the data entry the payload fills for that render

[terminal_feed]
topic   = "runs/{run_id}/log"
block   = "terminal"
element = "terminal"
data    = "lines"
mode    = "append"       # "replace" (default) or "append"
keep    = 200            # append only, 1..5000, default 500
```

Keys: `topic block element data` are required; `mode keep doc` are optional. Unknown keys are errors.

Topics are lowercase segments joined by `/`. A `{name}` segment is a placeholder filled at
render time from an input of that name (in a route tree, only from a route parameter).
Filled values must be one safe segment (letters, digits, `. _ -`), so a value can never
widen or escape the topic.

The layout stays plain Kida. Nothing in `@layout` changes.

### 2.2 In the app: publishing

```python
from plume.chirp_plugin import route_app
from plume.live import LiveHub

hub = LiveHub()                              # all limits have safe defaults (section 5)
app = route_app("runs", live=hub)            # or PlumeRoutes("runs", live=hub)

hub.publish("runs/42/status", {"id": "42", "status": "running"})
hub.publish("runs/42/log", [{"n": 7, "text": "compiling..."}])   # append: a list of new rows
```

* `publish` is synchronous and returns the event id. Call it on the event loop thread
  (from a worker thread use `loop.call_soon_threadsafe(hub.publish, ...)`).
* The payload is checked against the declared type of the `data` entry at publish time,
  so a bad payload fails in the publisher's stack trace, not silently in a browser.
* The payload is copied (JSON round trip), so later mutation by the app cannot leak in.
* `route_app(..., live_authorize=fn)`: optional `fn(request, topics) -> bool` (sync or async), an
  extra gate on each stream.

### 2.3 For hand-wired pages

`Page.live_topics(inputs)`, `Page.render_live(name, payload, inputs)`, `Page.live_check(name)`
and `RouteTree.live_plan(path)`, `RouteTree.render_live(plan, payload)` are public, so a host
other than `PlumeRoutes` (the desktop shell, a test) can drive the same behaviour.

## 3. Compile behavior

### 3.1 What a render emits

When a hub is attached, every render of a route-tree URL carries a manifest:

```html
<script type="application/json" data-plume-live>
{"v":1,"url":"/runs/42","since":118,
 "subs":{"status_feed":{"el":"run-status","mode":"replace","keep":null},
         "terminal_feed":{"el":"terminal","mode":"append","keep":200}}}
</script>
```

* A full load puts it before `</body>` together with `<script src="/_plume/live.js" defer>`.
* A partial swap (boosted navigation) appends it to the swapped slot content.
* A URL with no live entries still gets a manifest with empty `subs`, which tells the
  runtime to close any stream left from the previous page.
* `since` is the hub's last event id, read before the page renders, so nothing published
  during the render is lost (the cost: an append row published mid-render can show twice).
* `<`, `>`, `&` are escaped inside the JSON so the manifest can never close its script tag.
* Static output (`plume build`) and apps without a hub emit nothing; pages show first-paint data.

The browser never names a topic. Topics are resolved on the server from the URL.

### 3.2 Transport

Server-Sent Events on the **page's own URL**: `GET /runs/42?plume-live=1&since=118`.
Using the page URL means any middleware that guards `/runs/42` (sessions, tenant checks)
guards its stream too, with no second route to forget.

Frames, all with `event: plume`:

| data | id | meaning |
|---|---|---|
| `{"m":"hello"}` | none | first frame for a matching hub, carries `retry:` (default 3000 ms) |
| `{"m":"restart"}` | none | different hub, fetch the current page and reconnect |
| `{"m":"replace","s":"status_feed","html":"..."}` | event id | set the element's content |
| `{"m":"append","s":"terminal_feed","html":"..."}` | event id | add to the end, then trim to keep |
| `{"m":"resync","s":"..."}` | event id | missed events are gone; refetch the region |

HTML is rendered by Kida with autoescape on, exactly as the first paint. Heartbeats are
Chirp's (every 15 s). The stream runs on Chirp's `EventStream`; no Chirp change was needed.

#### Optional Burrow snapshots

A manifest with `"rows":true` lets the runtime request `plume-live=2`. A v1 client
continues to receive replacements. Both use the same named event and URL.
Watched entries always start with a fresh replacement and never set an SSE ID.
Only published entries consume or advance replay cursors.

A patchable replacement carries `"count":N`. The browser retains references to
those N child elements. A message such as `{"m":"rows","s":"updates","edits":[[1,"<li>new</li>"]]}`
addresses zero-based positions in that connection's snapshot. Validate all edits
before changing the DOM. A missing or moved target requires a fresh stream.
A denial clears each live region via replacements and v2 sends `{"m":"revoked"}`
to stop automatic retries. The host must protect initial HTML separately.

#### Reproduce the row update comparison

Run `PYTHON_GIL=0 python tests/burrow_fanout.py` from an installed development
environment with the stack test dependencies. The harness opens independent
HTTP connections to one async Pounce worker and verifies each delivery.
Both protocols follow the same Burrow window of 50 notes. It commits five
single-row edits, waiting for every client after each commit. The comparison
excludes the initial lists, HTTP headers and transfer encoding. Bytes include
the SSE event name, data lines and delimiters across all viewers.

| Viewers | Full list renders (v1) | Single row renders (v2) | SSE bytes (v1) | SSE bytes (v2) |
|---:|---:|---:|---:|---:|
| 1 | 5 | 5 | 6,720 | 460 |
| 4 | 20 | 5 | 26,880 | 1,840 |
| 16 | 80 | 5 | 107,520 | 7,360 |
| 64 | 320 | 5 | 430,080 | 29,440 |

Measured on free-threaded Python 3.14.8, Kida 0.15.0, Chirp 0.15.1 and
Pounce 0.11.1. The 93.2% reduction in SSE bytes depends on list size and
markup. These measurements cover render calls and payload size. They do
not measure throughput or latency. The shared result ends at the immutable
Plume event. Chirp still encodes SSE and Pounce writes to each connection.

### 3.3 The browser runtime

`src/plume/static/plume-live.js`, served at `/_plume/live.js`, about 150 lines, no dependencies.

* Owns only `window.PlumeLive` (`scan`, `stop`, `apply`, `connected`).
* If the shared runtime from `plume/form-submissions` exists (`window.Plume.extend`), it also
  registers as the `"live"` extension. Nothing else touches that runtime, so the two merge
  without edits; once it lands, the manifest scan can move onto its swap hook.
* Finds manifests with a MutationObserver (works with htmx swaps, view transitions, and any
  other DOM insert), reads and removes each, and keeps one EventSource per page.
* Fires a bubbling `plume:live` event on each updated element.
* Append trimming counts element children, so an append block should render one element per row.

### 3.4 Reconnects

* While the browser's EventSource is reconnecting, it sends `Last-Event-ID` itself; the server
  merges the page's replay rings in publication order. A single cursor covers all
  topics. Only the last frame of a multi-target event or a reset group advances it.
  A client consuming the Python API saves `event.seq` only when `event.checkpoint` is true.
* Each page manifest includes the hub's random `generation`. The browser sends it
  with `since`. A different hub returns `{"m":"restart"}` after authorization,
  even when its sequence numbers overlap. The browser fetches the page again,
  replaces its live elements, and subscribes from the new manifest. Legacy clients
  without a generation retain numeric replay only.
* The default `LiveHub` is local to one event loop. For multiple workers on
  the same host, use `SQLiteLiveHub` (section 3.6).
* If the server refuses (503 when full, 403), EventSource stops; the runtime reopens with
  exponential backoff from 1 s to 30 s with jitter, passing `since`.
* Streams have a bounded lifetime (default 15 minutes). The server ends the stream and the
  browser reconnects with no gap, so no single request lives forever.
* Back-forward cache: the stream closes on `pagehide` and reopens on `pageshow`.

### 3.5 Backpressure

Every connection has a bounded queue (default 256). When a slow reader fills it, the queue
is dropped and the connection is marked overflowed; its next read gets one **reset** per
topic instead of the backlog. A reset renders the block from the topic's replay ring (the
newest value for replace, the last `keep` rows for append) as a `replace`. If the ring is
empty, the browser gets `resync` and refetches the region. A snapshot holds at most one ring of
payload references per subscribed topic, separate from the bounded event queue.
If any missed ring has a gap, the hub sends snapshots for the affected topics
together so a second disconnect can repeat the entire reset safely.

### 3.6 Shared history for Pounce workers

`plume.live_sqlite.SQLiteLiveHub(path)` works with the same `route_app(live=...)`,
`@live` declarations and browser protocol as the in-memory hub. All workers
must open the same dedicated local file. The file contains topic names and
JSON payloads. Store it outside the web root in the application's private data
directory. Use separate files for separate apps or environments.

* A SQLite transaction assigns the event id, writes the payload, trims history
  and updates the high-water mark together. `await hub.publish_async(topic, payload)`
  validates on the calling loop and runs the transaction off that loop. Synchronous
  producers can use `hub.publish`. A cancelled caller can still have a committed
  write. Make retries idempotent when duplicate appends would matter.
* A page reads the committed cursor before rendering. Each worker loop runs one
  reader while it has subscribers. It polls every 50 ms by default, reads each
  changed topic once per poll and dispatches to authorized connections on that
  loop. Adjust `poll_interval` in seconds to trade latency for disk activity.
  A commit on the same hub wakes its readers early. They batch nearby writes
  for up to 3 ms and increase the spacing between queries during bursts, up to
  50 ms or the configured interval, whichever is shorter. A quiet poll resets
  the spacing. A slow subscriber can also request a catch-up read after draining
  a skipped batch. This can increase reads during active use. Other processes
  still rely on polling. Every event comes from committed SQLite history.
  Each transaction opens and closes its own SQLite connection.
* The database keeps its generation across worker restarts. Stream authorization
  runs on every reconnect. On a read error the reader logs the error and closes
  streams so the browser retries. A replacement database has a new generation.
  Restart all workers when replacing the file.
* All writers must agree on `replay`, `max_topics` and `max_payload_bytes`.
  The SQLite topic limit evicts the least recently published topic, including
  topics watched in other processes. Missing history triggers a snapshot or a
  page refetch. The connection cap applies per hub instance in each process.
* SQLite serializes writes. Use this backend for one host with local storage.
  The event log is bounded. Applications still own their durable data and
  first-paint queries. Database changes in the application and a publication
  are separate transactions.

## 4. Per-tenant isolation

1. Topics come from the URL on the server; a client cannot ask for a topic.
2. In a route tree, topic placeholders may only be route parameters (BNG-614). A topic that
   used an input default would be one shared topic for every visitor.
3. Placeholder values are single safe segments (`../x`, `a/b` are refused).
4. The stream sits on the page URL, so the page's own auth guards it; `live_authorize` adds
   a topic-level check for apps without route middleware.
5. Payloads are copied on publish; one tenant's object cannot be mutated into another's view.
6. Tested: a client on `/t/acme` receives acme's rows and never beta's, published on the same hub.

Recommended topic shape for multi-tenant apps: `tenants/{tenant}/...`.

## 5. Bounds (the memory budget)

| Limit | Default | When hit |
|---|---|---|
| open connections per hub | 200 | 503 with Retry-After: 5; the browser backs off |
| queue per connection | 256 events | drop queue, send resets (3.5) |
| replay ring per topic | 64 events | older events fall out; a reconnect past them gets a reset |
| topics remembered | 4096 | idle topics evicted oldest first, 503 if new subscriptions cannot fit |
| payload size | 256 KB JSON | publish raises PayloadRejected |
| stream lifetime | 900 s | server ends the stream; browser reconnects |
| rows kept in the browser (append) | 500, max 5000 | oldest element children removed |

All limits are `LiveHub(...)` arguments. Connection cleanup is in a `finally`, so a client
disconnect, a cancelled task or a render error always unregisters the connection.

## 6. Failure modes

| Failure | Behavior |
|---|---|
| Dropped connection | EventSource retries with Last-Event-ID; missed events replay from the ring, or a reset/resync if they fell out. |
| Server full | 503; runtime backs off 1 s..30 s with jitter. |
| Slow consumer | Bounded queue overflows to resets (3.5). Publisher never blocks. |
| Unknown topic at publish | `UnknownTopic` raised: no page declares a topic like it (strict by default; `strict_topics=False` turns it off). |
| Unknown or malformed topic in a file | Check error (BNG-607, BNG-608, BNG-614) with a hint. |
| Payload of the wrong type / too big / not JSON | `PayloadRejected` at publish, with the type problem. |
| A block fails to render for one event | Logged. The stream asks the browser to refetch the affected element. |
| Element missing in the DOM (user navigated) | Runtime ignores the frame; the next manifest replaces the stream. |
| Page with no live entries asked for a stream | 404. Unknown URL: 404. Authorize hook says no: 403. |
| Hub forgot a topic while a client was away | Reset with an empty ring, so the browser does resync (refetch the page, copy the element). |

## 7. Check codes (BNG-6xx)

| Code | Meaning |
|---|---|
| BNG-601 | a live entry is not a table |
| BNG-602 | unknown key, or doc is not a string |
| BNG-603 | missing topic, block, element or data |
| BNG-604 | mode is not replace or append |
| BNG-605 | keep outside 1..5000, or keep without append |
| BNG-606 | entry name not lower_snake_case |
| BNG-607 | malformed topic |
| BNG-608 | placeholder is not a str or int input |
| BNG-609 | block not in the layout |
| BNG-610 | element id not in the layout |
| BNG-611 | data entry not declared |
| BNG-612 | append needs list data |
| BNG-613 | two live entries update one element |
| BNG-614 | route tree: placeholder is not a route parameter |

## 8. Dependencies on the other gaps

* **Shared browser runtime** (`plume/form-submissions`): assumed shape is a small global
  `window.Plume` with `extend(name, api)`. This runtime registers through it when present and
  works alone when not. Merge plan: keep `plume-live.js` as its own file; later swap the
  MutationObserver for the shared runtime's after-swap hook.
* **Named regions** (`plume/partial-refresh-regions`): today a live entry targets a block plus
  an element id. Once named regions exist, `region = "name"` should replace the pair (one
  name for "what re-renders and where it goes"), and `resync` should call that gap's region
  refresh instead of refetching the whole page.
* **Python data loaders** (`plume/python-data-loaders`): no overlap in code. A possible later
  mode is a payload-less "invalidate" event that re-runs the region's loader instead of
  carrying the value; the frame format leaves room for a new `m` value.
* **Nested layouts**: live entries in a `_layout.plume` already work (the plan walks the chain).

## 9. Stream interface for the desktop shell (`chirp/desktop-plume-app-wiring`)

The shell mounts the same Chirp app `route_app(dir, live=hub)` returns, so nothing is new:

* Stream: `GET <page url>?plume-live=1[&since=N]`, `Accept: text/event-stream`, optional
  `Last-Event-ID`. Responses: 200 SSE, 403, 404, 503 (Retry-After).
* Script: `GET /_plume/live.js` (served from the package, so it works offline in a bundle).
* The shell's one-time launch cookie gates both, because both are ordinary routes on the app.
* The shell owns its own hub instance and passes it in; publishing from native code goes
  through `loop.call_soon_threadsafe(hub.publish, topic, payload)`.
* If the shell needs a non-SSE transport, it can drive `RouteTree.live_plan` and
  `hub.connect(topics, since)` directly and send the same JSON frames over its bridge.

## 10. Test plan

Done (all run with a hard timeout; every stream test asserts the hub ends with zero connections):

* Parser and checks: a good file; one test per BNG-601..614; section order.
* Rendering: `render_live` uses the payload and escapes it; payload checks.
* Topics: matching, filling, unsafe values refused.
* Hub: delivery only to subscribers; payload copied; size, JSON and type rejection; unknown
  topic; slow consumer stays at most queue_size and resyncs; replay after reconnect; reset
  when events fell out; connection cap and release; topic table bounded; close wakes a reader.
* Chirp integration: manifest and script in a full load; manifest in a partial swap; empty
  manifest on a page with no live entries; live.js served; stream renders the right blocks
  for this URL only; tenant isolation; authorize hook (403); Last-Event-ID replay; 503 when
  full; 404 for no-live and unknown URLs; publish-time type errors; no hub means no change;
  30 short streams leave zero connections and a bounded topic table.

* The multi-worker tests cover concurrent writers, bounded replay, cleanup,
  topic isolation, and delivery to Chromium across Pounce workers. They
  reconnect to the second worker and then restart the entire supervisor
  against the same file on Python 3.14 and 3.14t.
* The installed-stack test uses Chromium to verify reconnect after a Pounce restart,
  first-paint recovery, draft preservation, feed trimming, topic isolation, and
  stream cleanup on a partial swap.

* The desktop browser check launches a private Perch window session and verifies append trimming through its authenticated stream.
* Run `PYTHON_GIL=0 .venv/bin/python tests/live_soak.py` on free-threaded Python with the test stack. It alternates publishers across two workers, verifies every cursor and payload for 48 clients over two minutes, and samples process RSS in KiB every ten seconds. Compare samples after warm-up. The runner times out stalled clients and tears down both workers.

Still to do:

* Render once per (file, entry, topic, event) instead of once per connection when many
  clients watch the same topic.

## 11. Decisions for Lawrence

1. A new `@live` section last in the file, instead of extra keys on `@data` or `@interactions`.
2. Updates are server-rendered HTML for a block, not JSON the browser templates.
3. The stream lives on the page's own URL with `?plume-live=1`, so page auth covers it.
4. In route trees, topic placeholders may only be route parameters.
5. Publishing a topic no page declares raises an error by default.
6. A slow client gets a fresh snapshot (reset) instead of the backlog.
7. The server code lives in Plume's existing Chirp plugin; Chirp itself needed no change.
8. Default limits: 200 connections, 256 queued events each, 64 replayed per topic, 15-minute streams, 500 rows kept.
