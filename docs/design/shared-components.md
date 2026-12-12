# Shared components (Plume gap 1)

Status: implemented on branch feat/shared-components, draft PR to lbliii/plume. Written against
kida-templates 0.14.0 and bengal-chirp 0.13.x. Not part of milestone one; it extends the route tree
(SPEC section 16).

## 1. Problem

A Plume file is self-contained: `{% include %}`, `{% import %}` and `{% from %}` are errors (BNG-303). Every
transcript, composer, header or card is copied into each route that uses it. The Sunwell prototype copied
the chat header and composer into every chat route, and the Furatena prototype inlined snippets with a
generator script. The Plume visual editor worked around it with snippet files in a `_components/` folder
beside the tree, copied in. Finding 7 of the limits report adds that argument types are not checked at
components, and that a missing argument crashes the render instead of failing at check time.

## 2. Goals and non-goals

Goals:

* One definition of a component, used by any page or layout in the tree with no import line.
* Everything wrong with a call is found by `plume check` (and at `RouteTree.load`), never first at render.
* The agent-facing rule stays small: a component is a Plume file with defs; you call it by name.
* No new template syntax and no change to Kida.

Non-goals (left for later or other gaps): components shared across apps or published as packages;
components that read page data or set page state; styles or scripts owned by a component; hot reload of
component edits; Chirp single-page hosting (`PlumePages`) and `plume check FILE`, which have no tree.

## 3. Interface

### 3.1 Folder and files

```
store/
  _components/              flat, at the app root only
    card.plume              defines card
    panel.plume             defines panel, which calls card
  _layout.plume             may call card, panel
  page.plume                may call card, panel
```

* `_components/` is never a route folder. The router skips it, so it raises neither BNG-504 (bad URL segment)
  nor BNG-506 (not a route file). A `_components` folder below the root is BNG-530, not skipped silently.
* The folder is flat. A sub-folder is BNG-538. Files that do not end in `.plume` and dot files are ignored.
* A component file is a normal Plume file: `@plume 1`, a header with a title, and an `@layout` holding
  `{% def %}` blocks. It takes parameters, not data: `@data`, `@interactions` or `route` is BNG-531.
* The file stem is lower_snake_case (BNG-533) and must be the name of one of its defs (BNG-532).
  `card.plume` must define `card`. Other defs in the file are components too (helpers are not private).
* A component name is defined in one file only (BNG-534), and may not be a Kida global or reserved name such as
  `range`, `page` or `loop` (BNG-537).
* A component reads only its own parameters, other components, and Kida globals. Anything else is BNG-311.

### 3.2 Writing a component

```
@plume 1
title = "Card"

@layout
{% def card(title: str, tone: str = "calm", href: str | None = none) %}
<section class="card {{ tone }}"><h3>{{ title }}</h3>{% slot %}</section>
{% end %}
```

Parameters use Kida's def syntax. An annotation (`str`, `int`, `float`, `bool`, `list`, `dict`, `any`, with
`| None` for optional) turns on type checking for that parameter (section 6). A parameter with no annotation
is never type-checked.

### 3.3 Calling a component

In a page, a layout, or another component, just call it: `{{ card(title="Hi") }}` or
`{% call card(title="Hi") %}body{% end %}`. There is no import. A component may call itself (recursion) and
may call other components. Components may not call each other in a circle (BNG-536).

A page, layout or component may not define a name that is also a shared component, by `def`, `let`, `set`,
`export`, `capture` or an @data entry (BNG-535). The error names both places. Components and page names share
one namespace.

### 3.4 Python API and CLI

* `plume.components.ComponentCatalog.load(app_dir)`: parse and check the folder. `.components` maps name to
  `Component(name, file, module, params, line)`; `.issues` lists problems; `.new_environment()` returns a
  sandboxed Kida environment that can import the components.
* `RouteTree.load(app_dir, component_types="error"|"warn"|"off")`. `tree.catalog` holds the catalog. Catalog issues
  are `tree.issues`, so `check()`, `plume serve`, `plume build` and Chirp's contract check report them.
* `plume.page.analyze(text, path, components=catalog, component_types=...)`.
* `plume check DIR --component-types error|warn|off` (default error).

## 4. Compile behavior

