# Animate a panel that can change direction

Open a print in the [gallery](../examples/motion). Click **Inspect print**,
then close the panel before all the rows have appeared. Where does
keyboard focus go? Do any rows keep moving after the panel disappears?

Those two questions are useful tests for an animation. A visitor can
change their mind while the browser still has work scheduled. In this
example a single boolean owns the open state. Everything you see follows
that value, even when a second click interrupts the first transition.

Run the server from a trusted checkout. Stop it before running the build
command, or use a second terminal.

```sh
plume check examples/motion
plume serve examples/motion
plume build examples/motion build/prints
```

## Where it fits

```text
      .plume page + components + layout
                       │
                 Kida renders HTML
                       │
          ┌────────────┴────────────┐
      Static HTML            Chirp on Pounce
          └────────────┬────────────┘
                       ▼
                   Browser
    ┌──────────────────┼──────────────────┐
 Local state     htmx navigation     Optional Alpine
 and forms       and region swaps    interactive islands
    └──────────────────┼──────────────────┘
                 Plume Motion
          ┌────────────┼──────────────┐
         CSS     Web Animations   View Transitions
        press      panel, rows    matching artwork
```

Plume checks the names and supplies the browser code. Kida passes ordinary HTML attributes through components. The host still decides what to render. The browser moves the parts that changed. A static page needs neither htmx nor Alpine.

## Make the panel reversible

```text
 Click Inspect ──► open = true ──► reveal panel ──► cascade fields
                                        │
 Close while moving ────────────────────┘
          │
          └──► return focus ──► inert ──► slide out ──► hidden
```

Save this as a standalone page or a route. Before the script runs, the
button already says `aria-expanded="false"` and the panel is hidden.
Compare `data-plume-expanded` on the button with `data-plume-show` on
the panel. They read the same value.

```text
@plume 1
title = "Print studio"

@data
[open]
type = "bool"
value = false
state = true

@layout
<button id="inspect" type="button" aria-controls="tools" aria-expanded="false"
        data-plume-expanded="open" data-plume-motion="press">Inspect</button>
<aside id="tools" hidden data-plume-show="open" data-plume-motion="panel-end">
  <ul data-plume-group="cascade">
    <li data-plume-motion="rise">Dimensions</li>
    <li data-plume-motion="rise">Paper</li>
    <li data-plume-motion="rise">Edition</li>
  </ul>
</aside>

@interactions
[inspect_print]
on = "click"
element = "inspect"
do = "toggle"
state = "open"
```

The panel stays in its layout until the close completes. Position it as an overlay for a drawer. Keep essential information reachable via ordinary links or a native disclosure when scripting is off. Use an immediate hide for sensitive content.

## Recipes

| Attribute | Values and behavior |
| --- | --- |
| `data-plume-motion` | `fade`, `rise`, `scale`, `panel-start`, `panel-end`, `arrive` on entry and local visibility. Logical panel sides follow text direction. |
| `data-plume-motion` | `lift` on hover, `press` on activation, `confirm`, `pulse`, `blink` and `pending` for brief feedback. Provide a visible status label. |
| `data-plume-motion` | `reveal` on entering the viewport, `scroll` for a scroll-linked reveal. `none` opts a subtree out. |
| `data-plume-group` | `cascade` delays direct entrants by 35 ms each up to 140 ms. `reorder` moves surviving keyed rows after a change. |
| `data-plume-key` | Stable nonempty item identity, unique among direct siblings in a reorder group. Keep keys public and independent of list position. |

Add `data-plume-navigation="fade"` on a shared layout around its content block to opt a public gallery into navigation transitions. Add `data-plume-share="print" data-plume-key="{{ item.id }}"` to the artwork on both routes. Use one occurrence of each pair per document. Leave navigation off for private material. Never put account or permission changes inside a captured view.

```text
 Gallery             Same public identity           Detail
 ┌───┬───┬───┐                                      ┌─────────┐
 │ A │ B │ C │ ────── print + key B ──────────────► │    B    │
 └───┴───┴───┘                                      └─────────┘
       ◄────────────────── Back ─────────────────────────┘
```

Use a dedicated wrapper for movement if the artwork already has its own transforms. Override timing on any ancestor, for example in a stylesheet.

