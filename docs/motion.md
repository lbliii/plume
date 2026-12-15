# Plume Motion

Open a print in the [gallery](../examples/motion). The same print grows into its detail view. Open the inspector and its rows arrive in order. Close it halfway and it reverses. The artwork tells you where you came from and the panel shows where the tools live.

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

## A reversible blade

```text
 Click Inspect ──► open = true ──► reveal panel ──► cascade fields
                                        │
 Close while moving ────────────────────┘
          │
          └──► return focus ──► inert ──► slide out ──► hidden
```

Save this as a standalone page or a route. Bind the control and the panel to the same boolean. The initial HTML matches the initial state.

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
