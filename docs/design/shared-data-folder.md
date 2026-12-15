# Shared data folder and address state

Status: draft, built on branch `plume/shared-data-folder`. Gap 2 of 8 in the Plume roadmap.

## Why

Each `.plume` file can read JSON only from its own folder (`file = "x.json"`, BNG-228 stops `../`). An app that shows the same records in several places has to copy the file into each folder. The blog sample kept three copies of its posts. The Furatena prototype copies JSON into 28 files through a generator script. The copies drift, and the route checker reads different data depending on which copy a page holds.

The rule from Lawrence:

1. Each app gets **one read-only data folder** that every page can reference.
2. State that passes **from page to page lives in the address**: the URL path (route parameters, already built) and the query string (new here).
3. **Live data comes from the app itself**, not from the data folder.

This builds on the open item at the end of SPEC section 16 ("data shared across folders (file paths cannot leave the page's folder, so the samples copy some JSON)") and on the drafted proposal of a read-only shared data folder at the route-tree compile step.

## Interface

### The folder

    myapp/
      _data/                     the shared data folder; never a route
        posts.json               shared = "posts"
        site.toml                shared = "site"
        docs/sections.json       shared = "docs/sections"
      _layout.plume
      page.plume
      post/{slug}/page.plume

* The name is `_data/`, and it sits **only at the app root** (the folder passed to `RouteTree.load`, `route_app`, `plume check`, `plume serve`). A `_data/` lower in the tree is an error (BNG-550), so there is never a question of which one a page sees.
* The leading underscore matches `_layout.plume`: names that start with `_` are app plumbing, not URL segments.
* Sub-folders are allowed, to group files.

### File formats

* `.json` and `.toml`. Both parse with the standard library, strictly, with line-pointing errors.
* File and folder names use lowercase letters, digits, `-` and `_` (BNG-553), so every file can be written as a reference.
* Dotfiles are ignored. Any other extension is a warning (BNG-555) because no page can read it. A `.plume` file inside `_data/` is an error (BNG-554).

### Referencing data from a page

A new source key, `shared`, sits beside `value`, `file` and `input`. An entry still has exactly one source (BNG-208).

    [posts]
    type = "dict[str, Post]"
    shared = "posts"              # _data/posts.json or _data/posts.toml

    [post]
    type = "Post"
    shared = "posts"
    pick = "slug"                 # one entry, keyed by the {slug} route parameter

* The reference is the path inside `_data/` **without the extension**. A file can move between JSON and TOML without touching any page. Writing the extension is an error that shows the fixed spelling (BNG-246).
* `pick` works exactly as it does for `file`: one or more str inputs that route parameters fill, walking a nested object. Picked shared data also lists parameter routes for `plume check` and static builds, so links into `/post/{slug}` are checked against the real keys.
* Types are checked as for any other source. The declared type is the contract, so two pages can read the same file at different precisions, for example one as `dict[str, Post]` and one as `any`.
* A list page that needs every entry iterates the keyed object: `{% for p in posts.values() %}`. One keyed file then serves both the list and the detail page, and no list-shaped copy is needed.

### What stays the same

* `file = "x.json"` still reads from the page's own folder, for data that belongs to one route.
* `value = ...` and `input = true` are unchanged.
* Kida is unchanged. This gap needs no Kida work: shared values reach templates as ordinary context, already escaped by default.

## Compile behavior

