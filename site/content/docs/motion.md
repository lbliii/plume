---
title: "Reverse a panel transition with Plume Motion Studio"
description: "Wire a disclosure button to a panel, reverse it midway through opening and check the result with reduced motion enabled."
weight: 95
nav_title: "Motion Studio"
---

The most revealing moment in a transition is often the second click. If a reader opens a panel by mistake and closes it immediately, does the panel jump, finish opening, or turn around where it is?

[Open Motion Studio](https://lbliii.github.io/plume/motion.html) to try reversing a scene in the browser. You can also build a small example with the elevation profile.

## Give a disclosure motion

Start with [the profile button](/docs/interactions/#try-a-toggle). Keep its data and click handler. Replace only the contents of `@layout` with the following markup.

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

Run `plume render --document profile.plume > profile.html` again and open the result. Press the button twice in quick succession. The panel reverses from its current position. The button’s `aria-expanded` state follows your decision immediately, even while the panel is moving.

Turn on reduced motion in your system settings and repeat the exercise. You can still read both elevations. The slide and stagger disappear. For an island using `plume-show`, leave visibility to Alpine and apply the motion recipe to that element.

## Try a larger scene

In the studio, choose **Strata**, **Atelier** or **Orbit 50**. Pause halfway, reverse the playhead and watch which objects move together. [Shared layouts](https://github.com/lbliii/plume/blob/master/docs/motion.md#automatic-shared-layouts) track a keyed object between positions. [Nested clips](https://github.com/lbliii/plume/blob/master/docs/motion.md#compose-clips) let several effects follow the same playhead.

To inspect the source locally, run these commands from a trusted Plume checkout with [Chirp installed](/docs/hosting/). Stop each server with Ctrl+C before starting the next one.

```sh
plume check --strict examples/motion
plume serve examples/motion
plume serve examples/choreography
plume render --document examples/motion-study/page.plume > bloom.html
```

Open `bloom.html` directly and try dragging the illustration, then use the keyboard controls. The [motion guide](https://github.com/lbliii/plume/blob/master/docs/motion.md) explains the available recipes and includes [a two-track scene](https://github.com/lbliii/plume/blob/master/docs/motion.md#choreograph-a-scene).
