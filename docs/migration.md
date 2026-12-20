# Give each view its own URL

A link to `#guide/setup` only works if the page knows how to open a
guide and scroll to its setup section. With a route like `/docs/guide#setup`,
the server can send the guide directly and the browser can find the section.

Use `plume migrate` when a prototype has a group of adjacent `data-page`
siblings with unique keys. It creates a separate app with one common
layout, shared components, a file for each declared collection and a
small page per URL. Readers can follow those URLs with JavaScript off.

**Check for named blocks first.** A host that requests a standalone
fragment by name needs to know which new route serves it. Migration
stops before writing when the source defines blocks. Choose their route
and layout explicitly, or use [split](roundtrip.md#named-blocks) to
preserve the existing fragment API and recover the original file.

## Plan first

```sh
plume migrate tests/fixtures/gilded/website.plume
plume migrate tests/fixtures/gilded/website.plume --policy tests/fixtures/gilded/policy.json
```

Both commands leave the prototype untouched. Compare the suggested paths
with and without the policy. Look for unresolved targets and missing
assets even when the command succeeds. The planner reads public inputs
without running JavaScript or host modules.

When you've resolved the plan for your own prototype, run
`plume migrate prototype.plume --policy routes.json --out app` with an
unused output directory. Check the result with `plume check --strict app`.

## How paths are chosen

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

This example extends the Gilded policy. It gives the guides a common prefix, pins one public path and names the control for a fragment.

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
plume build app public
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
