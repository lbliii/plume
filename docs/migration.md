# From a prototype to a multi-page app

Use `plume split` for a reversible single-page design. Use `plume migrate` to turn
contiguous, uniquely keyed `data-page` siblings into native Plume routes.
Migration creates a separate app. It keeps shared components, a common
layout, one data file for each declared collection and a small page per URL.
Every full page request renders one view. Direct URLs work without JavaScript.

A standalone page's named blocks have no automatic owner after the page
becomes several routes. Both planning and generation reject these sources
before writing. Use [split](roundtrip.md#named-blocks) to retain the
page's fragment API, or explicitly design the route and layout blocks
before moving to a multi-page app.

## Plan first

```sh
plume migrate tests/fixtures/gilded/website.plume
plume migrate prototype.plume --policy routes.json --out app
plume check --strict app
plume journeys app --to /docs/check
plume serve app
plume build app public
```

Omit `--out` for a read-only plan. Inspect the proposed paths, their reasons,
owners, unresolved targets and missing assets. A successful plan can still
have decisions outstanding. Generation requires an unused directory.
Use trusted public inputs. No JavaScript or host module runs during conversion.

* One initially visible view owns `/`. Other static views use their key.
* A direct loop over a typed record list produces a route for each stable key.
  Plume uses the slug of the record's group, falling back to the collection
  name. A group matching the key collapses to one segment. Changing the
  grouping during another import can change URLs, so pin public paths.
* A policy can supply a collection prefix or an exact path per key. Exact
  paths take precedence. Unknown overrides, ambiguous keys, duplicate paths
  and unsafe segments stop conversion. Paths use lowercase ASCII letters,
  digits and hyphens, starting each segment with a letter.
* Internal hash links become ordinary URLs. A section like `#guide/setup`
  becomes a fragment such as `/docs/guide#setup`. Plume promotes `data-place`
  and `data-anchor` to IDs and keeps existing local anchors. Simple Kida
  property expressions share a generated lookup. Unsupported expressions,
  missing targets and duplicate IDs require review. Legacy hashes at the
  site root redirect through a small browser script.

For example, a partial policy for Gilded is

```json
{
  "prefixes": {"guides": "docs"},
  "paths": {"enterprise": "/enterprise"},
  "tabs": {"start/evaluate": "Evaluate"}
}
```

A tab entry binds an unresolved fragment to one literal button in a static
view. Plume adds an ID and `data-route-tab`. The trusted client handles
tab selection. Never infer arbitrary clicks from labels. CSS, scripts,
client state and search need a host integration. The compiler accepts plain
JSON file bindings. Convert runtime inputs, state, posts, live subscriptions,
regions, kept state and non-root mounts explicitly.

## Reproduce Gilded

The source fixture omits the external artwork, fonts and brand kit. To run
the design with its trusted original assets, set `GILDED` to the folder
containing the approved website.plume, data, assets and kit directories.

```sh
python tests/fixtures/gilded/convert.py "$GILDED" app > routes.json
plume check --strict app
plume build app site
plume serve app
```

The Gilded adapter uses [a small policy](../tests/fixtures/gilded/policy.json).
It groups the three guides under `/docs`, binds the Evaluate tab, supplies
theme and motion files, fixes the standalone brand kit's back links, and
replaces the original hidden-page search with a template bound to the live
story and guide data. It keeps the original example results. A search hit
links directly to its page or section. The generic compiler contains no
Gilded paths, record names, hardcoded line numbers or private source hashes.

After migration, `plume assemble app app.plume-edit` and `plume review` operate
on the native files. Approve changes by rendered URL. Shared index and style
changes can affect every URL. The imported route set is fixed. When adding or
removing pages, regenerate from the maintained prototype into a fresh directory
and reconcile native edits. Preserve the original source for `fold`, which
applies only to single-page split projects.

## Public files and hosting

A migration policy lists public filenames in `files`. The ordered `styles` and
`scripts` lists reference those files. The importer accepts explicit UTF-8 CSS,
JS, SVG, HTML and JSON files beside the prototype, with simple filenames and
no symlinks. Include only public, reviewed resources. The importer does not
discover dependencies inside scripts or styles. Package nested dependencies
in the host adapter. The generated manifest selects the exact files from
`.public/` that both hosts expose at `/_site/`. Keep private data out of
those files and any rendered search index.

Serve the build at an origin root with directory indexes. Route navigation
uses full documents, including on Chirp, so page scripts initialize on every
load. The previous app's hash listeners and partial swaps do not run.
The host can opt into transitions through its stylesheet. The CLI checks
route identities, links, fragments and page content before writing a tree.
Run browser tests separately for visual fidelity and client behavior.
