# Plume format, version 1

This draft describes the Plume 0.1 release. The format version
stays at `@plume 1`. The [README](README.md) lists the tested dependencies
and the limits of the Kida 0.14 compatibility path.

## 1. What Plume is

A Plume page is one file, ending in `.plume`, that holds three things:

* the data the page shows,
* the layout (ordinary Kida markup),
* the interactions (what happens when someone clicks or submits).

The point is that an AI can write that one file and get a working page, and
that a checker can tell it exactly what is wrong in the same file.

| Target | Current behavior |
|---|---|
| Standalone file | Type-check and render a page or named block. The caller supplies host inputs. |
| Route tree | Compose layouts and components. The Chirp integration runs registered posts, partial navigation and live updates. |
| Static build | Export enumerable pages. A static file alone cannot execute server handlers. |
| Local state | Bound `set` and `toggle` effects run in the browser. The self-contained compile target remains future work. |

### Format rules

1. **Sections have a fixed order.** Start with `@plume`, then use `@data`, `@layout`, `@interactions`, `@live` and `@keep` as applicable.
2. **The layout is plain Kida.** Plume adds no template syntax. It only adds limits, so a page stays in one file and an AI cannot reach for files that do not exist.
3. **Data and interactions are TOML.** Parsing is free, errors point at a line, and every model knows TOML.
4. **Types are small and checked.** `str int float bool any`, `list[T]`, `dict[str, T]`, `T?`, and named records.
5. **Everything the layout reads must be declared.** An undeclared name or a misspelled record field is an error with a line number and a "did you mean".
6. **Interactions are declared next to the layout, not inside it.** The checker validates declarations. The host runs registered posts.
7. **A form must work with no JavaScript.** Interactions only upgrade it.
8. **A Plume route is an ordinary Chirp route.** It returns Chirp's normal `Template` or `Page`. No new return type is needed (section 10).
9. **Plume's checks run inside `chirp check` through Chirp's existing check hook.**

## 2. File structure

A file is a list of sections. A section starts with a line that begins, in the
first column, with `@` and a name. The sections must appear in this order and
each at most once:

```
@plume 1        required, first line, the number is the format version
@data            optional
@layout          required
@interactions    optional
```

Rules:

* Nothing but blank lines may come before `@plume 1`.
* The file is UTF-8. Windows line endings and a leading byte-order mark are accepted.
* An unknown `@name` is an error and suggests the closest known name.
* `@style` and `@head` are reserved for later and are errors now.
* Inside `@layout`, a line that starts with a CSS at-rule (`@media`, `@supports`, `@keyframes`, `@font-face`, `@import`, `@layer`, `@container`, `@property`, `@page`, `@charset`, `@namespace`, `@scope`, `@starting-style`) is layout text, not a section. Any other `@word` at the start of a layout line is an error, so a typo such as `@interaction` is never silently swallowed. Indent the line if you really mean it as text.

## 3. The @plume header

TOML after `@plume 1`:

| Key | Required | Meaning |
|---|---|---|
| `title` | yes | Page title. Available in the layout as `page.title`. |
| `lang` | no | Default `en`. `page.lang`. |
| `description` | no | `page.description`. |
| `route` | no | A path starting with `/`. A hint to hosts: the Chirp plugin serves the page there. |

Unknown keys are errors.

## 4. The @data block

TOML. It declares the type and the source of every name the layout can read.

```
@data
[types.Task]          # a record: fixed named fields
title = "str"
done  = "bool"
due   = "str?"        # ? means the field may be null or absent

[heading]             # one table per data name
type  = "str"
value = "Today"

[tasks]
type = "list[Task]"
file = "tasks.json"
```

### Types

| Type | Meaning |
|---|---|
| `str`, `int`, `float`, `bool` | Scalars. A bool is never accepted as an int. An int is accepted as a float. |
| `any` | Anything JSON-like. Checked for nothing. Use sparingly. |
| `list[T]` | A list of T. |
| `dict[str, T]` | An object with string keys. |
| `Name` | A record declared under `[types.Name]`. Names start with a capital letter. |
| `T?` | T or null. For a record field it may also be absent. |

Records are strict: a value with a missing required field or an extra field is
an error. When the layout runs, every optional record field is present (null if
absent), because Chirp's Kida environment raises on a missing key.

### Where a value comes from

Each entry has exactly one source:

