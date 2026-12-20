# Give a button local state

A visitor wants to hide the elevation profile while reading a journal
entry. You already sent the elevation with the page. The browser can
show or hide it without asking the server for another copy.

Save this as `profile.plume`.

```toml
@plume 1
title = "Profile"

@data
[expanded]
type = "bool"
value = false
state = true

@layout
<button id="profile" type="button" aria-pressed="false" data-plume-pressed="expanded">Show profile</button>
<p hidden data-plume-show="expanded">Elevation 3240 m</p>

@interactions
[flip]
on = "click"
element = "profile"
do = "toggle"
state = "expanded"
```

```sh
plume check profile.plume
plume render profile.plume --document > profile.html
```

Open `profile.html` and press **Show profile** twice. The first click
reveals the elevation and sets `aria-pressed` to true. The second restores
the initial state. The interaction changes one boolean. Two bindings
read it, so the button and the profile stay in sync.

## Choose the binding

| Attribute | What changes |
|---|---|
| `data-plume-show` | A boolean controls whether the element is hidden. |
| `data-plume-pressed` | A boolean updates `aria-pressed` on a toggle button. |
| `data-plume-expanded` | A boolean updates `aria-expanded` on a disclosure control. |
| `data-plume-text` | A scalar replaces the element's children with plain text. Put icons and other markup outside it. |

For a caption, declare `caption` as string state and bind it to an output
element with `data-plume-text="caption"`. Use `do = "set"`, `state = "caption"`
and `to = "Saved"`. The runtime writes `textContent`. A local label alone
cannot confirm that a server saved the record.

## When the control doesn't respond

* Check for BNG-422. An effect without a binding in the same template
  stays inactive. Use literal IDs and avoid repeating them in a loop.
* Check the surrounding document. A full render includes an inline
  runtime. A partial response relies on the host document to supply it.
  Check the browser's script policy if the markup looks right.
* Local click and submit handlers prevent the default action. Keep
  navigation and server submissions on their own controls.

## How long does the value last?

Each mounted page or layout has its own state. Replacing that root or
reloading resets it. Keep draft inputs outside a region that a live
message replaces. Use [`@keep`](design/state-across-navigation.md) for a
field draft and a host handler for a lasting edit. Anything you put in
local state is visible to the browser.

For a panel that can reverse direction halfway through closing, see
[motion](motion.md). For reconnects, stale streams and the history of up
to 64 stopped streams, see [live subscriptions](design/live-data-subscriptions.md).
