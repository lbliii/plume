# State across navigation (@keep)

Status: draft, implemented on branch `plume/state-across-navigation`. Gap 7 of 8.

## Problem

A Plume route tree navigates by partial swaps: a click under a layout replaces only that
layout's slot. Anything inside the slot is rebuilt from server HTML on every click. In
the Sunwell prototype, half a message typed into the chat composer is gone the moment
you open the inspector or another chat. The same goes for a filter you typed, a half-filled
form, or a playing media element.

This spec gives Plume one general mechanism for state that survives partial navigation.
It has two parts:

* **kept fields**: what the user typed into a control is saved per tab and put back
  when the control is on screen again, on this page or a later one;
* **kept elements**: a live element is carried out of the swap and dropped into the
  new page, so its DOM state (a playing audio, focus, scroll inside it, an attached
  widget) is never rebuilt.

## 1. Interface

A new last section, `@keep`, after `@interactions`. Each entry is a TOML table
named by a lower_snake_case keep name.

```
@keep
[draft]                 # app-wide name of this saved value
field = "composer"      # id of an input, textarea, select, or a form (all its named controls)
by = ["chat"]           # route parameters that split the value; default: every {param} folder above the file
clear = "submit"        # "submit" (default) or "never"
version = 1             # bump when the field's shape changes; older saved values are dropped
max_age = "7d"          # optional: "30m", "12h", "7d"; older values are dropped

[player]
element = "player"      # id of any element; carried live across swaps
```

Rules:

* Exactly one of `field` or `element`.
* `by`, `clear`, `version`, `max_age` go only with `field`.
* The id must be written out in the layout (`id="composer"`), the same rule
  `@interactions` uses. Computed ids are invisible to the check.
* A field must be an input, textarea, select or form. Password, file and hidden inputs
  are refused at check time, and the runtime also skips them, plus inputs whose
  autocomplete is a card number, a one-time code or a password.
* **Keep names are app-wide.** Two files that declare `[draft]` share one saved value.
  That is how the chat page and its inspector sub-page share one composer draft. Every
  file that uses a name must declare it the same way (kind, by, clear, version, max_age),
  or the tree check fails.

The chat sample (`examples/routes/chat`) keeps one draft per conversation and the
new-message form.

## 2. Compile behavior

Plume compiles a keep into attributes on the matching start tag of the rendered HTML,
for full pages, partial swaps and out-of-band nav blocks alike.

| Keep | Emitted on the element |
|---|---|
| field | `data-plume-keep="<storage key>" data-plume-keep-v="1" data-plume-keep-clear="submit"` and, with max_age, `data-plume-keep-age="<seconds>"` |
| element | `hx-preserve="true" data-plume-keep-element="<name>"` |

The server writes the **whole storage key** into the page:

```
plume:keep:1:<namespace>:<keep name>:<param>=<value>&...
```

so the browser never needs to know routes, parameters or tenants. Every component is
percent-encoded.

A full document carries a small inline runtime (`src/plume/keep.js`, about 170
lines, no dependencies) when any file in the tree keeps a field. Partial swaps never
resend it. Static builds (`plume build`) include it too; with no htmx it still
restores drafts across ordinary full page loads.

**What a swap preserves.**

* Kept elements: htmx's own `hx-preserve` (present in htmx 2 and 4) moves the live
  node out before the swap and puts it in place of the new node with the same id.
  Plume only adds the attribute to both sides; it does not patch htmx.
* Kept fields: the runtime listens for input and change at the document, saves the
  control's value to sessionStorage, and watches the document with a MutationObserver.
  When a kept control appears (swap, history restore, full load) and it has a saved
  value, the value goes back in and an `input` event fires, so Alpine models and
  other listeners see it.

**Where state is stored.** sessionStorage, one entry per key:
`{v: version, b: server default when the draft began, x: value, t: saved at}`. A form
stores a map of control name to value. Kept elements are never stored; they live only in
the DOM.

## 3. Lifetime and scope

* **Per tab.** sessionStorage belongs to one tab. A draft survives partial swaps, back
  and forward, reloads and full loads in that tab (including the full load when you
  leave a layout), and is gone when the tab closes. A second tab starts empty. Kept
  elements survive partial swaps only.
* **Per route subtree.** `by` defaults to every `{param}` folder at or above the
  declaring file, so a keep under `chats/{chat}/` gets one value per chat.
  `by = []` shares one value everywhere the name is used. `by` may only name
  parameters of the declaring file's folder (check error otherwise).
* **Per tenant.** `route_app(dir, state_namespace=fn)` and
  `PlumeRoutes(dir, state_namespace=fn)` take `fn(request) -> str`, and its result
  becomes the namespace part of every key. Tenants on different subdomains are already
  separated by the browser's per-origin storage. Tenants in a path parameter are split by
  `by`. A namespace should include the signed-in user, so a shared tab never shows
  one person's draft to the next. `RouteTree.render(..., namespace=...)` is the
  lower-level form.
* **Bounded.** At most 100 kept entries per origin (oldest dropped first) and 64 KB
  per entry (bigger values are not saved). A quota error triggers one pruning pass, then
  gives up quietly.

## 4. Failure modes

