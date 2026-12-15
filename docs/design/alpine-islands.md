# Interactive islands

The Plume 0.3 preview uses Chirp’s [companion extension](https://github.com/lbliii/chirp/pull/1146).
Install a Chirp checkout containing `chirp.ext.alpine_islands` for hosted
interactions. The base reader can check declarations without Chirp.
The host loads island definitions before Alpine’s deferred DOM scan.
Standalone rendering and static export do not supply the host runtime.

## 1. What an island is

An island is a small interactive section of a server-rendered Plume page: a menu that opens, a counter, a text box with undo, a seek bar. It is **declared as data**: typed state, handlers from a closed list, hard limits. The author writes no JavaScript and no Alpine. Plume checks the declaration against the layout, rewrites `plume-*` attributes into Alpine attributes that only name generated properties, and hands each island to Chirp as JSON. Chirp serves one generic runtime for the whole app.

Existing templates without declarations keep their current behavior. In a file that declares islands, use only generated bindings.

## 2. Interface

### 2.1 The `@islands` section

A new optional TOML section after `@interactions` (with `@keep` from state-across-navigation the final order is `@plume, @data, @layout, @interactions, @islands, @live, @keep`).

```toml
@islands
[sketch]                                   # name: lower_snake_case, unique across the app
root = "sketch-pad"                        # id of the island's one root element
state = { text = "str(200)", count = "int(0..5)", open = "bool" }
init = { open = false }                    # optional start values; default "", lower bound, false
seed = { text = "note.body" }              # optional: start from a declared @data value
history = { of = "text", depth = 20 }      # optional undo stack on one field
keep = "tab"                               # "none" (default) or "tab": survive reload, Back, re-entry
reseed = false                             # allow living inside a block a post interaction replaces

[[sketch.on]]
event = "input"
element = "note"
do = "set"
field = "text"
from = "value"

[[sketch.on]]
event = "click"
element = "undo-btn"
do = "undo"
```

### 2.2 Allowed features (closed lists)

| Kind | Allowed |
|---|---|
| State types | `"str(N)"` (N from 1 to 2000, required), `"int(lo..hi)"`, `"float(lo..hi)"` (bounds optional, required for increment), `"bool"` |
| Events | click, input, change, keydown (with `key` = Enter, Escape, Tab, Space, ArrowUp, ArrowDown, ArrowLeft, ArrowRight, Backspace, Delete), pointermove, pointerenter, pointerleave |
| Actions | `set` (`to` a literal that fits, or `from` value / checked / offsetX / offsetY, or `fields = { x = "offsetX", y = "offsetY" }`), `toggle` (bool), `increment` (bounded number, `by` any number, clamps), `undo`, `redo` (need `history`), `reset` |
| Bindings in the layout | `plume-island="name"` on the root; `plume-text`, `plume-show`, `plume-hide`, `plume-value`, `plume-checked`, `plume-disabled`, `plume-class-<css-class>` |
| Binding values | a declared state name, `!name`, or the built-ins `can_undo` / `can_redo`. Nothing else. |

### 2.3 Hard limits

| Limit | Value | Code |
|---|---|---|
| State fields per island | 8 | BNG-720 |
| Handlers per island | 8 | BNG-725 |
| Elements inside an island root | 80 | BNG-740 |
| Islands per file | 4 | BNG-744 |
| Islands per app | 16 (Chirp's own ceiling: 64) | BNG-746 |
| String length | 2000 | BNG-721 |
| History depth | 50 | BNG-724 |
| Kept state per island | 2 KB serialized | runtime |
| Generated script | 96 KB | Chirp raises at mount |
| Nesting | none | BNG-741 |
| Loops inside an island | none (they make size unbounded) | BNG-742 |

## 3. Compile behaviour

1. **Parse.** `plume.islands.parse_islands` turns the TOML into frozen `Island` and `Handler` objects on `PlumeDocument.islands`. Shape errors are BNG-701 to BNG-706.
2. **Raw Alpine ban (files with islands).** Any author attribute starting with `x-`, `@` or `:` is BNG-731. In a file that declares islands, an inline executable `<script>` is BNG-732 (JSON script types are allowed).
3. **Element tree.** The layout is parsed with Kida tags masked to same-length filler, so offsets and line numbers match the source. Each element knows its ancestors.
4. **Checks per island:** root exists (BNG-712) and carries `plume-island` with the same name (BNG-713); stray `plume-island` names (BNG-714); state names and types (BNG-720, BNG-721); init fits (BNG-722); seed names a scalar `@data` value or record field (BNG-723); history (BNG-724); handler count, events, keys, element inside the island, event fits the element, action arguments (BNG-725 to BNG-729); bindings only inside an island (BNG-733), only known bindings (BNG-734), only declared state (BNG-735, with "did you mean"); size, nesting, loops (BNG-740 to BNG-742); an island inside a block that a `post` interaction replaces needs `reseed = true` (BNG-743).
5. **App-wide (route trees):** names unique across all files (BNG-745), count (BNG-746).
6. **Rewrite.** Only when the file is clean. `plume-*` attributes are removed and replaced, inside the same start tag and on the same line:
   * root: `x-data="plume_<name>" data-plume-island="<name>"`, plus `data-plume-seed-<field>="{{ <data path> }}"` for seeded fields (rendered and escaped by Kida);
   * handlers: `x-on:<event>[.<key>]="h<n>"` on the handler element;
   * `plume-text="f"` to `x-text="f"`; `plume-show` / `plume-hide` to `x-show`; `plume-value / checked / disabled` to `x-bind:<attr>`; `!f` and class bindings become generated getters `g<n>`.
   * Every generated Alpine attribute value is a bare generated name, so the CSP build of Alpine (`alpine_csp=True`) runs it, and there is nothing to inject into.
   * A `plume-show` whose start value is false (not seeded, not kept) gets `style="display: none"` server-side, so the first paint is right without Alpine.
7. **Output.** The rewritten layout is compiled by Kida as usual. `Analysis.islands` / `Page.islands` / `RouteTree.islands()` give each island's JSON config: fields, init, handlers, getters, history, keep, key scope (`"app"` for layout islands, which live for the visit; `"path"` for page islands, which live for one URL), seeded fields and a version hash of the declaration.

## 4. How Alpine is loaded

Chirp stays the only Alpine injector. `route_app` turns on `AppConfig(alpine=True)` when the route tree declares any island, and `PlumeRoutes` mounts `AlpineIslands` with the tree's islands. Chirp injects Alpine (CDN, or the pinned bundle with `managed_assets="bundle"` for desktop) plus one `<script src="/_chirp/alpine-islands.js?v=<hash>" data-chirp="alpine-islands">` tag, nonced when CSP nonces are on. The islands script is same-origin, content-hashed and needs neither `unsafe-inline` nor `unsafe-eval`.

Registration works whatever the script order: declarations queue until `alpine:init`; if Alpine already started, they register with `Alpine.data` and start any island roots Alpine skipped.

## 5. The Chirp plugin

```python
from chirp.ext.alpine_islands import AlpineIslands, IslandSpec, IslandSpecError, validate_spec, LIMITS

islands = AlpineIslands([IslandSpec("counter", config, source="page.plume")],
                        path="/_chirp/alpine-islands.js", persist_max_bytes=2048, offline_after_ms=4000)
islands.add(IslandSpec(...))      # raises IslandSpecError; a bad spec registers nothing
app.mount("/", islands)           # serve the script, inject the tag, add the contract check
```

* `validate_spec` re-checks every declaration against the same closed vocabulary and limits, so Chirp never trusts its caller.
* The served script is the generic runtime plus `ChirpIslands.define(<json>)`. No per-island code.
* Script route: `ETag` from the content hash, `304` on `If-None-Match`.
* Contract check (`chirp check`): islands registered while Alpine is off is an ERROR; any spec outside the vocabulary is an ERROR.

### 5.1 Keeping state across a full reload

With `keep = "tab"` the runtime saves the island's fields (debounced on change, and on `pagehide`) and restores them on init after a reload, Back or re-entry in the same tab.

* **Storage reuse.** When Plume's keep runtime is on the page (`window.Plume.keep` from `plume/state-across-navigation`), islands read and write through `Plume.keep.get / put / remove` with keep's key format, `plume:keep:1:island:<name>:path=<url path>`, so there is one per-tab store, one key scheme and one set of bounds. Without it (a plain Chirp app) the runtime falls back to its own sessionStorage store under `chirp:state:v1:island:<name>`, exposed as `window.ChirpState`.
* **Never trust storage.** Restored values are re-checked against the declared types: numbers clamp to their range, strings are cut to their length, wrong types are ignored.
* **Schema changes.** The entry carries the declaration's version hash. A different hash drops the old value.
* **Bounded.** An entry over 2 KB is not written and a warning is logged once.
* **No storage** (private modes): state lives in memory for the page's life; nothing throws.

## 6. Safety

* No expressions anywhere. Bindings are names; handlers are entries in a closed list; the runtime interprets JSON. There is no `eval` and no `new Function`.
* A binding may name only its own island's state. No stores, no `window`, no network, no timers.
* Files declaring islands reject raw Alpine and executable scripts.
* JSON in the served script escapes `</`.
* Seeds pass through Kida's autoescaping into a data attribute, then through the type check.
* Islands are progressive enhancement: the server renders the page complete; islands only add local behaviour.

## 7. Failure modes

| Case | What happens |
|---|---|
| Over-limit island (fields, handlers, elements, depth, count, loops, nesting) | `plume check` error with a code, line and hint; the page does not load. Chirp's `add` raises too. |
| Undeclared state access (`plume-text="cuont"`, `plume-show="window.x"`) | BNG-735 with "did you mean"; bindings outside an island are BNG-733. |
| Unknown action or event | BNG-729 / BNG-726. |
| Raw Alpine attribute or inline script | BNG-731 / BNG-732. |
| Island inside a block a post replaces | BNG-743 unless `reseed = true`. |
| Alpine fails to load | The page keeps its server-rendered state (initially hidden parts are already hidden). After the load event plus 4 seconds, `<html>` gets `chirp-islands-offline`, a `chirp-islands:offline` event fires and one console error is logged. Desktop builds avoid the CDN with `managed_assets="bundle"`. |
| Alpine on but the islands script missing | Roots stay inert; `chirp check` reports islands registered with Alpine off. |
| Tampered or stale saved state | Re-checked and clamped, or dropped on version mismatch. |
| Duplicate names across files | BNG-745 in Plume; Chirp's registry also refuses duplicates. |
