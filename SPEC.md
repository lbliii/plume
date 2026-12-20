# Plume page format, version 1

`@plume 1` tells the reader how to parse a file. The Python package has its
own version number. An older reader can reject a new section even when it
understands the format number. Check pages with the version you deploy.

For a first page, follow [the tutorial](https://lbliii.github.io/plume/docs/get-started/).
Use this reference when you need to decide what goes in the file, what a
host must supply, or why a check failed.

## 1. What a file describes

A page declares the values it needs, the Kida markup that reads them, and
any events the page handles. A reader can check a field name without
opening a browser. It needs a value to render the field. It needs a host
to save an edit to a database.

| You have | What you can do |
|---|---|
| One `.plume` file and its inputs | Check names and types. Render the body, a document or a named block. |
| A [route tree](#16-route-trees) | Compose layouts, share components and enumerate URLs backed by data. |
| A static export | Open those URLs as documents. Bound local controls can run in the browser. |
| A Chirp app | Register handlers, load request data, serve partial responses and publish live updates. |

## 2. File structure

Start section names in column one. Each may appear once, in this order.

| Section | Contents | Required |
|---|---|---|
| `@plume 1` | Page metadata in TOML | Yes |
| `@data` | Record types and values in TOML | |
| `@layout` | Kida markup | Yes |
| `@interactions` | Element events and effects | |
| `@islands` | Local controls managed by the host extension | |
| `@live` | Subscriptions and their block targets | |
| `@keep` | Draft fields or elements to retain | |

The reader accepts UTF-8, a leading byte-order mark, Windows line endings
and blank lines before the header. Unknown sections are errors. `@style`
and `@head` are reserved.

Inside a layout, CSS rules such as `@media` and `@keyframes` can start
in column one. The [parser](src/plume/parser.py) lists the exceptions in
`CSS_AT_RULES`. Indent a literal line that starts with another `@word`.
This lets the reader catch a misspelling like `@interaction` before Kida
prints it on the page.

## 3. The @plume header

| Key | Meaning |
|---|---|
| `title` | Required. Available as `page.title`. |
| `lang` | Document language, exposed as `page.lang`. Defaults to `en`. |
| `description` | Optional document description, available as `page.description`. |
| `route` | Path beginning with `/`. The standalone plugin uses it to register a GET. In a tree it must agree with the folder. |
| `regions` | List of named blocks that a client can refresh individually. |

The reader rejects unknown keys. In a route tree, `page.path` gives the
current URL path, including the actual parameter values.

## 4. The @data block

This example gives the layout two names, `heading` and `tasks`. `Task`
describes one item in the JSON array.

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

| Type | Accepted values |
|---|---|
| `str`, `int`, `float`, `bool` | A boolean cannot stand in for an integer. A float accepts an integer. |
| `any` | Skips type checking. Use a narrower type when the layout reads fields. |
| `list[T]` | List of values of type T |
| `dict[str, T]` | String keys and values of type T |
| `Name` | A record declared under `[types.Name]`. Start the name with a capital letter. |
| `T?` | T or null. A record can omit an optional field. |

Records reject extra fields and missing required fields. If the JSON omits
`due`, Plume supplies null so the template can still read `task.due`.

### Where a value comes from

Choose exactly one source per name.

| Source | When Plume obtains the value |
|---|---|
| `value = "Today"` | From the TOML itself. |
| `file = "tasks.json"` | Reads a relative JSON file under the page folder at render time. Paths cannot contain `..`. |
| `shared = "tasks"` | Copies from the tree's snapshot of `_data/tasks.json` or `_data/tasks.toml`. Omit the extension. |
| `input = true` | The caller provides the value. Set `default` to cover missing input or use an optional type. |
| `load = "tasks"` | The host calls a registered Python loader. `args` names inputs to pass along. Plume checks its result. |

Use `pick` on a file or shared object to select by route parameter. Use
`query = true` on a scalar input to read the address bar. A bad query
value produces a 400 response. See [shared data](docs/design/shared-data-folder.md)
and [request loaders](docs/design/python-data-loaders.md).

Data names use lower_snake_case. Reserve `page`, `types`, `loop`, `caller`,
`self`, `true`, `false`, `none` and Kida globals such as `range`. Add `doc`
to explain a value to the next reader. Mark a literal scalar `state = true`
if a local interaction can change it.

## 5. The @layout block

Write the body of the page here. `render()` returns the body.
`render_document()` supplies the doctype, language, character set, viewport,
title and description. Put the main landmark in the markup.

* Use Kida's `{% end %}` to close a block. A `{% block task_list %}`
  gives the host a fragment it can render independently. Block names must
  be unique and use lower_snake_case.
* The layout can read its own definitions and variables, declared data,
  `page` and Kida globals. Unused data produces a warning.
* A standalone file cannot fetch another template with `extends`, `include`,
  `import`, `from … import` or `embed`. Use a local definition, or put
  shared markup in a route tree.

## 6. Components

Declare a component with `{% def %}` and typed parameters. Use `{% slot %}`
where the caller supplies content. A tree also makes definitions from
`_components/` available to its pages. Plume checks required arguments
and compares types when it can determine both sides of the call.
The [gallery](examples/routes/gallery) shows a working catalog.

## 7. The @interactions block

Give each interaction its own TOML table. In this example, submitting
`signup-form` sends a POST to `/subscribe`. The response replaces the
`status` block.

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

| Effect | Required keys beyond `on`, `element` and `do` | Runtime |
|---|---|---|
| `post` | `path`, `replace` | A registered [form handler](docs/design/form-submissions.md) |
| `set` | `state`, `to` | A [local binding](docs/local.md) and a literal of the declared type |
| `toggle` | `state` | A local binding to a boolean |

Write the element ID literally in the layout. Each element and event
pair can occur once. Use `submit` on a form, `change` or `input` on a
form, input, select or textarea, or `click` for a click.

A post needs a path beginning with a single slash and a named block in
the layout. Put `method="post"` and the matching `action` on the form so
a browser can submit it without JavaScript. Omitting the fallback warns.
`reset = true` is available for submissions. The accepted `swap` values
are `innerHTML`, `outerHTML`, `textContent`, `beforebegin`, `afterbegin`,
`beforeend`, `afterend`, `delete` and `none`.

## 8. Validation rules

A report collects diagnostics with codes, locations and repair hints where
available. Locations refer to the original page. Errors block loading.
Use `plume check --strict` to fail a check on warnings too.

| Start with these codes | Where to look |
|---|---|
| BNG-101–114 | File structure, header and input encoding. BNG-109 includes unreadable files. |
| BNG-201–231, 240–248 | Data names, types, sources, shared data and query values |
| BNG-301–314 | Kida syntax, declarations, block names and record fields |
| BNG-315–317 | Render error, unsafe script interpolation or collection used as an attribute |
| BNG-360–365, 560 | Refreshable regions |
| BNG-401–425 | Interaction, target element, fallback or state binding |
| BNG-5xx | Route discovery, composition, rendering and site manifests |
| BNG-601–614 | Live subscriptions |
| BNG-801–814 | Retained state |
| BNG-901 | Motion declaration or duplicate rendered identity |

A route error such as BNG-522 can wrap BNG-315. Follow the inner error
to the page line. See the [command guide](https://lbliii.github.io/plume/docs/cli/)
for machine-readable reports and the [diagnostic tests](tests/test_diagnostics.py)
for individual failures.

## 9. The reader

From the repository root, load [the tasks page](examples/tasks.plume).
The three calls below show what each render includes.

```python
from plume import Page

page = Page.load("examples/tasks.plume")
body = page.render()
document = page.render_document()
fragment = page.render_block("task_list")
```

`Page.load` raises `PlumeError` with the report on failure. For editor
feedback, call `analyze(text, path)` and inspect `result.report` and
`result.document`. A loaded page exposes its declarations as `page.document`
and resolves values for a particular render with `page.context(inputs)`.

## 10. Hosting in Chirp

Mount `PlumePlugin("pages")` to expose individual files. A file named
`tasks.plume` becomes `tasks.plume.html` in Chirp's template loader. The
suffix lets Chirp select HTML escaping. A `route` header registers a GET.
For custom input or fragment negotiation, a Chirp handler can return
`Template("tasks.plume.html", **page.context(inputs))` or
`Page("tasks.plume.html", "task_list", **page.context(inputs))`. Here
`Page` is Chirp's response class.

The plugin omits invalid files from the loader. Run `chirp check` to see
their diagnostics and warnings about missing POST routes. For a folder
of nested pages use `PlumeRoutes` instead.

## 11. Local state and islands

Bind a scalar with `data-plume-text`. Use `data-plume-show`,
`data-plume-pressed` or `data-plume-expanded` for booleans. An unbound
local effect warns and stays inactive. A full document includes the
inline runtime. A fragment depends on the surrounding document.

Use [islands](docs/design/alpine-islands.md) for a control with several
related values and event handlers. A Chirp extension supplies the island
runtime. A static export alone cannot initialize it.

## 12. Keeping drafts

The final `@keep` section names a field whose draft survives navigation
or an element to carry across a partial swap. Drafts are per tab. Separate
them by route parameter so a note about one task never appears on another.
See [retained state](docs/design/state-across-navigation.md) for expiry,
clearing and the BNG-580–582 route checks.

## 13. Document sites

[Migration](docs/migration.md) can produce a version 1 `.plume-site.json`.
The `routes` object maps stable view keys to root-relative paths. `files`
lists public text assets. `scripts` and `styles` give their loading order.
These sites navigate with full documents. BNG-570 identifies invalid
assets and BNG-571 flags a mismatched route, view or fragment.

## 14. Compatibility

Readers reject unknown keys and sections. Check the [package requirements](pyproject.toml)
and [Kida compatibility notes](README.md#contributing) when moving a page
between hosts. The [original design questions](https://github.com/lbliii/plume/blob/adf8f0969aeb6d55842ed7955d11e0453d344cc9/SPEC.md#14-open-decisions-for-lawrence)
record how the file format evolved.

## 15. Known limits

The checker follows records through loops, direct subscripts and simple
assignments. A misspelled `task.titel` can fail before rendering. A
dynamically chosen field may still fail only when a request reaches it.
The element check needs literal IDs. Assignment scanning uses Kida's
lexer and can see assignments inside raw blocks.

Treat templates and host code as trusted. The standalone reader uses
Kida's sandboxed environment with autoescaping. Chirp uses its own
environment. Plume rejects JavaScript, VBScript and data schemes in link
and form destinations. These specific checks cannot sanitize arbitrary
HTML or establish what a script does.

## 16. Route trees

```
store/
  _layout.plume              wraps every route below this folder
  page.plume                 /
  cart/page.plume            /cart
  products/{id}/page.plume   /products/{id}
```

### Match a URL

A `page.plume` serves its folder. Use lowercase letters, digits and hyphens
for static folders. A parameter folder such as `{id}` declares a
lower_snake_case name. One parameter folder is allowed at each level.
A literal folder such as `new` wins over `{id}`. The page declares each
parameter as a `str` input.

Plume skips dot folders and `__pycache__`, warns on symlinked folders
(BNG-502) and reports invalid folder or page names (BNG-503–506).
Check BNG-513–516 for a conflicting header or missing input.

### Find the data

Each file in the chain declares its own inputs. A layout can use parameters
from its ancestors or its own level. Give other ordinary inputs a default
or an optional type.

With `file = "products.json"` and `pick = "id"`, a request for
`/products/tea` selects the `tea` key. A missing key produces a 404.
`pick = ["section", "article"]` walks two levels. Plume can list concrete
URLs from these keys. A parameter without enumerable data produces
BNG-520. `plume check DIR` renders the URLs it can list and flags broken
or relative internal links with BNG-523.

### Compose the response

Each `_layout.plume` wraps its subtree through one `content` block.
Layouts cannot set `route`. Nest up to eight levels. Reserve IDs beginning
with `plume-slot-` and `plume-nav-`. A duplicate ID across the chain warns.
See [nested layouts](docs/design/nested-layouts.md) for BNG-511, 512,
519 and 540–542.

On a boosted click, the host keeps the common outer layouts whose file,
depth and inputs still match. It can refresh a `nav` block out of band.
`HX-Retarget` points to the deepest retained slot. Without a shared layout
or a known current URL, `HX-Redirect` requests a new document. History
restoration returns the full document.

A `regions` entry exposes a block at `HX-Target: plume-region-<name>`.
Responses vary by `HX-Request`, `HX-Target` and `HX-Current-URL`.
See [region refreshes](docs/design/partial-refresh-regions.md).

### Choose a host

* `plume build DIR OUT` writes directory indexes for enumerable URLs.
* `plume serve DIR` runs a trusted tree. In Python, `route_app("store")`
  creates a Chirp app. A host can also mount `PlumeRoutes("store")` at
  `/` with htmx enabled.
* A desktop wrapper can use the same app with `managed_assets="bundle"`
  to serve htmx locally. The wrapper owns launch credentials.

The CLI requires `--trust-loaders` before `check`, `routes` or `build`
imports Python loaders. Serving a project runs application code.

## 17. Live data subscriptions

Place `@live` after any islands and before `@keep`. A subscription connects
a topic, typed data, a named block and an element on the page. When the host
publishes through `LiveHub`, the server renders a fragment and sends it over
the page's event stream. Use `replace` for a fresh snapshot and `append`
for a bounded history. See [the protocol](docs/design/live-data-subscriptions.md)
and [the runs example](examples/live/runs).

In the development checkout, a host can [bind a replacement list to Burrow](site/content/docs/live.md#watch-a-sqlite-list-with-burrow).
The host must authorize each viewer. Reconnection starts with a fresh
snapshot. Independent list rows can update individually.

## Motion attributes

`data-plume-motion`, `data-plume-group` and `data-plume-navigation` select
[recipes](docs/motion.md). Scene, timeline, track, layout and share names
start with a lowercase ASCII letter followed by up to 47 lowercase letters,
digits or hyphens. Kida can supply `data-plume-key`. Shared name and key
pairs must be unique per document. Reorder keys must be unique in their group.

The closest `data-plume-timeline` owns its tracks. A root cannot also own a
`data-plume-scene`. Each mounted root gets its own clock. A target property
has one active owner at a time. A stable `data-plume-layout` matches descendants
by public key. See [layout and timelines](docs/design/layout-and-timelines.md)
and [interruption rules](docs/design/choreography.md).

A closing panel becomes inert before it disappears. A late animation
completion cannot undo a newer action. Region swaps stay synchronous and
live messages stay ordered. With scoped navigation, an eligible public
link can transition its slot while other swaps remain local.
