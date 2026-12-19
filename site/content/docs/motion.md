---
title: Motion Studio
description: Try reversible transitions and explore the source that drives each scene.
weight: 95
---

[Open Motion Studio](https://lbliii.github.io/plume/motion.html) to try a print inspector, an editorial spread or an optical bench. Play, pause and reverse the timeline, then look at the markup. These examples run in the browser; they do not require Chirp.

## Give a disclosure motion

Plume Motion works with [local bindings](/docs/interactions/) and plain HTML. Use the same boolean for the button and the panel. Replace the layout in the profile example with this markup.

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
