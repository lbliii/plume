# Local state in 0.2

Use a declared state value and a literal binding for interface changes that stay in the current page. This example also works as a standalone document.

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

For text, put `data-plume-text="caption"` on a dedicated output element and declare a state named `caption`. Set it using `do = "set"`, `state = "caption"` and a typed literal such as `to = "Saved"`. The runtime writes textContent. It never evaluates state as markup or runs a template in the browser. Write the initial display in HTML as a fallback. Text binding replaces the element's children.

Use `data-plume-show` to control hidden and `data-plume-pressed` for aria-pressed. Both require a boolean. A local action without a binding in the same template emits BNG-422 and stays inactive. Local click and submit handlers prevent the corresponding default action. Keep navigation and server submissions separate. Use simple literal attributes in the layout, outside loops that duplicate element IDs.

The full document supplies an inline runtime. A strict inline script policy must permit that runtime. A partial response relies on the host document. Each mounted page or layout gets its own state. Replacing the root or reloading resets it. Use @keep for field drafts and a host handler to persist changes. Never put private data in state.

Live subscriptions remain server-driven. A failed snapshot refresh retries from the host manifest and a stale stream cannot update the current view. Retained history covers up to 64 previously stopped streams. Keep draft inputs outside the elements replaced by a live update. A shared editing model with conflict resolution still belongs to the host.

The [0.3 motion preview](motion.md) adds a boolean `data-plume-expanded` binding for disclosures and optional presence transitions.
