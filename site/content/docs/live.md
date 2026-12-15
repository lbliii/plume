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
