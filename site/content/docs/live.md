---
title: Live updates
description: Choose a live hub, publish a typed event and recover after a worker restart.
weight: 70
---

A live subscription connects a topic to a named block on the current page. In the [runs example](https://github.com/lbliii/plume/tree/master/examples/live/runs), the status block replaces its contents and the log appends new rows.

## Start with one worker

```python
from plume.chirp_plugin import route_app
from plume.live import LiveHub

hub = LiveHub()
app = route_app("examples/live/runs", live=hub, managed_assets="bundle")

async def publish_status(run_id: str, status: str):
    return await hub.publish_async(
        f"runs/{run_id}/status", {"id": run_id, "status": status}
    )
```

Call `publish_status` from the running application after you save the new status. The page subscribes to the concrete run ID. The host checks the payload and renders the block. Keep editable fields outside replaced elements.

## Watch a SQLite list with Burrow

A typed `@live` list can follow committed changes without a publisher, row annotations or custom JavaScript. Install `pip install '.[burrow]'` from this checkout. The adapter uses Chirp's experimental `chirp.data._burrow` API.

Save this page as `pages/{tenant}/page.plume`. Its initial list is empty. The first authorized snapshot fills it.

```text
@plume 1
title = "Notes"

@data
[types.Note]
body = "str"

[tenant]
type = "str"
input = true

[notes]
type = "list[Note]"
value = []

@layout
<main>
  <ul id="notes">
    {% block feed %}
      {% for note in notes %}<li>{{ note.body }}</li>{% end %}
    {% end %}
  </ul>
</main>

@live
[updates]
topic = "notes/{tenant}"
block = "feed"
element = "notes"
data = "notes"
```

Use an existing SQLite table with `id INTEGER PRIMARY KEY`, integer `tenant` and `room` columns and a non-null text `body`. Apply the SQL from `window.migration()` once in a schema migration before serving. The window follows the 50 newest IDs in one tenant and room.

```python
from dataclasses import dataclass
from chirp.data import shape
from chirp.data._burrow import Burrow, Window
from plume.burrow import BurrowSource
from plume.chirp_plugin import route_app

window = Window("notes", "tenant", "room", ("id", "body"), 50)

@shape(window.sql, scope=window.tenant)
@dataclass(frozen=True, slots=True)
class Note:
    id: int
    body: str

# Host-owned mapping. Each topic always identifies the same visible rows.
feeds = {"notes/acme": (1, 7), "notes/north": (2, 3)}

async def open_watch(topic):
    tenant, room = feeds[topic]
    return await Burrow.open(
        worker_db(), window, Note, tenant=tenant, partition=room
    )

async def authorize(request, topics):
    for topic in topics:
        if topic not in feeds or not await can_read_now(request, *feeds[topic]):
            return False
    return True

app = route_app(
    "pages",
    burrow={"notes/{tenant}": BurrowSource(open_watch)},
    live_authorize=authorize,
    managed_assets="bundle",
)
```

Supply `worker_db()` from the serving loop's database lifecycle and implement `can_read_now(request, tenant, room)` against current permissions. Protect normal HTML requests with the same access policy. The stream gate cannot protect data embedded in the first page response.

- **Access stays private.** Plume requires a positive decision for the entire set of resolved topics. It checks on connection, on each poll even when idle, and before delivery. A denial during streaming clears the live regions and ends the stream. A reconnect starts with a fresh authorized snapshot.
- **Data sharing follows the topic.** Each active topic and binding gets a watch per serving loop. The factory runs without viewer context. Never use the first viewer's session to choose rows. If permissions change the visible records or columns, use separate authorized topics and projections. A private template alone cannot enforce row access.
- **Row rendering is automatic.** For a single unconditional loop with one plain `<li>` per record and escaped field reads, Kida renders each changed row once for matching viewers. Plume shares that HTML and the JSON update. The browser replaces only the affected nodes. IDs used for matching stay on the server unless the template displays them.
- **Fallbacks preserve the page.** Insertions, removals, reordering and more than 16 changed rows trigger a full block replacement. Filters, surrounding context, loaders, interactions and islands use per-viewer rendering. Older clients get full blocks. Each connection keeps its own progress, backpressure and socket.
- **Updates need no publish call.** The default poll interval is half a second. Set `BurrowSource(open_watch, interval=0.2)` to change it. Intermediate commits can coalesce. For append logs, provide `live=hub` alongside the binding and authorize those topics too. They retain normal replay on the same EventSource.

## Use several workers on one machine

Replace the hub construction with the following before creating the app. Give each Pounce async worker the same persistent local database path in a private application directory.

```python
from pathlib import Path
from plume.live_sqlite import SQLiteLiveHub

hub = SQLiteLiveHub(Path("runs-live.sqlite3").resolve())
```

The default replay window holds 64 events per topic. SQLite shares the cursor across workers and restarts. Use a separate file for each app and environment. This backend requires a single host and local storage.

## Check recovery

1. Open a run in two tabs and publish a status change.
2. Disconnect one tab, publish again and reconnect. The second tab can replay retained events.
3. Restart the worker. An in-memory hub loses its history, so the page needs current data when it renders again.

Protect the page and its event stream with the same middleware. Use `live_authorize` for additional topic checks and `state_namespace` to separate account drafts. Keep the durable record in application storage.

See the [live protocol](https://github.com/lbliii/plume/blob/master/docs/design/live-data-subscriptions.md) for replay limits and reset behavior.