* **When it loads:** once, at `RouteTree.load`, before any `.plume` file is analysed. Every file in `_data/` is parsed into an in-memory snapshot, whether or not a page reads it, so a broken file is reported even before a page needs it.
* **Checking:** each `shared` entry is checked against the snapshot during analysis (BNG-248, BNG-227, BNG-233), with the same rules and codes as `file` entries, and the error names the `_data/` file.
* **Caching:** the snapshot lives for the life of the `RouteTree` (one per `route_app`). Editing a file in `_data/` takes effect when the tree reloads. That's the same rule as editing a `.plume` file today, because both compile at load.
* **Read-only enforcement:**
  * Plume never writes to `_data/`.
  * Each render gets a **deep copy** of the shared value (or of the picked entry's parent). A template, a host or a test that changes what it was handed cannot change what the next render sees.
  * A shared entry cannot be passed in as an input (`PlumeInputError`), and it cannot be page state (`state = true` needs a literal value, BNG-224).
* **Memory bounds:** one file may be at most 8 MB, and the folder may hold at most 512 files (BNG-558, BNG-557). The snapshot is held for the life of the app, so the folder is meant for reference data, not bulk storage.
* **Symlinks:** a symlinked `_data/` is refused (BNG-551). Symlinked files and folders inside it are skipped with a warning (BNG-552), so data cannot escape the app.
* **Standalone files:** `Page.load(path)` outside a tree has no app folder, so `shared` entries fail with BNG-247 and a hint to check the app folder. `Page.load(path, shared=SharedData.load(app_root))` is the explicit way in.

## Address state (path and query)

State that one page hands to the next lives in the URL, so a link, a reload, a back button or a shared link all produce the same page.

* **Path:** `{param}` folders, as today. Parameters choose *which* record (`pick`), so `plume check` can list and check every address.
* **Query:** new. An input can opt in to reading `?name=value`:

      [page_no]
      type = "int"
      input = true
      query = true
      default = 1

      [compact]
      type = "bool?"
      input = true
      query = true

  * The allowed types are `str`, `int`, `float` and `bool`, each optionally nullable (BNG-244). A bool accepts true, 1, yes or on, and false, 0, no or off.
  * A query input needs a default or an optional type (BNG-245), because a link without the parameter must still render.
  * Every file in the route's chain (layouts and the page) sees the same query, including the nav block that is refreshed out of band during a partial swap.
  * A query input cannot share its name with a route parameter of that route (BNG-590), and `pick` cannot name a query input (BNG-243). Record identity stays in the path, where it can be listed.
  * Unknown query names are ignored at render time, so tracking parameters don't break pages. If a name repeats, the first value wins.
  * A value that does not parse for its type raises `PlumeQueryError`, and the Chirp host answers **400**, not 500.
  * **Link checking:** `plume check` now also checks the query part of internal links. A name that no file of the target route reads, or a value that would not parse, is a BNG-523 error.
* Not here: state that lives only in the browser between swaps, such as a composer draft. That's gap 7 (state that survives navigation).

## Boundary with live data

* `_data/` is a **build-time snapshot**: reference data, copy, menus, seed records and fixtures.
* Live values, such as run status, terminal output, presence, or anything a user or a process changes while the app runs, come from the app itself: `input = true` supplied by the host today, and the live data feed (gap 6) and form posts (gap 5) later.
* Nothing in this gap watches `_data/` for changes or pushes updates. A dev-server reload re-reads it. If a value needs to change without a reload, it doesn't belong in `_data/`.
* Hosts must not write into `_data/` as a way to publish live data. The snapshot would not see it, by design.

## Failure modes

Every failure has a stable code and points at a file. Route-tree codes point at the `_data/` file; page codes point at the `@data` line.

| Code | Where | When | Message gives |
|---|---|---|---|
| BNG-240 | page | `shared` is not a string | an example |
| BNG-241 | page | `query` is not true or false | |
| BNG-242 | page | `query` without `input = true` | how to write it |
| BNG-243 | page | `pick` names a query input | use a parameter folder |
| BNG-244 | page | query input of a non-scalar type | keep structure in `_data/` |
| BNG-245 | page | query input with no default and not optional | add one |
| BNG-246 | page | bad reference (extension, `..`, absolute, capitals) | the fixed spelling |
| BNG-247 | page | `shared` outside an app folder | check the app folder |
| BNG-248 | page | **missing key:** no such shared file | did-you-mean, or the list of shared names |
| BNG-227 | page | shared value does not fit the declared type | the `_data/` file and the type |
| BNG-233 | page | `pick` on a shared file that is not an object | |
| 404 | render | `pick` key missing for this URL | `_data/x has no entry 'k'` |
| 400 | render | query value does not parse | the name and expected type |
| BNG-550 | tree | `_data/` below the app root | move it up |
| BNG-551 | tree | `_data/` is a symlink | |
| BNG-552 (warning) | tree | symlink inside `_data/` skipped | |
| BNG-553 | tree | file or folder name cannot be referenced | a suggested name |
| BNG-554 | tree | `.plume` file inside `_data/` | move it to a route folder |
| BNG-555 (warning) | tree | unreadable extension | |
| BNG-556 | tree | **name clash:** the same name in two formats (`posts.json` and `posts.toml`), or names that differ only by case | keep one |
| BNG-557 | tree | more than 512 files | |
| BNG-558 | tree | **bad file:** invalid JSON or TOML, not UTF-8, unreadable or over 8 MB. Reported once at the file; pages that read it add no second error | the parser's message |
| BNG-559 (warning) | tree | shared file no page reads | |
| BNG-590 | tree | query input has the same name as a route parameter | |
| BNG-523 | check | link sets an unknown query name or a value that does not parse | accepted names |

A shared name never clashes with a page's own data names. The entry name in `@data` is what the template sees, and the shared file name only appears on the right-hand side.

## Test plan

These live in `tests/test_shared_data.py`, plus one HTTP test in `tests/test_routes_serving.py`.

* **Interface:** a layout, a list page and a picked detail page all read one file. TOML and nested names work. `_data/` never becomes a route. Picked shared data lists parameter routes. The blog sample has exactly one posts file.
* **Read-only:** changing a context dict does not reach the next render. An edit on disk is not seen until reload. A shared value cannot be passed in.
* **Failures:** one test per code above, including that a bad file is reported once and that a missing pick key is a 404.
* **Address state:** typed parsing, escaping of query text, layouts and the out-of-band nav seeing the query, a bad value raising `PlumeQueryError` and answering 400 over HTTP, the declaration rules, no shadowing of parameters, and query-aware link checks.
* **Regression:** the full existing suite, and `plume check` clean on all five sample apps.
* **Not done:** no fuzzing was added. The existing fuzz suites stay bounded at 150 examples.

## Decisions to confirm

1. The folder is `_data/` at the app root only, not `data/` or one per section.
2. Pages name a shared file without its extension, and JSON and TOML are both allowed.
3. `shared = "..."` is a new source key, rather than reusing `file` with a prefix such as `file = "@/posts.json"`.
4. The data is a snapshot loaded once per app start, with deep copies per render. There's no file watching.
5. The per-file and per-folder limits are 8 MB and 512 files.
6. Query values reach pages only through inputs declared with `query = true` and scalar types. Pages get no raw `page.query`.
7. Unknown query names are ignored at render time but are errors in `plume check` links.
8. A bad query value answers 400.
9. An unused shared file is a warning, not an error.