```css
.gallery {
  --plume-duration-panel: 260ms;
  --plume-duration-fade: 160ms;
  --plume-duration-share: 400ms;
  --plume-distance-rise: 10px;
  --plume-ease-enter: cubic-bezier(.2,.75,.2,1);
}
```

Replay an entrance while it is moving to continue from the visible opacity, translation and scale. The new duration starts at that point. Once the element settles, replay starts the full entrance again. The stylesheet supplies the resting values. A local disclosure keeps control of its own open or close, including when it starts open.

A shuffle can pick up a row during its cascade. The controller measures the row at its visible position and preserves its opacity and scale. For predictable movement use a group with ordinary layout or an axis-aligned positive scale. Put rotation and skew on an inner wrapper.

The browser's reduced-motion preference takes precedence. Test the same actions with reduced motion on, including a change during a close. Every state change must still complete.

See [design and acceptance scenes](design/motion.md) for architecture and longer-term goals.

## Connect to the stack

* **Local state** uses the existing toggle and set actions. `data-plume-expanded` writes `aria-expanded`. `data-plume-pressed` remains available for a toggle button. Both take booleans.
* **Alpine** supplies its own presence transitions for an island's `plume-show` or `plume-hide`. Plume emits literal transition classes for presence recipes. Use a single visibility binding on each node. The local panel's reversal, focus handling and stagger are specific to local state.
* **Posts and live data** animate inserted elements. For sorting, keep the `data-plume-group="reorder"` container mounted around the replaced block or use it as the live target. Plume measures direct children before and after the mutation. Groups above 24 elements and duplicate or missing keys skip movement. A burst of live events skips repeated animation. Resync and history restoration stay quiet. Deleting a subtree removes it immediately.
* **Navigation** belongs on a public layout containing the links and content slot. When a tree opts in, `route_app` turns off Chirp's global transition injection. Native htmx 2 and 4 handle the actual swap. Manual mounts leave global view transitions off. Ordinary same-origin page loads can transition when both documents opt in. A duplicate match skips sharing. Keep public keys within 128 characters.
* **Delivery** uses fingerprinted JS and CSS on the route host. A layout that can load a moving page through a partial swap gets the controller up front. Standalone documents and static exports embed it, so the script and style policy must permit that content. Bare fragments depend on their host. A route tree without motion loads no motion assets. Unsupported API features degrade to the normal state change.

## Choreograph a scene

Run `plume serve examples/choreography` and use the slider to stop time. In
[Strata](../examples/choreography/page.plume) one landscape changes crop as the
cover opens into an article. In [Atelier](../examples/choreography/workspace/page.plume)
the canvas makes room for an inspector and a second tool slides over it.
Reorder the layers with their handles or arrow keys. Edits and the simulated
feed live in the page. In [Orbit 50](../examples/choreography/product/page.plume)
scroll, drag horizontally or choose a chapter to take the lens apart.

Put the parts in a named root. Register the schedule once in trusted code in
the shared layout, after the runtime loads. This example also works as a
standalone document.

```html
@plume 1
title = "Spread"
@layout
<section data-plume-timeline="spread">
  <button>Change layout</button>
  <h1 data-plume-track="title">The long light</h1>
  <p data-plume-track="line">The sun went down twice.</p>
  <p data-plume-track="line">The river caught the last light.</p>
</section>
<script>
document.addEventListener("DOMContentLoaded", () => {
  PlumeMotion.choreograph("spread", {
    duration: 900,
    tracks: [
      {target: "title", end: .6, frames: [{translate: "0 0"}, {translate: "12% 0"}]},
      {target: "line", at: .3, end: .85, stagger: .15, easing: "ease-out",
       frames: [{opacity: .4}, {opacity: 1}]}
    ],
    setup({root, clock, signal}) {
      root.querySelector("button").addEventListener("click", () => {
        clock.to(clock.destination === 1 ? 0 : 1);
      }, {signal});
    }
  });
});
</script>
```

The whole scene lasts 900 ms at normal speed. The title moves for the first
60%. The paragraphs start at 30% and 45%. Each holds its first and last
keyframe outside its window. See the [timing diagram](design/choreography.md).