| Situation | Behavior |
|---|---|
| **Stale state: server value changed.** The draft began from a server default (for example an edit form's current text), and the server now renders a different default. | The saved entry remembers the default it started from (`b`). If the current default differs, the saved value is dropped, not restored over newer data. A `plume:keep:dropped` event fires. |
| **Stale state: too old.** | With `max_age`, older entries are dropped on restore. |
| **Schema change.** The author changes the field (a select loses an option, a form gains or loses a control, a checkbox becomes a text input). | Bump `version` to drop every old value. Without a bump, the runtime still refuses values that don't fit: an unknown select option, a different set of form controls, or the wrong value type. Those are dropped, never half-applied. |
| **Kept field missing on the new page.** | Nothing happens. The value stays in storage and comes back when a page with that keep name and key shows the control again. That is the point: chat A's draft waits while you read chat B. |
| **Kept element missing on the new page.** | htmx can only carry an element into a page that has a slot for it (same id, also marked). Otherwise the element is discarded with the old content. Declare it in a layout above every page that needs it, or in each page that should carry it. To keep its contents as well, keep a field inside it too. |
| **Same element kept twice in one route's chain** | Check error (BNG-525). |
| **Same name, different meaning** | Check error (BNG-526). |
| **The user clears the field** | Back to the server default means the entry is deleted. |
| **Submit** | With `clear = "submit"`, submitting the enclosing form parks the saved value under `<key>#sent` and removes the live entry. An htmx error event (htmx 2 or 4 names) on that form, or `Plume.keep.unsend(form)` from the forms runtime, puts it back. |
| **No sessionStorage** (private modes, disabled storage) | Fields simply aren't kept; nothing throws. |
| **Secrets** | Password, file and hidden inputs, and card or one-time-code autocomplete fields, are never written. |
| **JavaScript off, or a static build with no htmx** | Pages work as before; drafts survive only full loads (runtime present) or not at all (no script). |

## 5. Boundary with the other gaps

* **Forms (`plume/form-submissions`)** owns the shared browser runtime. `keep.js`
  is self-contained and installs `window.Plume.keep`. When the forms runtime lands, keep
  folds into it as one module under that same name. The forms runtime should call
  `Plume.keep.unsend(form)` when a post fails, and needs nothing else from keep.
  Keep clears on the DOM `submit` event, so it works whether forms post through htmx
  or natively.
* **Alpine islands (`plume/alpine-islands`)** owns declared island state and its
  Chirp plugin for keeping state across a full reload. Islands should **reuse this
  mechanism, not copy it**:
  * To carry a live island across swaps, the island compiler marks the root with a
    kept element (`hx-preserve`), or the author writes `[x] element = "island-id"`.
  * To save island state, build keys with `plume.keep.storage_key(namespace, name, values)`
    and attributes with `plume.keep.keep_attributes`, and read and write in the browser
    with `Plume.keep.get(key)` / `Plume.keep.put(key, entry)` / `Plume.keep.remove(key)`.
    Same entry shape, same version and age rules, same 100-entry bound.
  * The islands Chirp plugin's server-side storage across a full reload is a second
    storage tier behind the same keys. Keep owns the key format and the per-tab tier.
* **Partial refresh and nested layouts** change what gets swapped, not how state
  survives a swap. Because kept fields restore on *any* insertion (MutationObserver),
  new swap targets and out-of-band regions get keep for free. Kept elements work on any
  swap htmx performs with `hx-preserve` semantics.

## 6. Test plan

Implemented (`tests/test_keep.py`, `tests/test_keep_browser.py`):

* Parsing: every key, both kinds, age units, defaults.
* Checks: each new error code (BNG-601 to 614 in the file, BNG-524 to 526 in the tree),
  section order, and a clean file with no diagnostics.
* Compile: attribute injection hits the first matching tag once, keys split by namespace,
  name and parameter values, keys are escaped, partial swaps carry attributes without the
  runtime, the runtime is left out when nothing keeps a field, and sibling pages share a
  name.
* The chat sample passes `plume check` and renders one key per conversation.
* Browser (Chromium through Playwright, Chirp with bundled htmx 4, real partial swaps):
  a draft in chat one survives a swap to chat two, which has its own empty draft. The
  kept element is the same live node after the swap. Chat one's draft comes back on
  return, on the sibling info page, and after a reload. A version bump drops the stale
  value. Submit parks the value and unsend restores it. Clearing the field forgets it.
  No page errors.

Still to add:

* An htmx error event during a real failing boosted post (needs the forms runtime's POST
  handling in a sample).
* A changed server default (edit form) dropping the draft, in the browser.
* The 100-entry cap and the quota path, in the browser.
* A kept element inside an out-of-band nav block (htmx 4's out-of-band path is untested).
* Running the Sunwell prototype's composer with `@keep` (the prototype's textarea needs
  an id; left for the Sunwell V2 work, which owns that folder).

## 7. Decisions to confirm

1. Kept values live in the tab's sessionStorage, not localStorage, so a draft disappears when the tab closes.
2. Keep names are app-wide, so any two pages that declare the same name share one value.
3. A kept field is split by every route parameter above it unless the author says otherwise.
4. A saved draft is thrown away if the server's starting value for that field changed since the draft began.
5. Submitting a form clears its draft right away, and a failed post brings it back.
6. The runtime is inline in the page for now and folds into the forms runtime later.
