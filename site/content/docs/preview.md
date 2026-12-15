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

## Give a disclosure motion

[Try Motion Studio](https://lbliii.github.io/plume/motion.html) to play with each recipe and inspect its markup.

The motion preview works with [local bindings](/docs/interactions/) and plain HTML. Use the same boolean for the button and the panel. Replace the layout in the profile example with this markup.

```html
<button id="profile" type="button" aria-controls="elevation"
        aria-expanded="false" data-plume-expanded="expanded">Elevation profile</button>
<aside id="elevation" hidden data-plume-show="expanded" data-plume-motion="panel-end">
  <ul data-plume-group="cascade">
    <li data-plume-motion="rise">Summit · 3240 m</li>
    <li data-plume-motion="rise">Camp · 2860 m</li>
  </ul>
</aside>
```

Open and immediately close the panel. The slide reverses while the accessible state changes at once. Turn on reduced motion and repeat. The same controls work with no slide or stagger. An island can use a motion recipe alongside `plume-show` instead. Alpine owns visibility on that path.

```sh
plume check --strict examples/motion
plume serve examples/motion
plume serve examples/choreography
plume render --document examples/motion-study/page.plume > bloom.html
```

For a complete scene, open [Motion Studio](https://lbliii.github.io/plume/motion.html) and choose Strata, Atelier or Orbit 50. Select a study in Field notes, proof a print or switch to the optical bench. [Shared layouts](https://github.com/lbliii/plume/blob/master/docs/motion.md#automatic-shared-layouts) follow keyed objects between positions. [Nested clips](https://github.com/lbliii/plume/blob/master/docs/motion.md#compose-clips) share one reversible playhead. The [choreography guide](https://github.com/lbliii/plume/blob/master/docs/motion.md#choreograph-a-scene) includes a working two-track example.

The gallery connects the same print across routes. Bloom is a standalone scene with a draggable illustration and keyboard controls. See the [motion guide and diagrams](https://github.com/lbliii/plume/blob/master/docs/motion.md) for the recipes, integration points and limits.
