---
title: Local interactions
description: Use one boolean to control an elevation profile and the state a screen reader announces.
weight: 40
---

Open the entry in [Field notes](https://lbliii.github.io/plume/fieldnotes.zip) and press the elevation button. The reading is already in the document. The browser only needs to remember whether you want to see it.

## Try a toggle

Save this smaller example as `profile.plume`. Notice the two names. The button’s ID, `profile`, identifies the control you press. The field name, `expanded`, identifies the value that changes.

```text
@plume 1
title = "Profile"

@data
[expanded]
type = "bool"
value = false
state = true

@layout
<button id="profile" type="button" aria-pressed="false"
        data-plume-pressed="expanded">Elevation profile</button>
<p hidden data-plume-show="expanded">Elevation 3240 m</p>

@interactions
[flip]
on = "click"
element = "profile"
do = "toggle"
state = "expanded"
```

```sh
plume check --strict profile.plume
plume render --document profile.plume > profile.html
```

Open `profile.html` in your browser. The paragraph starts hidden because the initial value of `expanded` is `false`. Press **Elevation profile** once. The click runs `flip`, which toggles the value. Both elements that use the value respond.

| After the click | What to inspect |
| --- | --- |
| The reading appears. | `data-plume-show` removes `hidden` from the paragraph. |
| The button reports that it’s pressed. | `data-plume-pressed` sets `aria-pressed` to `true`. |

Press the button again, or focus it with Tab and press Space. The paragraph disappears and the button returns to its initial state. Reloading the document also resets the example.

## Choose a binding

Use `data-plume-show` for visibility and `data-plume-pressed` for a toggle button. A button that opens a panel can use [`data-plume-expanded` with `aria-controls`](/docs/motion/#give-a-disclosure-motion) to describe that relationship.

For a message like “Saved”, declare a string state and set it with `do = "set"` and `to = "Saved"`. Put `data-plume-text` on a dedicated output element. The binding replaces the element’s children with plain text, so any icons or nested markup inside it will disappear.

## If nothing happens

If the checker reports `BNG-422`, look for a spelling mismatch between the state and the binding in the same template. If the check succeeds, make sure you opened the document generated with `--document`. Check the browser console to see whether the site’s script policy blocked the inline runtime.

Use `@keep` if a field needs to survive partial navigation. To save a change for someone’s next session, [submit a form to the host](/docs/hosting/).
