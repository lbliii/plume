# Motion in Plume

**Design direction · 15 December 2026**

See the [author guide](../motion.md) for the supported surface. This document includes future work and acceptance goals.

Give Plume authors a handful of checked HTML attributes for common transitions, a way to art-direct a single moment, and a guarantee that the application still works when every animation is skipped. Ship the recipes and their small optional browser module with Plume. Let Chirp coordinate navigation. Keep the dependencies of the other layers unchanged.

## What excellent looks like

**A gallery opens into a story.** Pick a print. The print grows from its exact position into the cover, holding its crop while the caption comes into focus. The masthead stays still. Back returns the print to its place. Only the selected image travels. A second selection halfway through takes over immediately. Under reduced motion the same title, crop, reading position and focus identify the selection.

**An application stays usable while it moves.** Open the inspector blade beside a document. Its edge reveals the panel, then the fields settle in a short cascade. Close it halfway and it reverses. A save acknowledgement changes just the status mark. A live comment arriving during the gesture never restarts the panel or moves the cursor. A blade here means an ordinary side panel.

These are the first two acceptance scenes. One shows what a designer can direct, the other exposes failures in interruption, layout and state. Build both before expanding the catalog.

## What the stack already does

The baseline is [Plume’s 0.3 development tree](https://github.com/lbliii/plume/tree/0a05ef88a112d437871b02627c9d02a56d0e858c/src/plume). The table describes the starting point. Later sections record the proposal.

| Boundary | Evidence | Design consequence |
| --- | --- | --- |
| Routed HTML | [Route composition](https://github.com/lbliii/plume/blob/0a05ef88a112d437871b02627c9d02a56d0e858c/src/plume/routes.py#L592-L654) names slots by depth and places an inherited htmx swap on a layout wrapper with `display:contents`. [Hosting](https://github.com/lbliii/plume/blob/0a05ef88a112d437871b02627c9d02a56d0e858c/src/plume/chirp_plugin.py#L579-L604) enables full transitions for ordinary route apps. | Animate the actual changed slot. A depth identifies a position, so check the shared layout chain before matching objects. |
| Document sites | A [site manifest](https://github.com/lbliii/plume/blob/0a05ef88a112d437871b02627c9d02a56d0e858c/src/plume/site.py) selects document mode. The host switches off automatic htmx and transition injection. Static exports have no persistent host. | Ship CSS separately. Keep document navigation, with optional same-origin transitions when both pages opt in. |
| Chirp | [The bridge](https://github.com/lbliii/chirp/blob/e6e32201130625e45e0fffa629e6fca9d8d3a1e7/src/chirp/server/view_transitions.py) can enable transitions globally and fade the root. [The navigation guide](https://github.com/lbliii/chirp/blob/e6e32201130625e45e0fffa629e6fca9d8d3a1e7/site/content/docs/tutorials/view-transitions-oob.md) separates navigation from out-of-band updates. | Give the host one explicit navigation policy. Avoid inherited or global capture for unrelated updates. |
| Local state and interactive islands | [Local bindings](https://github.com/lbliii/plume/blob/0a05ef88a112d437871b02627c9d02a56d0e858c/src/plume/runtime/local.js) set `hidden` before emitting `plume:state`. [Islands](https://github.com/lbliii/plume/blob/0a05ef88a112d437871b02627c9d02a56d0e858c/src/plume/islands.py) compile visibility and class bindings into Alpine. | An event listener alone is too late for exit. Integrate at the visibility write. Each element has exactly one visibility owner. |
| Posts and regions | [Plume.swap](https://github.com/lbliii/plume/blob/0a05ef88a112d437871b02627c9d02a56d0e858c/src/plume/runtime/plume.js#L32-L53) replaces a comment-delimited range synchronously. The host adds the base script for posts. | Preserve the synchronous return, cancellation and ordering. Do not require the post script on a gallery. |
| Live data | [The live client](https://github.com/lbliii/plume/blob/0a05ef88a112d437871b02627c9d02a56d0e858c/src/plume/static/plume-live.js) appends or replaces, trims, then emits `plume:live`. Resync can replace without that event. | Measure before mutation only when requested. Derive entrants after trimming. Resync and restore are quiet. |
| Furatena | Its [catalog utilities](https://github.com/lbliii/furatena/blob/700edb0d92d159f417dfb02deb5994bff6ef3cbb/src/furatena/catalog/browser_assets/js/fura-utils.js) already check reduced motion. The [theme](https://github.com/lbliii/furatena/blob/700edb0d92d159f417dfb02deb5994bff6ef3cbb/src/furatena/themes/furatena/assets/css/base/transitions.css) has its own content transitions. | Use the reader as a second consumer to verify stable navigation, anchors and search. Let its own theme map the tokens. |

**Browser evidence.** A headless Chrome probe loaded the three Plume scripts above against a small fixture. A toggle listener saw an already hidden panel. The old region existed before the swap and the new one after it, in the same call. Three synthetic appends left only the newest three rows before the final live event. A synthetic `htmx:afterSettle` on the list also emitted `plume:navigated`. The latter cannot identify user navigation by itself. The probe used a stub stream and synthetic settle event. Real network, history and host integration remain acceptance work.

## Ownership

* **Plume** owns the recipe names, tokens, build checks, CSS, browser coordination and adapters for its own mutations. Start in the existing package. A plain HTML page can use the same assets without a Python runtime.
* **Kida** keeps rendering ordinary attributes and typed component parameters. Use stable data keys from the caller. No new syntax, imports or animation clock.
* **Chirp** owns the decision to transition a navigation, the htmx bridge and asset delivery under the host’s content security policy. Existing apps keep their defaults. Plain Chirp apps can adopt the same HTML and assets separately.
* **Pounce** continues serving HTTP and streams. Never pace server events to match an animation. **Patitas and Rosettes** continue producing semantic content. Animate a figure or code region at its boundary and leave individual tokens alone.
* **Applications** choose the personality and where to spend motion. A reading surface stays quiet. A public exhibition can have a bespoke, reversible sequence. No shared component library, client framework or build chain is required.

## The author experience

Start with literal, composable `data-` attributes. They work inside a shared component and leave the island binding namespace alone. Defer a new file section until real scenes demonstrate a need for one.

```html
<!-- A fragment inside a page with an existing local "open" state and toggle -->
<button id="inspect" data-plume-pressed="open" aria-controls="inspector">Inspect</button>
<aside id="inspector" hidden data-plume-show="open" data-plume-motion="panel-end">
  <ul data-plume-group="cascade">
    <li data-plume-motion="rise">Dimensions</li>
    <li data-plume-motion="rise">Paper</li>
    <li data-plume-motion="rise">Edition</li>
  </ul>
</aside>

<!-- In a keyed list and on the matching detail page -->
<figure data-plume-share="print" data-plume-key="{{ print.id }}">…</figure>

<!-- A server-rendered feed, with a key on each direct child -->
<ol data-plume-group="reorder">
  {% for entry in entries %}
    <li data-plume-key="{{ entry.id }}" data-plume-motion="arrive">{{ entry.title }}</li>
  {% end %}
</ol>
```

The new attributes describe appearance only. Existing actions, links, forms and state still control behavior. On a disclosure, have the existing state owner synchronize `aria-expanded` with visibility. Provide an ordinary link or native disclosure for essential details without scripting. A public print key must be stable across both renders. A list index fails after a sort.

| Motion job | Proposed vocabulary | How it runs |
| --- | --- | --- |
| Hover, press, toggle, save | `lift`, `press`, `confirm` | CSS state selectors. Keep focus immediate. Confirm only on an acknowledged result. |
| Presence | `fade`, `rise`, `panel-start`, `panel-end`, `scale` | CSS for simple state changes. Use a reversible Web Animation for a mounted panel with an exit. Respect writing direction. |
| Groups | `cascade`, `reorder`, `arrive` | Stagger direct entrants once. Move surviving keyed items from their previous visual positions. Skip the rest. |
| Continuity | `share` with a key, or a slot fade | Match the selected pair during one eligible navigation. Keep other layout surfaces fixed. |
| Liveness | `pending`, `pulse`, `blink` | State-bound, finite cues with a readable label. Reserve blinking for a small caret, never a whole surface. |
| Editorial | `reveal`, scroll progress, scene | Optional viewport entry or scroll timeline. A static composition is the default when unavailable. |
| Direct manipulation | drag, scrub, snap, spring | An optional controller maps input to progress, hands velocity to a bounded settle and provides keyboard commands for the same result. |
| Custom art | SVG path, mask, depth, perspective, 3D canvas | A named, explicitly imported scene owns a separate layer. Supply a still frame and teardown. Keep text and controls in HTML. |

**Timing is a design choice.** Start with 100 ms for a press, 160 ms for a fade, 260 ms for a panel, 400 ms for a shared image. Decelerate entrances, accelerate departures, use a symmetric curve for continuity. Begin a cascade every 35 ms with at most 140 ms total delay. Show the rest together. Delays apply only to visuals. Never hide an active control behind a stagger.

Expose these as CSS custom properties such as `--plume-duration-panel`, `--plume-ease-enter` and `--plume-distance-rise`. Resolve them on the affected element so a component can override the theme. Cache per run, with bounded values and fallback defaults. Use a wrapper for layout translation and an inner element for artistic rotation, scale, skew or perspective. Never overwrite the author’s base transform. Separate layers cost something, so create them only where effects collide.

## One update, one owner

1. **Classify at the source.** The adapter knows whether this is navigation, visibility, a region, a live change, initial render or restore. Resolve the nearest declared scope. An explicit subtree opt-out, reduced motion or a suspended document wins. Default to the ordinary update.
2. **Prepare only what can move.** For a small keyed group read old visible rectangles in one batch. For a panel sample the current progress. For a route let the existing navigation owner capture. Do no work on unmarked nodes.
3. **Apply the real update once.** A prevented swap stays prevented. Data, focus, selection, history, scroll, validation and announcements follow their existing owners. Never replay an update if visual setup fails after commit.
4. **Animate the difference.** Measure the new positions in one pass. Translate surviving rows back by the delta and animate to zero. Enter only new keys. A parent transition suppresses automatic child entrances unless it explicitly schedules them. A live change inside a captured slot commits quietly.
5. **Cancel safely.** Track the current run per element and channel in a weak map. Reverse a compatible run or sample and retarget. Ignore stale finish callbacks using a generation number. Release styles, names, observers, captures and handles on completion, cancellation, teardown, page hide and preference changes. Never await visual completion to release a request.

### The hard cases

**Blade exits.** The local visibility writer asks a synchronous presenter to handle marked nodes, falling back to its current `hidden` write when unavailable. Opening clears `hidden` and `inert` immediately. Closing returns focus if it was inside, marks the panel inert and updates the trigger immediately. Only the current close may set `hidden` on finish. A reversal cancels that cleanup. Keep a closing push panel out of the resolved layout using a dedicated presentation layer. Use immediate removal for sensitive changes. For Alpine use a generated, checked transition binding owned by Alpine or a class-driven presentation, never a second visibility writer. Leave unsupported island exits instantaneous until that adapter passes the same tests.

**Replacement and deletion.** Preserve `Plume.swap` as a synchronous boolean. Use a private before/after hook inside its accepted mutation path, after the cancelable event. Support entry and surviving-key movement first. A destroyed arbitrary subtree has no general safe exit. For an authored delete, animate the retained shell or a neutral, inert decoration with fixed lifetime. Otherwise remove immediately. Never clone forms, IDs, live regions, private text or event handlers to simulate an exit.

**Routes.** Add an opt-in scoped mode to the Plume host. In that mode disable Chirp’s global transition injection, replace the unconditional wrapper swap modifier and slot names, and explicitly enable the transition only for a verified boosted route link targeting the shared slot. Let htmx perform that transition once. Test inherited attributes on nested forms. Keep unrelated swaps explicitly outside it. Suppress root animation and name just the changing box and, optionally, the single selected public object. Clear names on cancellation and navigation errors. If the installed bridge cannot reliably scope the swap, use a normal swap. Full loads use a separate CSS opt-in on both documents. No capture across identity, tenant or access changes. A CSS animation override alone cannot prevent snapshot capture.

**Live and restore.** On append, record surviving direct children after trim. Preserve stream order and every accepted mutation. Collapse visual feedback to at most one per frame and skip movement during bursts, resync, history restoration and initial mount. Avoid scrolling a reader to new items. Keep a visible count or “new replies” control when appropriate. Tie any pause for live content to the product’s update policy.

**Beyond presets.** Register a trusted module in the asset manifest by a literal scene name. Give it the root, previous and current state, motion preference, cancellation signal and a scoped animation helper. Compose parallel tracks and relative offsets on one timeline. Interactive tracks may seek or reverse. Require a deterministic end state and dispose callback. The module never owns navigation or the mutation. Use CSS for states, [Web Animations for playback control](https://developer.mozilla.org/en-US/docs/Web/API/Animation/reverse), [View Transitions for matched navigation](https://developer.mozilla.org/en-US/docs/Web/API/View_Transition_API/Using) and [scroll timelines](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Scroll-driven_animations) where supported. A specialist engine can live inside one optional scene after measuring its cost.

## Shipping criteria

* **Check the authoring surface.** Extend `plume check` and rendered-route validation. Flag unknown names, conflicting owners, duplicates in one key scope, missing stable keys, invalid timing and unregistered scenes. Validate dynamic keys at runtime too. A collision skips the match. Use opaque scoped identifiers. Never evaluate strings, interpolate untrusted CSS or resolve script URLs from page data.
* **Preserve the plain page.** No added bytes on unmarked routes as a build goal. Include required assets on the initial document for any reachable boosted destination, or pre-load before activation with a quiet fallback. Include them in static export and desktop bundles. Use same-origin versioned assets, host nonce rules and delivery analysis. No post runtime assumption. Make motion opt-in and removable in one config change.
* **Design the still state.** Ship content visible. Honor reduced motion in CSS and JavaScript, including changes mid-run. Skip spatial movement, staggering, loops, animated scrolling and capture. Retain labels, progress and focus. Offer pause or stop for persistent nonessential motion and controls for auto-updating content where applicable. Avoid flashing. See [interaction motion](https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html) and [moving or updating content](https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide.html).
* **Measure on devices.** Proposed starting budgets are 4 KiB gzip for the common controller and 2 KiB for default CSS, excluding optional features reported separately. Limit initial geometry work to 24 visible keyed elements and skip it on larger changes. Prefer [transform and opacity](https://web.dev/articles/animations-guide). Compare against motion disabled on a midrange phone. Inspect missed frames, long tasks, input latency, layout shift, animation cleanup and snapshot memory. Profile normal motion separately because Plume’s current browser benchmark requests reduced motion.

## Delivery order and proof

| Milestone | Demonstrate | Stop if |
| --- | --- | --- |
| 1 · Local | A real `.plume` inspector with fade, logical slide, stagger, immediate reduced mode and a static fallback. Repeatedly reverse it with keyboard and pointer. | Focus disappears, closing intercepts input, content flashes on mount or a stale completion hides an open blade. |
| 2 · Updates | Exercise post success and validation, cancel a swap, sort a keyed list and stream into it while typing. Include replacements, trimming, resync and an unmarked page. | Any stale data, repeated entrance, moved caret, lost draft, duplicate announcement or extra motion payload on an unrelated page. |
| 3 · Navigation | Run the gallery both boosted and exported. Try nested routes, Back, interrupted navigation, duplicate keys, document mode, a disabled API, offline desktop and reduced motion. | A shell flickers, more than one transition starts, a private view is captured, or scroll and history diverge from plain navigation. |
| 4 · Art direction | Build one scroll-linked illustration and one gesture-driven scene. Compare the reader, gallery and application on Chromium, WebKit and Firefox, narrow and wide, with touch and keyboard. | A scene is necessary to read, navigate or recover, or it imposes a library on ordinary pages. |

Record the start, interruption and end of each acceptance scene. Assert DOM and focus immediately and again after cancellation. Review recordings at normal speed before tuning curves in slow motion. Promote a custom scene into a shared recipe only after two independent products need the same behavior.