| Key | Meaning |
|---|---|
| `value = ...` | Written in the file, as a TOML value. |
| `file = "x.json"` | Read from a JSON file in the page's folder. Read at every render, so edits show up. Must be a relative `.json` path with no `..`. |
| `input = true` | The host supplies it when it renders. An optional `default` is used when it does not. A required input (no default, type not ending in `?`) must be passed. |

Other keys: `state = true` marks page state (section 7); `doc = "..."` is a note for people and agents.

Data names are lower_snake_case. `page`, `types`, `loop`, `caller`, `self`, `true`, `false`, `none` and every Kida global (such as `range`) are reserved.

Milestone one has no database or API sources. See open decision 5.

## 5. The @layout block

Everything after `@layout` up to the next section is Kida source, unchanged.
Kida's own rules apply: `{% end %}` closes any block, `{% def %}` with typed
parameters and `{% slot %}` make components, `{% block name %}` marks a named region.

Plume adds these rules:

1. **Self-contained.** `{% extends %}`, `{% include %}`, `{% import %}`, `{% from ... import %}`, `{% embed %}` are errors. Reuse inside the file with `{% def %}`. (How hosted pages share a component catalog is open decision 4.)
2. **Sandboxed compile.** The reader uses Kida's sandboxed environment, with autoescaping on and call validation on. Data is escaped by default.
3. **Declared names only.** Every top-level name the layout reads must be one of: a data entry, `page`, a name the layout defines itself (`def`, `let`, `set`, `export`, `capture`, block names), a loop variable, or a Kida global. Anything else is an error. Dotted reads on declared data are checked against record fields (`user.nmae` fails), through optional records too.
4. **Block names** are lower_snake_case and unique. Blocks are how a page is split into fragments, and they are the targets interactions swap.
5. **Unused data** is a warning.
6. **Page body, not a document.** The layout is the body of the page. `render()` returns exactly that; `render_document()` wraps it in a minimal HTML document (doctype, `lang`, charset, viewport, title, description). A layout may contain `<style>` and `<main>`; Chirp's accessibility check wants a `<main>` landmark and the samples include one.

Line numbers in every message are lines of the .plume file, not of the layout.

## 6. Components

Components use typed `{% def %}` parameters. Route trees can also load a shared catalog from `_components/`. Plume checks required arguments and statically known types at the call site. See `examples/routes/gallery` for a working catalog.

## 7. The @interactions block

TOML. One table per interaction. Each says: when `on` happens to `element`, `do` this.

```
@interactions
[subscribe]
on      = "submit"          # submit | click | change | input
element = "signup-form"     # an id written out in the layout
do      = "post"            # post | set | toggle
path    = "/subscribe"      # post: where to send it
replace = "status"          # post: the layout block the reply replaces
swap    = "outerHTML"       # post, optional
```

| `do` | Needs | Meaning | Runtime support |
|---|---|---|---|
| `post` | `path`, `replace`, optional `swap` | Send the form or click to the server; swap one named block with the reply. | Plume runtime via `data-plume-*` attributes and a registered host handler |
| `set` | `state`, `to` | Set a page-state value in the browser, no network. | Requires an explicit browser binding |
| `toggle` | `state` | Flip a page-state bool. | Requires an explicit browser binding |

Rules:

* The element must have an id written out in the layout (not computed in `{{ }}`). `submit` needs a `<form>`; `change`/`input` need an input, select, textarea or form.
* One interaction per element and event.
* `path` is a site path starting with one `/`. `replace` must be a block the layout defines. `swap` is one of htmx's swap names.
* `state` must name a data entry marked `state = true`, which must be a scalar with a written-out `value`. `toggle` needs a bool; `to` must fit the state's type.
* A `post` form should still say `method="post" action="<path>"` itself, so it works with no JavaScript. Missing, that is a warning.
* Use a literal `data-plume-text`, `data-plume-show` or `data-plume-pressed` attribute naming the state in the same layout. Show and pressed require bool. Unbound effects warn and stay inert. See [local state](docs/local.md).

Route-tree posts use the [form submission runtime](docs/design/form-submissions.md).
The host registers the handlers with `plume.actions.Actions`. Rendering
a page alone does not start a server or invoke a handler.

Forward compatibility: milestone two adds more events, more actions and optional
keys, never changes the meaning of these, and makes unknown keys a clear error
in older readers because they are errors today.

## 8. Validation rules

The reader reports every problem it can find in one pass. Each has a code, a
file line, a message and a hint. Errors stop a page from loading; warnings do not.