1. `RouteTree._discover` skips `_components/`; `_load_files` loads the catalog first.
2. Catalog, per file: parse (Plume's own parser); reject data/interactions/route; scan tags with Kida's lexer
   (banned tags, def names); map each def name to its file; find which names each file uses from other files;
   find circles; build the Kida source of each component as imports + layout source.
3. The imports are one `{% from "components/<file>" import a, b %}` per file, written in front of the layout source
   **on the same line as its first line, with no newline**, so every line number Kida reports is still the .plume
   file line (offset by the layout's first line, as today).
4. A loader holds those sources (`DictLoader`, names `components/<file>`), so Kida pulls components in when it
   compiles the page. Each page, layout and component is compiled in its own sandboxed environment (Kida caches
   by template name, and every page is named page.plume.html) sharing that loader.
5. Names a page uses are found with the lexer: a NAME token that is a component name, not after a dot
   (`x.card`), not a keyword (`f(card=1)`), not after `def`. Only those names are imported.
6. The "banned tags" check runs on the file as written, so `{% from %}` typed by hand is still BNG-303.
7. Each file is compiled; Kida's call check (validate_calls) compares each call with the def signature across the
   import. Plume reclassifies its warning for calls to shared components:

   | Kida says | Plume code | Severity |
   | --- | --- | --- |
   | missing required: x | BNG-540 | error |
   | unknown params: y | BNG-541 | warning |

   Calls to defs written inside one file keep BNG-302 (warning), as before. Line numbers are file lines.
8. Layout checks (BNG-311 undeclared name, BNG-313 unused data) treat component names as local names.
9. `Page.template_source()` and `document_template()` use the source with imports, so `render_document` works.
10. Rendering is unchanged: `render_block`, `render_with_blocks`, partial swaps and out-of-band nav all work with the
    imports in front (verified on Kida 0.14.0).

## 5. Failure modes

| Code | When | Severity | Where it is reported |
| --- | --- | --- | --- |
| BNG-530 | `_components` below the app root | error | the folder |
| BNG-531 | component file has @data, @interactions or route | error | component file |
| BNG-532 | file has no def named like the file | error | component file |
| BNG-533 | file name not lower_snake_case | error | component file |
| BNG-534 | same component name in two files | error | the second file |
| BNG-535 | page, layout or component defines a name that is a component | error | that file, at the layout's first line |
| BNG-536 | components call each other in a circle | error | each file in the circle |
| BNG-537 | component name is reserved or a Kida global | error | component file |
| BNG-538 | sub-folder inside _components | error | the folder |
| BNG-540 | call omits a required parameter | error | the call, file line |
| BNG-541 | call passes an undeclared parameter | warning | the call, file line |
| BNG-542 | a name is called like a component, but nothing has that name | error | the call; hint suggests the nearest name or the file to add |
| BNG-543 | a value passed has the wrong type | error (warning in warn mode) | the call |
| BNG-544 | a value that may be none goes to a non-optional parameter | warning | the call |
| BNG-311 | component reads something that is not its parameter | error | the component file |

BNG-542 is found when the tree loads (analysis), not at render, and also in a tree with no `_components` folder (the
hint says which file to add). An unknown parameter (BNG-541) is only a warning at check time but still fails the
render, so `plume check`, which renders every listed URL, reports BNG-522 as well.

A hand edit to a component file needs a server restart, like every .plume file.

## 6. Type checking (optional)

Kida checks parameter names and counts, not types (limits finding 7: `badge(3, "x")` renders). Plume adds a check:

* Only parameters with an annotation are checked: `str int float bool list dict any`, each optionally `| None`.
  `list[str]` and `dict[str, int]` are checked by their outer kind only. Other annotations are not checked.
* Only values Plume can see are checked: literals (string, int, float, bool, none, list, dict) and names declared in
  @data (scalars, lists, dicts, records, and their optional forms). Loop variables, expressions and fields of
  records are not checked (limits finding 7, Kida's loop-variable types).
* A bool is not an int. An int is accepted where a float is declared. `any` accepts everything.
* none into a non-optional parameter is BNG-543. Optional data into a non-optional parameter is the warning BNG-544.
* Positional and keyword arguments are both checked.
* Mode: `component_types="error"` (default), `"warn"` (BNG-543 becomes a warning) or `"off"`. The same switch is
  `plume check --component-types`. Components that have no annotations are unaffected by any mode.

## 7. Tests

Written first, in tests/test_components.py, tests/test_components_calls.py and tests/test_components_serving.py:

* router: skips `_components/`; no route from it; a nested `_components` is an error.
* parsing: declared params and defaults; file must define its own name; no data; snake-case name; reads only params.
* calls: from a page, from a layout (with partial swap and nav block), from nested routes, defaults, escaping.
* checks: missing required prop is an error with the file line; unknown prop is a warning; CLI exit codes.
* nesting: component calls component; errors inside the inner component name the component file; circles; recursion.
* collisions: page def, page data, two component files, Kida global.
* missing component: caught at load, in a component, and with no folder.
* types: wrong literal, bool vs int, int to float, float vs int, list literal, positional, data names, none, optional
  data, unannotated, unseen values, warn mode, off mode, CLI flag, checks inside component files.
* trees without components behave as before; names that are not components are untouched.
* gallery sample (examples/routes/gallery): checks clean, renders layout, page and nested components, builds static
  pages, serves through Chirp with a partial swap.

The existing suite is unchanged and passes (with the known xfails). Tests run under a memory watchdog.

## 8. What Kida would improve

Needs no Kida change to work today. Wanted:

1. Structured call problems: `ComponentWarning` with fields (kind, component, names) instead of parsing "missing required:"
   from the message text, which Plume does now.
2. Argument type checks against annotations, including loop variables and record fields (the limits report's Kida gap).
3. The duplicate-binding error from the component-resolution PR (K-CMP-003) is complementary: Plume's BNG-535 stops a
   page def shadowing a component first, with a clearer message.
4. For the editor: a render mode that marks component calls, so a click can be mapped to the call site.

## 9. Left undone

* `plume check FILE` and Chirp's single-page loader (`PlumePages`) do not see `_components`.
* No hot reload of component edits.
* Text outside a def in a component file is ignored without a warning.
* No component-level documentation or catalog listing command yet (a `plume components DIR` command).
* Components cannot carry their own CSS or scripts; the page's layout owns styles.
* Record field and loop-variable types are not checked at call sites.

## 10. Decisions for Lawrence

1. Components live in one flat `_components/` folder at the app root, with no per-folder or nested components.
2. A component file's name is the component's name, and a component name can be defined only once across the folder.
3. Component files take parameters only, with no data, interactions or route of their own.
4. Calls need no import line; Plume adds it behind the scenes.
5. Component names share one namespace with page defs and data, so a collision is an error rather than a shadow.
6. A call that misses a required prop is an error, and an unknown prop is a warning.
7. Type checking is on by default as an error, but only for annotated parameters and values Plume can see, and it can be set to warn or off.
8. The missing-prop upgrade applies only to shared components; calls to defs inside one file stay warnings as today.
9. Components cannot read page data or state, only their own parameters.
10. Kida stays unchanged for now, with the structured-warning and type-check requests left as asks.

