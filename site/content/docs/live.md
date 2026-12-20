---
title: Live updates
description: Update a run monitor while it’s open, share a SQLite list with authorized viewers and test what happens after a disconnect.
weight: 70
---

A run finishes while two people are watching it. Each person needs one current status and a running log. Sending the same update twice would be harmless for the status label, but it could leave duplicate lines in the log.

The [runs example](https://github.com/lbliii/plume/tree/master/examples/live/runs) handles the two jobs separately. A topic identifies a stream of events for a particular run. The page connects each topic to a named block and tells the browser whether to replace the block’s contents or append new rows.

## Start with one worker

Use a trusted checkout with [Chirp installed](/docs/hosting/). In the Python process that serves your routes, create one hub and give it to the application.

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

Call `await publish_status(run_id, status)` after the application saves the new status. The ID in the topic must match the run the viewer has open. The host checks the event payload and renders the status block. Put any editable fields outside that block so a status change won’t replace someone’s unfinished work.

`LiveHub` keeps its history in the worker’s memory. If a second process publishes to a different hub, the first worker won’t see that event. For several workers on one machine, [share a local replay database](#use-several-workers-on-one-machine).

## Watch a SQLite list with Burrow

Sometimes the interesting event is simply that the rows in a query changed. For example, a team may want to see the latest 50 notes in one room, regardless of which process edited them.

This example needs the development checkout. Install `python -m pip install '.[burrow]'` at its root. The adapter uses Chirp’s experimental `chirp.data._burrow` API. You’ll supply a database connection and a permission check in your own host.

Save the following as `pages/{tenant}/page.plume`. The page starts with an empty list. When the host admits the viewer to the stream, the first snapshot fills it.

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

The SQLite table needs an `id INTEGER PRIMARY KEY`, integer `tenant` and `room` columns and a non-null text `body`. The window below selects the 50 newest IDs within a tenant and room. Apply the SQL returned by `window.migration()` once in a schema migration before serving the route.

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

Use the serving loop’s database connection for `worker_db()`. Implement `can_read_now(request, tenant, room)` against current permissions. The example deliberately keeps the mapping between topic names and database IDs on the host.

## Who can share a watch?

For `notes/acme`, the mapping picks tenant 1 and room 7. Every viewer authorized for this topic must be entitled to the same rows and columns. Plume opens one watch for each active topic and binding on a serving loop. It calls the factory without a viewer session. If editors can see private notes and readers can’t, give the two groups separate authorized topics with the appropriate data for each.

The host needs to protect both the initial HTML and the event stream. A stream check comes too late to protect a value already embedded in the page. Plume checks the full set of topics on connection, on every poll even when idle, and before delivery. If permission is withdrawn, the client clears the live regions and the stream ends. Reconnecting requires a fresh authorized snapshot.

## What happens when one note changes?

For a single unconditional loop with one plain `<li>` per record and escaped field reads, Kida can render a changed row once. Plume can share the HTML and JSON update among eligible viewers. The browser replaces just the affected nodes. Matching IDs stay on the server unless you display them in the template.

An insertion, removal, reorder or change to more than 16 rows calls for a full block replacement. Older clients receive full blocks too. Filters, surrounding context, loaders, interactions and islands can require separate renders for each viewer. Even when viewers share the same bytes, each connection has its own socket, progress and backpressure.

The default poll interval is half a second. `BurrowSource(open_watch, interval=0.2)` checks more frequently, but several commits can still arrive between polls. If readers need a log of individual events, supply `live=hub` alongside the Burrow binding and authorize the log topics too. They use the same EventSource and retain the hub’s replay behavior.

## Use several workers on one machine

Replace the `LiveHub()` construction in the first example with this code before creating the app.

```python
from pathlib import Path
from plume.live_sqlite import SQLiteLiveHub

hub = SQLiteLiveHub(Path("runs-live.sqlite3").resolve())
```

Give every Pounce async worker the same persistent path in a private application directory on local storage. The SQLite hub shares the cursor across workers and restarts. It keeps 64 events per topic by default. Use separate files for different applications and environments.

## Check recovery

1. Open one run in two tabs and publish a status change. Both tabs should show the new value.
2. Disconnect one tab, publish again and reconnect. Check whether that tab catches up from the retained events.
3. Restart the worker. An in-memory hub has lost its history. Reload the page and make sure the initial render reads the saved status.
4. For the notes example, revoke one viewer’s access while the room is quiet. Check that their notes disappear and the other viewer stays connected.

Use the same middleware for the page and its stream. `live_authorize` supplies additional topic checks and `state_namespace` separates drafts by account. Keep the durable record in application storage. The [live protocol](https://github.com/lbliii/plume/blob/master/docs/design/live-data-subscriptions.md) describes replay limits and resets.