| Codes | Area |
|---|---|
| BNG-101 to 114 | File structure and the @plume header: text before the first section, unknown or reserved section, duplicate, wrong order, missing @layout, unsupported version, bad TOML, unknown or missing header keys, bad route |
| BNG-201 to 231 | @data: bad entry shape (unknown key, missing type, not exactly one source, `default` without `input`), bad type text, unknown record, value does not fit its type, reserved or badly cased names, state rules, file path rules, missing or unreadable file |
| BNG-240 to 248 | @data: shared = and query = entries (docs/design/shared-data-folder.md) |
| BNG-301 to 314 | @layout: Kida syntax error, Kida warnings (BNG-302), banned tag, bad or duplicate block name, undeclared name, unknown record field, unused data (warning), unknown `page` field |
| BNG-401 to 425 | @interactions: shape, unknown event or action, missing id, event does not fit the element, bad path, unknown block, bad swap, state problems, duplicate element and event, missing no-JavaScript fallback (warning), missing local binding (warning), invalid boolean binding |

The CLI reports BNG-109 for an unreadable check input, including invalid
UTF-8. See the README for the versioned JSON output and strict warning policy.
Diagnostic and CLI cases live in `tests/test_diagnostics.py` and
`tests/test_check_cli.py`.

## 9. The reader

```python
from plume import Page, analyze

result = analyze(text, path)        # never raises: result.report, result.document
page = Page.load("tasks.plume")    # raises PlumeError carrying the whole report
page.render()                       # the layout
page.render_document()              # wrapped in a minimal HTML document
page.render_block("task_list")      # one named block, for fragments
page.context(inputs)                # the values the layout renders with
page.document                       # typed: meta, types, data, layout, interactions
```

Command line: `plume check FILE...` and `plume render FILE [--block NAME] [--document] [--input NAME=VALUE]`.

The hand-off to Kida is small: the reader compiles the layout string with a
sandboxed Kida environment, reads Kida's own warnings and dependency list, and
renders with the data as the context. It uses only released, public Kida calls
(`from_string`, `render`, `render_block`, `depends_on`, `list_defs`, `list_blocks`, `warnings`, and the lexer to find tags).

## 10. Hosting in Chirp

**Decision: a Plume route is an ordinary Chirp route returning an ordinary Kida page. Milestone one needs no new Chirp return type.**

How it works, all through hooks Chirp already has:

* `PlumePlugin(folder)` follows Chirp's plugin protocol: `app.mount("/", PlumePlugin("pages"))`.
* It calls `app.add_loader` with a Kida loader that serves each page's layout, wrapped in a minimal HTML document, as the template `tasks.plume.html` (the file's path plus `.html`, so Chirp autoescapes it).
* For each page with a `route`, it registers a GET handler that returns `Template("tasks.plume.html", **page.context())`.
* For anything custom (inputs from the request, fragments), write your own route and return `Template(...)` or `Page("tasks.plume.html", "task_list", **page.context())`. Chirp's fragment negotiation, boosted navigation and block checks then work as they do for any template.
* It calls `app.register_contract_check`, so `chirp check` reports every Plume diagnostic (errors as errors, warnings as warnings, category `plume`) and warns when a `post` interaction has no POST route.
* Pages with errors are left out of the loader, not raised at start-up, so one bad file does not stop an app; the check reports them.

Checked against bengal-chirp 0.13.1 with a real test client (the test in `tests/test_chirp_integration.py` runs when Chirp is installed).

Limits to know:

* Chirp compiles hosted layouts in its own Kida environment, which is not sandboxed. Treat `.plume` files as trusted code until Kida can sandbox one template in a shared environment (open decision 6).
* A hosted page is a full document today. Putting it inside a Chirp app shell (the mounted-page `page_root` convention) is open decision 7.
* The optional stack tests install Chirp with forms and sessions. The reader depends only on Kida.

## 11. Forward-compatible hooks

* **Version number.** `@plume 1` is checked. A later format is `@plume 2`.
* **Reserved sections.** `@style` (milestone three, scoped CSS) and `@head`.
* **Closed interaction vocabulary.** Events and actions are small closed lists, so adding one is a new rule and a new compile rule, never a reinterpretation.
* **State.** `state = true` already marks which values may change in the browser, which is exactly what Alpine state and, later, a compiled script need.
* **Typed records.** The data types are the contract. Later they can feed Kida's type checks (loop variables), generate the form fields, or validate the posted body.
* **Named blocks.** Every swap target is a block name, the unit Chirp already checks.

