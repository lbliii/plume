# Keep a print in view as the layout changes

An editor chooses a print on a contact sheet. The grid makes room for
a larger image while its caption appears. If both effects write the same
transform, the caption animation can move the print back to its old position.

Give the outer wrapper a stable key. Plume can measure where that wrapper
was and where CSS put it. Put the caption on its own track inside the
wrapper so it can fade in while the print moves. The [motion guide](../motion.md)
shows the corresponding markup.

```text
    CSS grid, class change, reparent or synchronous replacement
    old boxes ──── match by key ──── new boxes
                         │
                invert the change, then release to CSS
                         │
                 keyed outer wrapper
                  └─ tracked content
                         │
           single clock, nested intervals
           ├─ cover         [0 ─── .4]
           └─ article           [.3 ───────── 1]
                                title   paragraphs
```

## Geometry

Mark a stable container with `data-plume-layout="prints"`. Give each moving
HTML wrapper a unique public `data-plume-key`. A name identifies the scope for
authors. Each instance owns its own matches. CSS supplies both layouts. Plume
measures boxes together, then animates translation and scale using the browser.
An interruption picks up from the visible pose. The new DOM, focus and reading
order take effect immediately. The controller never clones interactive content.

Observe layout-affecting DOM changes and box resizes. A synchronous host can
wrap a mutation in `PlumeMotion.layout(root, change)` to capture the exact
before and after poses, including mutations outside the observed attributes.
A missing key, duplicate key, empty box, nested owner or unsuitable transform
must never block a commit. Skip unmatched items. Avoid layout measurement on
animation frames. Put rotation, local effects and timeline tracks inside the
wrapper. Use a flat set of wrappers in one coordinate space. Keep route-level
shared artwork with the existing navigation adapter.

## Composition

A timeline can combine its own tracks with parallel or overlapping `clips` and
a weighted `sequence`. Each child has a name and a reusable `clip` description.
Map child time into its parent once at registration. Staggers must fit inside
their own clip. Reject cycles, conflicting properties and ambiguous markers.
A clip does not create another clock, event loop or owner. Seeking, changing
speed, reversing, pausing and spring settling all sample the same playhead.
Named stops use dot-separated paths such as `article.title.start`.

## Acceptance

- Strata rearranges a contact sheet of landscape studies and opens the chosen
  view. The cover and article have independently timed entrances.
- Atelier carries the same edited artwork into a proof layout. Inspector and
  ink controls form a sequence. Layer edits survive every layout change.
- Orbit 50 moves the optical assembly into a bench view. Its explanatory text,
  disassembly and closing aperture share a clock with named chapter stops.
- Generated browser tests interrupt moves, replace keyed elements, resize
  the viewport, reverse nested sequences and remove scopes. Check continuity,
  final layout, reduced motion and cancellation. Measure real frame gaps and
  missed frames, layout work, live effects and retained resources. Keep machine
  dependent timing thresholds opt-in. Enforce bounded work and cleanup in CI.

## What the stress run caught

On local headless WebKit at 1030 × 760, repeatedly toggling the first
study while playing the cover gave median frame gaps of 39–43 ms. Disabling
the card color filters left the slowdown in place. Removing the landscape's
full-size SVG turbulence filter brought the median down to 17 ms. The final
illustration uses a repeating 64 × 64 tile for the paper grain and also
measured 17 ms. The comparison used eight toggles, five browser callbacks
apart. These measurements describe that workload on this machine.

Chromium also showed animation event handlers surviving a cancellation
until a later collection. Clearing finish and cancel handlers when retiring
each move brought the measured listener delta back to zero in the repeated
workload. See [running the probe](../../site/README.md#scene-performance).