| Clock command | Effect |
| --- | --- |
| `clock.play()`, `clock.pause()`, `clock.resume()` | Travel toward 1, hold the current frame or continue a paused trip with its original destination and timing. |
| `clock.replay()`, `clock.replay("print.start")` | Start at zero or a marker and travel to 1. Static playback emits only the destination, even for subscribers that update controls. |
| `clock.reverse()` | Change direction from here. At rest on either end, travel to the other end. |
| `clock.seek(.4)` | Stop and set progress directly. Use this for scroll and drag. |
| `clock.to(.5, {spring: true})` | Settle at a chapter stop. The spring can overshoot an interior stop. Omit the options for linear travel. |
| `clock.rate = .5` | Play at half speed. Rates must be positive and finite. |
| `clock.subscribe(fn)` | Read progress immediately and after each update. Returns an unsubscribe function. |

Read `progress`, `playing`, `paused` and `destination` on the clock. A host can retrieve it
with `PlumeMotion.getTimeline(root)`. Reduced motion, hidden documents and a
`data-plume-motion="none"` ancestor settle playback at its destination. Direct
seeking still selects a frame. Without Web Animations the controller displays
the nearest authored frame by index.

Use literal lowercase names starting with a letter, up to 48 letters, digits
and hyphens. A root owns either a timeline or a custom scene. Track names are
local to the nearest timeline. Use explicit start and end values for each
animated property and give each property one owner at a time. Times range from 0 to 1
including the final stagger. Duration defaults to 1000 ms. Invalid schedules,
duplicate property owners and missing targets fail at registration or mount.
Registration rolls back on failure. If a later swap inserts a malformed root,
Plume cancels its effects, reports the error and mounts the remaining scenes.

### Replace a track or a scene

A track belongs to its nearest timeline. The root owns the clock. Plume batches
insertions, removals and changes to track and timeline names at the DOM mutation
checkpoint. Replacing a track preserves the clock's progress, direction, rate,
destination and paused state. A stagger follows the new document order. Other
track groups keep their Web Animations. Text edits leave the effects alone.

```js
const scene = document.querySelector("[data-plume-timeline]")
const clock = PlumeMotion.getTimeline(scene)
scene.querySelector('[data-plume-track="heading"]').replaceWith(newHeading)
// Only needed if this same task must read the new frame immediately.
PlumeMotion.refreshTimeline(scene)
clock.replay("title.start")
```

Give the replacement the same track name. If a required group disappears or
its stagger no longer fits, Plume releases the invalid bindings and reports
the error. Inserting valid tracks repairs the binding at the current playhead.
An explicit refresh throws on invalid markup. Setup runs once per mount.
Delegate input events to the root when controls can be replaced. References
captured by application code still point to the original elements.

Replace the root for fresh state. Plume aborts the signal, cancels effects and
runs the cleanup returned by `setup` when that root leaves. A host retaining
an inactive root can call `PlumeMotion.disposeTimeline(root)` repeatedly.
Automatic mounting stays disabled for that element until
`PlumeMotion.refreshTimeline(root)` creates a fresh clock. A cloned root has
its own lifetime.

Registration remains atomic by default. For independent instances pass
`{isolate: true}` as the third argument to `PlumeMotion.choreograph`.
Malformed markup then produces a console error naming the timeline while
healthy siblings mount. Invalid definitions still throw before any mount.
Use a single `clock.replay()` in place of a seek followed by play to avoid
transient start values in reduced motion. A synchronous seek in a subscriber
supersedes the previous notification for later subscribers.

Keep data changes outside progress callbacks. Use those callbacks for focus,
inert regions and accessible labels, which must also work when playback skips
straight to the destination.

## Automatic shared layouts

In Strata, open **Field notes** and select a study. In Atelier, choose **Proof**
after editing a layer. In Orbit 50, open **Optical bench** while dragging the
slider. Each example keeps the same objects, even when a different CSS layout
positions them.

Put a stable name on the container and give each moving wrapper a public key.

```html
<section data-plume-layout="prints">
  <figure data-plume-key="sun">…</figure>
  <figure data-plume-key="river">…</figure>
</section>
```