## 12. What changes in milestones two and three

Milestone two (compile interactions): a compile step reads `page.interactions` and adds attributes to the matching element ids, as in the table in section 7. It needs Chirp's bundled htmx and Alpine, and the Alpine ordering fix. The no-JavaScript fallback means a compile bug degrades to a normal form post.

Milestone three (no runtime): Kida compiles the layout ahead of time and emits one HTML file with inline CSS and a few generated lines for `post`. `@style` becomes meaningful. Nothing in sections 2 to 7 has to change for this.

## 13. Features needed from other workstreams

From **Kida** (not edited here):

1. Kida 0.15 fixes filtered top-level `let` expressions in standalone blocks. The reader and installed-stack tests require this behavior.
2. Kida 0.15 reports external names in `depends_on()`. Plume still scans assignment tags for diagnostics.
3. Kida 0.15 analyzes template metadata without loading parents by default.
4. Types for loop variables (the template type-system work). Today `{% for t in tasks %}{{ t.titel }}` is not caught; Plume's record types are ready to feed it.
5. Duplicate `{% block %}` names are not rejected; Plume rejects them itself.
6. A per-template sandbox option for an environment shared with Chirp.
7. Compile without going through Python's `warnings` module; Plume reads `template.warnings` and suppresses the rest.
8. For milestone three: the self-contained output target and the precompiled cache.

From **Chirp** (not edited here):

1. Chirp 0.13.1 and Kida 0.15 resolve together.
2. Nothing new for milestone one. The plugin, loader, `route(template=...)` and contract-check hooks are enough.
3. For milestone two: the Alpine ordering fix, and a documented way for generated attributes to carry a CSP nonce.
4. Optional: a documented way to put a loader-served page inside an app shell (open decision 7).

## 14. Open decisions for Lawrence

1. **Where should Plume live?** Own repository, inside Kida, or inside Chirp.
   * Own repo (recommended for now): the reader needs only Kida; the Chirp plugin imports Chirp lazily. It moves fast without waiting on Kida or Chirp releases, and Kida keeps its rule of never knowing about a web framework. The name "plume" looked unclaimed on PyPI when checked; other stack packages use a prefix, such as bengal-chirp or kida-templates.
   * Inside Kida: closest to the compiler for milestone three, but it makes Kida own a page format and a Chirp plugin.
   * Inside Chirp: easiest hosting, but it ties the format to one framework and to Chirp's slower release train.
   * A sensible split later: format, reader and checker stay in Plume; the milestone-three compile target moves to Kida behind a small public API; the Chirp plugin moves to Chirp's `ext` folder once stable.
2. **TOML or a custom compact syntax** for @data and @interactions. TOML is built in, strictly parsed and well known to models, but wordier than the roadmap's one-line sketch. A custom syntax reads shorter but needs its own parser, error messages and editor support.
3. **Interactions in their own block, or inline on elements** (for example an attribute on the form). A separate block is easier to validate and to compile and keeps the layout plain Kida; inline is closer to the element it affects.
4. **Components.** Keep component markup and styles local to each page. Shared components, when needed, belong to the host application.
5. **Data sources beyond file and input.** Chirp's database layer or an API call. This decides how much logic leaks into the file and who runs it.
6. **Trust.** Are Plume files trusted like code, or can they come from users? If untrusted, hosting needs a sandboxed environment per template.
7. **The app shell.** Should a hosted page render as a whole document, or inside Chirp's shared layout so navigation and chrome stay consistent?
8. **Strictness.** The reader errors on unknown keys and unknown at-names. That helps an agent fix its own output but will break older files when keys are added. Keep, or relax at version bumps only?
9. **Version floor.** The reader now requires Python 3.14 and Kida 0.15.x.
10. **Name and extension.** `.plume` and the package name `plume`.

## 15. Known limits

* Bound `set` and `toggle` actions use a small inline runtime in full documents.
* The element check is textual. It finds ids written as plain `id="..."` in the layout and cannot see ids computed in `{{ }}`.
* Names assigned by tags are found with Kida's lexer, which does not skip `{% raw %}` blocks.
* Field checks follow typed records through loops and subscripts. Dynamic values can still require a runtime check.
* Unused-data and name checks cannot see through `{% include %}`, because includes are banned.


## 16. Route trees (DRAFT, not part of milestone one)

