# What happens when a reader turns back mid-animation?

A reader opens a magazine, stops halfway and pulls back. If the picture
and headline each have their own timer, the headline can keep arriving
while the picture retreats. A timeline gives them a common position.
Dragging backward changes that position for both.

Try the [magazine examples](../../examples/choreography). Watch the
headline as you reverse direction. The diagram follows that input from
the rendered page to the animation.

```text
       Kida renders ordinary HTML with named parts
                             │
   button    drag     scroll     keyboard     local state
       └──────┴─────────┴──────┬────┴───────────┘
                     destination or seek
                              │
                  one playhead from 0 to 1
                              │
  cover     ██████            │   0 → .34
  artwork   ████████████████  │   0 → .85
  heading           ████████  │ .44 → .80
  paragraphs           ████   │ .55 → .82
                         ████ │ .64 → .91
                           ████ .73 → 1.0
```

## Contract

* A `data-plume-timeline` root owns named `data-plume-track` descendants.
  Plume checks literal names. Trusted JavaScript declares keyframes and the
  schedule. The controller resolves only descendants of that root and skips
  nested timelines. No expression evaluator or script loading from markup.
* Each track has a normalized start and end. Stagger offsets successive
  matches. A track holds its first frame before its interval and its last
  frame afterwards. All effects use the same sampled time. Separate tracks
  on one element may control distinct properties.
* One clock supports play, pause, reverse, rate, direct seeks and a spring
  to an arbitrary stop. A newer command takes over from the visible instant.
  A spring can overshoot an intermediate stop within the timeline bounds.
  Programmatic updates and user gestures use the same public controls.
* The application owns content, focus, hit testing, history and data. A seek
  can cross a threshold repeatedly. Never send requests from a frame callback.
  Move focus before making a region inert. A feed update or reorder must
  not reset the playhead. Give independent effects separate elements.
* Reduced motion settles playback immediately. Controls remain usable and
  direct manipulation can select a still frame. A hidden page must not run
  a background clock. Removing the root cancels its effects and listeners.
* Layout changes inside a mounted root can share a playhead. Between documents
  or htmx slots, the existing navigation adapter still owns the swap. A new
  root gets a new clock. Nothing holds a request open waiting for an animation.

[Shared layout and clip composition](layout-and-timelines.md) extends this contract with named stops, sequences and overlapping clips.

## Acceptance scenes

| Experience | Interaction | What must remain continuous |
| --- | --- | --- |
| Strata, an editorial magazine | Open the cover into a split article and reverse during text entry | One landscape changes its crop while the masthead leaves and the article arrives in order. |
| Atelier, a creative workspace | Resize the layer rail, rearrange layers, open the inspector and its color drawer, receive simulated live updates | The drawing follows the selected layer and keeps edits while tools move. |
| Orbit 50, a product story | Scroll through an optical assembly, drag the lens and release to a spring stop | Each element keeps its place in the stack. Text and diagram describe the same stage. |

## Verification

Compare whole scenes at equivalent progress after forward and reverse travel,
interruption and random seeking. Sample geometry and opacity for all tracks,
then compare screenshots against a fresh traversal in the same browser. Check
actual controls, keyboard interaction, resize, preference changes, teardown and
re-insertion. Use deterministic sampling for correctness. Frame timing depends
on the host and stays a separate diagnostic.

The implementation lives in Plume. Kida expands markup, Chirp serves assets
and htmx owns partial navigation. Alpine can issue timeline commands from its
own state. No companion UI framework or upstream patch is required.
