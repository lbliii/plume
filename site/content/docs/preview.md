---
title: Python loaders and islands
description: Follow a run ID from a URL into a Python loader, then try a counter that keeps its value in one browser tab.
weight: 100
---

A dashboard needs a fresh list of runs every time it opens. A counter in a travel planner needs to remember a number while someone works in a tab. These examples show where each value lives and when it changes.

Use a trusted Plume checkout and run `python -m pip install "bengal-chirp[forms,sessions]>=0.15.3,<0.16"` in the environment where you installed Plume. Run the examples from the repository root.

## Read fresh data

Start with `plume describe demos/monitor/page.plume --json`. You can inspect what the monitor expects without running the application. Before going further, read [the monitor’s loaders](https://github.com/lbliii/plume/blob/master/demos/monitor/loaders.py). The next commands execute Python from the project.

```sh
plume check --trust-loaders demos/monitor
plume serve demos/monitor
```

Open `http://127.0.0.1:8000/` and follow a run. The detail page describes what to fetch.

```toml
[detail]
type = "Run"
load = "run"
args = ["run"]
```

The two uses of `run` here have different jobs. The `load` line names a registered Python function. The string inside `args` names the input containing the ID from the URL. Plume passes that ID to the function and checks the returned value against `Run`.

If two parts of the route tree ask for the same call during one render, Plume can reuse the result. On the next request it fetches the value again. Your host must check whether the viewer may read that run before returning it.

Stop the server with Ctrl+C. Commands that check, list or build routes require `--trust-loaders` to import the root `loaders.py`. A static export contains the data returned during the build. Use public fixtures when you plan to share it.

## Add a bounded counter

An island is a region of a page with its own state and event handlers. [The trail counter](https://github.com/lbliii/plume/blob/master/demos/islands/page.plume) declares `stops` as an integer from zero to three. Check it first.

```sh
plume check --strict demos/islands
```

Start `plume serve demos/islands` and press **Add a stop** four times. The number stops at three. Reload the same tab. The count returns because the island specifies `keep = "tab"`.

The `@islands` section follows `@interactions` and comes before `@live` and `@keep`. The handler increments the field and `plume-text` displays it. Keep private values out of browser state. Pages with islands reject raw Alpine expressions and executable script tags.

The checker can validate these declarations without a host. To try the buttons, use the hosted page. A standalone render or static build leaves out the island runtime.

## Give a disclosure motion

If the control just reveals a panel, you can use [a local binding](/docs/interactions/) in a static document. [Motion Studio](/docs/motion/) shows how to open and close that panel smoothly.