Status: draft for Lawrence's review, implemented in `plume/routes.py` and the Chirp plugin's `PlumeRoutes`. Samples: `examples/routes/`.

A folder of .plume files can be an app. The folder tree is the route tree.

```
store/
  _layout.plume              wraps every route below this folder
  page.plume                 /
  cart/page.plume            /cart
  products/{id}/page.plume   /products/{id}
```

Rules:

1. **Routes.** `page.plume` in a folder is the route for that folder. Any other `.plume` file name is an error (BNG-506). Static folder names are lowercase letters, digits and hyphens (BNG-504). Folders starting with `.` and `__pycache__` are skipped. Symlinked folders are not followed (BNG-502 warning).
2. **Parameters.** A `{name}` folder is a parameter, with a lower_snake_case name (BNG-503). One parameter folder per level (BNG-505). A static folder wins over a parameter at the same level. The page declares each parameter as a `str` input (BNG-514, BNG-515). The `route` header line becomes optional and is an error if it disagrees with the folder (BNG-513).
3. **Layouts.** `_layout.plume` is an ordinary Plume file whose layout has exactly one slot, a block named `content` (BNG-519). It wraps every route at or below its folder, outermost first. It cannot set `route` (BNG-511). Layout files stay self-contained: composition happens in the host, never with extends.
4. **Live nav.** A layout may also have a block named `nav`. On a partial swap the host re-renders it out of band, so the active item follows the route while the rest of the layout stays on screen.
5. **Per-route data.** Every file declares its own data. Route parameters fill inputs of the same name in every file of the chain. `page.path` is the URL being rendered. A layout input that no parameter above it fills needs a default or an optional type (BNG-512). A page input with no parameter needs the same (BNG-516).
6. **Picking.** `file = "x.json"` with `pick = "slug"` reads a JSON object and takes the entry keyed by the parameter. `pick = ["section", "article"]` walks nested objects. A missing entry means the route does not exist, and hosts answer 404. Picked keys also list the concrete URLs of a parameter route.
7. **Checking.** `plume check DIR` checks the tree and every file, renders every URL it can list, and fails on an internal link that matches no route, matches a parameter route with no data entry, or is relative (BNG-523). A parameter route with no picked data cannot be listed and gets a warning (BNG-520).
8. **Hosting.** `app.mount("/", PlumeRoutes("store"))` with `AppConfig(htmx=True)` registers one Chirp route per pattern. A full load gets the whole document. Each layout's output is boosted with its slot as the target; a boosted click under the same layout gets only the slot's content plus the out-of-band nav blocks. A layout stays on screen when it is the same file at the same depth with the same inputs, and so does every layout above it. A click whose layout leaves is retargeted (`HX-Retarget`) to the deepest layout that stays; with none, or no current URL, it gets `HX-Redirect` and a full load. History restores get the full document. Each slot has its own view-transition name, `plume-slot-D`, so nested sections animate. Full loads use cross-document view transitions. Layouts nest at most 8 deep (BNG-540); ids starting plume-slot- or plume-nav- are reserved (BNG-541); the same id in two files of one chain warns (BNG-542). See docs/design/nested-layouts.md.
9. **One app for web and desktop.** `route_app("store")` returns a Chirp app with the tree mounted at `/`, managed htmx and view transitions on. `plume serve DIR` runs it. The desktop host wraps the same app object behind its one-time launch cookie; nothing about the tree changes. A desktop build should pass `managed_assets="bundle"` so htmx is served by the app, not a CDN.
10. **Regions.** A file may list blocks in `regions = [...]` in its header. In a route tree each one gets a stable element and a hidden refresher, kept layouts' regions follow navigation out of band, and a request with `HX-Target: plume-region-<name>` gets just that block. Every answer carries `Vary: HX-Request, HX-Target, HX-Current-URL`. Rules BNG-360 to 365 and BNG-560. Design: docs/design/partial-refresh-regions.md.
11. **Static output.** `plume build DIR OUT` writes every listed URL as `OUT/<url>/index.html`. With no htmx these are plain multi-page links.
12. **Kept state.** An optional last section, `@keep`, keeps what the user typed in a field (per tab, split by route parameters) and carries live elements across partial swaps. See docs/design/state-across-navigation.md (BNG-801 to BNG-814, BNG-580 to BNG-582).

