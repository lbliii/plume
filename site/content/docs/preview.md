---
title: Python loaders and islands
description: Try the Plume 0.3 development preview with a live run monitor and a browser counter.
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

## Add a bounded counter

Check the counter without starting a server.

```sh
plume check --strict demos/islands
```

To run it, install a Chirp checkout with the [companion extension](https://github.com/lbliii/chirp/pull/1146) in the same environment. Start `plume serve demos/islands` and press **Add a stop** four times. The output stops at three. Reload the tab and the count returns.

The `@islands` section follows `@interactions` and precedes `@live` and `@keep`. Declare typed fields and handlers. Use `plume-text` to show a value. Files declaring islands reject raw Alpine expressions and executable script tags. Keep sensitive data out of browser state.

The compiler can validate an island without the host. A standalone render or a static build does not run the island runtime.
