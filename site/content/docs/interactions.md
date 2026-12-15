---
title: Local interactions
description: Toggle a profile with a typed boolean and keep the accessible state in sync.
weight: 40
---

A button that shows extra detail can run entirely in the browser. Plume 0.3 connects a declared action to literal attributes in the layout.

## Try a toggle

Save this as `profile.plume`.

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

Open the document and press **Elevation profile**. The paragraph appears and `aria-pressed` becomes true. Press again to hide it. Reloading resets the value.

## Choose a binding

| Attribute | Value | Result |
| --- | --- | --- |
| `data-plume-show` | Boolean | Changes the hidden state |
| `data-plume-pressed` | Boolean | Updates the pressed state |
| `data-plume-text` | Text | Replaces the element’s children with text |

For text, declare a string state and set it with `do = "set"` and `to = "Saved"`. Use a dedicated output element. Text bindings never evaluate markup.

## If nothing happens

Check for BNG-422. A local action needs a matching binding in the same template. Render a complete document and check whether your script policy permits the inline runtime.

Use `@keep` to retain a field through partial navigation. For changes that must survive a new session, [submit a form to the host](/docs/hosting/).