13. **Shared data and address state (draft, docs/design/shared-data-folder.md).** One read-only `_data/` folder at the app root holds .json and .toml files that any file reads with `shared = "name"` (no extension), with `pick` as for `file`. It loads once per tree into a snapshot, and each render gets a copy. Inputs marked `query = true` read typed scalars from `?name=value`; a bad value is a 400. Live data never comes from `_data/`. Codes BNG-240 to 248 and BNG-550 to 559, plus BNG-590.

Python data (draft, docs/design/python-data-loaders.md): an entry can set load = "name" (with optional args naming inputs of the file) to take its value from a Python loader the app registers; the route tree calls it on every GET render and checks the value against the declared type. In the CLI, check, routes and build require explicit `--trust-loaders` before importing Python. Serve runs app code and is only for trusted folders.

Not decided yet: loading and error pages per route, and whether this moves onto Chirp's own pages discovery once it accepts `.plume` files.

## 17. Live data subscriptions (DRAFT)

Status: draft for Lawrence's review. The optional @live section, before @keep, keeps a block current: the app publishes to a topic on a LiveHub, and every open page showing that topic re-renders the block on the server and swaps it in over SSE on the page's own URL. Full design, limits, failure modes and check codes BNG-601..614: docs/design/live-data-subscriptions.md. Sample: examples/live/runs/.

A host can instead [bind a typed replacement list to Burrow](site/content/docs/live.md#watch-a-sqlite-list-with-burrow). The page grammar stays the same. This binding requires per-viewer authorization and uses fresh snapshots on reconnect. Independent list rows can update individually.

### Author checks

The checker follows declared record types through list loops, direct
subscripts and simple assignments. Missing required local arguments fail
the check. Type checks cover local and shared component calls when Plume
knows both the argument type and the parameter annotation. Unknown
expressions remain subject to runtime checks.

* BNG-315 reports a Kida rendering error at the original page line when
  available. A route check retains the location inside BNG-522.
* BNG-316 flags script interpolation without an unquoted JSON expression.
* BNG-317 flags direct use of a collection as an HTML attribute value.

Page rendering rejects JavaScript, VBScript and data schemes in link and
form destinations. These checks cover specific mistakes in trusted page
templates. They do not sanitize arbitrary HTML or evaluate JavaScript.

## Experimental document sites in 0.2

[Migration](docs/migration.md) generates a native route tree with a version 1
`.plume-site.json` manifest. Its `routes` object maps stable view keys to
root-relative URL paths. Its `files`, `scripts` and `styles` arrays declare
public text files and ordered document resources. The manifest selects full
document loads for that tree. Existing trees without a manifest keep their
prior navigation behavior. BNG-570 reports invalid public asset declarations.
BNG-571 reports route, view or fragment drift. The page grammar stays at
`@plume 1`.

## Plume 0.3

The optional `@islands` section sits after `@interactions` and before `@live`
and `@keep`. It declares typed local state and event handlers for the Chirp
extension. See [interactive islands](docs/design/alpine-islands.md) for the
grammar and [request loaders](docs/design/python-data-loaders.md) for the
opt-in `load` data source. Both features retain the version 1 header.

### Motion attributes

In 0.3, `data-plume-expanded` binds a boolean to `aria-expanded`.
The [motion guide](docs/motion.md) defines the literal `data-plume-motion`,
`data-plume-group` and `data-plume-navigation` values. A scene, timeline, track, layout or share name
is a lowercase ASCII letter followed by up to 47 lowercase letters, digits
or hyphens. The `data-plume-key` on shared objects and direct reorder children
may come from Kida. Shared name and key pairs are unique per document.
Reorder keys are unique within the group. BNG-901 reports invalid declarations
and duplicate identities in rendered route checks.

A `data-plume-timeline` root owns the `data-plume-track` elements for which
it is the closest timeline ancestor. A root cannot also own a
`data-plume-scene`. The host registers a named schedule once and receives
a clock per mounted root. Nested clips and weighted sequences resolve to a single
playhead. A property can have one active owner at a time per target.
A stable `data-plume-layout` container matches descendants by public
`data-plume-key`. The [layout and timeline guide](docs/design/layout-and-timelines.md)
defines the matching boundary and how clips compose.
The [choreography contract](docs/design/choreography.md) describes time,
interruptions and teardown.

Motion is an enhancement. The existing state owner still applies updates.
A closing local panel becomes inert before its delayed hide. The presenter's
completion cannot override a later action. The synchronous region swap
contract and stream ordering stay unchanged. Opting a route tree into scoped
navigation replaces the automatic global transition described in section 16.
An eligible public link can transition its content slot. Other swaps stay local.
