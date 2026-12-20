# Share a component across a route tree

## 1. Why a catalog?

The Sunwell prototype copied the same header and composer into every chat
route. Fixing a label meant finding every copy. The Furatena prototype
kept a single snippet but needed a generator to paste it into the pages.

In a [route tree](../../SPEC.md#16-route-trees), put the definition in
`_components/` and call it by name. A standalone page remains self-contained.
Template imports and includes still produce BNG-303.

## 2. What a caller supplies

Pass data as arguments. A component can appear in several pages with
different contexts. Plume checks required arguments at the call site
and compares known types. A value computed at runtime still needs a
render check.

The catalog belongs to one tree. To see which public stylesheets a
component needs, use the separate [ownership report](../ownership.md).
The design notes below record the original implementation choices.
For a working catalog, see [the gallery](../../examples/routes/gallery).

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

A missing required parameter in a local definition is an error under
   BNG-302. The diagnostic points to the call in the page.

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

## 6. Which arguments can Plume check?

The [gallery home](../../examples/routes/gallery/page.plume) calls
`panel(heading="Picks", items=picks)`. The heading is a literal string.
The page declares `picks` as a list of strings. Both can be checked
against the definition before the page is rendered.

Plume checks shared and local calls where it can determine an argument's
type. It follows typed record fields, loop variables, simple assignments
and direct subscripts. Unannotated parameters and expressions whose
types remain unknown still need a render test.

A known mismatch produces BNG-543. A possibly absent value passed to
a required parameter produces BNG-544. Use `--component-types warn`
to report mismatches as warnings while migrating older pages.
`--component-types off` turns off the argument type comparison.
Neither setting supplies a missing argument.

## 7. Try a change

Run `plume check examples/routes/gallery`. In a scratch copy, remove
the title from the call to `card`. Check the whole directory again.
The error belongs to the caller, even though the signature lives in
[card.plume](../../examples/routes/gallery/_components/card.plume).

[Catalog tests](../../tests/test_components.py) cover how Plume resolves
definitions. [Call tests](../../tests/test_components_calls.py) cover
arguments and diagnostic severity. [Serving tests](../../tests/test_components_serving.py)
exercise the result through Chirp.

The [original design review](https://github.com/lbliii/plume/blob/adf8f0969aeb6d55842ed7955d11e0453d344cc9/docs/design/shared-components.md)
records the early limits on field checks and local definitions.
