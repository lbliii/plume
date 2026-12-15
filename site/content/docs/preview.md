---
title: Python loaders
description: Try the Plume 0.3 development preview with a live run monitor.
weight: 100
---

These examples require the 0.3 development checkout. Run them from the repository root. The 0.2 package supports [local bindings](/docs/interactions/) without the preview.

## Read fresh data

The monitor gets its run list from Python. To inspect the declarations without running application code, try `plume describe demos/monitor/page.plume --json`. A trusted application can supply the values.

```sh
plume check --trust-loaders demos/monitor
plume serve demos/monitor
```

Open the local server at port 8000. Follow a run to see its detail page. The route passes its ID to a registered function. Plume checks the result against the page’s declared type.

```toml
[detail]
type = "Run"
load = "run"
args = ["run"]
```

The route tree shares identical calls within one render. A new request gets fresh values. The host owns authorization and services. Validate access before returning a record.

**Trust the source first.** Serving executes application code. Checking, listing routes and building require `--trust-loaders` to import the root `loaders.py`. Static builds contain the returned data. Use public fixtures for export.