Change the grid or flex rules with a class. Plume automatically matches keys
and animates position and size. The same approach works when the DOM owner
replaces or reparents wrappers within the scope in one update. Inserting a new
key or removing an old one commits immediately. For navigation across documents
use `data-plume-share` on the two pages.

Plume watches element insertions and removals, class, style, hidden, open,
aria-pressed, motion and key changes within the scope. ResizeObserver handles
box resizes where available. For a synchronous change outside that set, such
as an ancestor attribute, bracket the change explicitly.

```js
const prints = document.querySelector('[data-plume-layout="prints"]');
PlumeMotion.layout(prints, () => document.body.toggleAttribute("data-reading"));
```

Keep the scope mounted. Use one layer of plain, non-inline HTML wrappers with
distinct keys of up to 128 characters. Work in one axis-aligned coordinate
space. A positive scale on the scope is supported. Place local rotation,
timeline tracks and custom transforms on the content inside. Nested groups
own their own keys. Duplicate, hidden, empty and transformed wrappers skip
matching. CSS controls the final size and reading order. Scaling can stretch
text temporarily, so keep long text out of the scaled wrapper. The layout
transition runs for 460 ms, independently of the timeline. Reduced motion
commits directly. A new layout interrupts from the visible pose.

## Compose clips

A clip is a plain JavaScript object. Use `clips` to overlap intervals, or
`sequence` to divide the parent interval among consecutive children. Nested
times are always local to their clip. Here's a background light that brightens
and dims while the title appears.

```js
const fade = (target, from, to) => ({
  tracks: [{target, frames: [{opacity: from}, {opacity: to}]}]
});
PlumeMotion.choreograph("lighting", {
  duration: 1800,
  sequence: [
    {name: "rise", weight: 2, clip: fade("light", .1, 1)},
    {name: "fall", weight: 1, clip: fade("light", 1, .4)}
  ],
  clips: [
    {name: "title", at: .2, end: .8, clip: {
      markers: {halfway: .5},
      ...fade("heading", 0, 1)
    }}
  ]
});
```

The root needs `data-plume-timeline="lighting"` with `light` and `heading`
track descendants. Register after the runtime loads. Use the same clock to
control every clip. `clock.seek("title.halfway")` lands at 50% of the whole
timeline. `clock.to("rise.end")` travels to two thirds, and
`clock.resolve("fall.start")` returns that same position. The root and each
child reserve `start` and `end`. Markers and sibling names must be unique.
Sequence weights default to one and must be positive. Keep duration and setup
on the root. Clips share its lifetime and playhead.

Two tracks can take turns controlling the same property. Leave no overlap,
including the stagger of repeated targets. Match the endpoints for a seamless
handoff. The earlier track holds through a gap and regains control on reverse.
Separate newly animated properties from continued properties on another track.
See the [design and acceptance criteria](design/layout-and-timelines.md).

## Direct an illustration

```sh
plume render --document examples/motion-study/page.plume > bloom.html
```

Open the [Bloom source](../examples/motion-study/page.plume). Drag the petals or use the arrow keys on the slider. Each ring has a paused Web Animation. Both read the same progress, with opposite rotations. **Release** drives them back to center with a damped spring. The spring and gesture belong to this particular scene. The resting artwork remains readable with scripts disabled.

For custom scenes, load trusted code once in the host document. Register after the controller loads, for example on `DOMContentLoaded`. Place `data-plume-scene="orbit"` on the containing element.

```js
window.PlumeMotion?.register("orbit", ({root, animate, signal}) => {
  const art = root.querySelector("svg")
  const replay = root.querySelector("button")
  let turn
  replay.addEventListener("click", () => {
    turn?.cancel()
    turn = animate(art, [{rotate: "-10deg"}, {rotate: "0deg"}],
                   {duration: 320, easing: "ease-out"})
  }, {signal})
})
```

The callback runs on mount, including newly inserted roots. Its optional return value is a cleanup function. Use the supplied signal for listeners and cancel your own timers or frame requests in cleanup. The controller cancels owned animations when the root leaves the document, the page hides or reduced motion becomes active. A scene can mount again. Unknown names stay still. The checker validates names and cannot prove a host registered the matching function.
