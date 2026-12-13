# Round-trip editing in Plume 0.2

Development preview. Work with trusted source and fresh output paths. No host
handler, packager or JavaScript runs during these commands. Each command prints
versioned JSON. A successful projection can still have route diagnostics.
Check those before shipping.

## Try the Gilded fixture

The case study includes the original website template and its two typed JSON
collections. Its external brand kit, art, styles, fonts and host scripts stay
outside the fixture. Start in the repository root.

```sh
plume map tests/fixtures/gilded/website.plume
plume split tests/fixtures/gilded/website.plume app
plume assemble app study.plume-edit
```

Open `study.plume-edit` in a text editor. Change “Publish one guide.” to
“Publish one page.” once. Keep the envelope and source markers intact.

```sh
plume review app study.plume-edit
plume review app study.plume-edit --owner pages.json --view publishing --out candidate
plume fold candidate restored
plume render restored/website.plume
```

The report names the changed source and every view whose rendered markup
changed. Without `--out` the review writes nothing. To stage, repeat `--owner`
and `--view` for every authorized change. Inspect the diff before integrating
it. A candidate contains the included sources and mapping only. Keep your
original application and host files. Reassemble from the candidate for a new
edit cycle.

Try changing the menu's accessible label. The owner becomes
`_components/shell_links.plume`, a child of `shell_header`, and every view is
affected. Editing a story-specific paragraph can also change the home page if
it reuses that field. Editing the shared story template can affect a subset of
the collection when a conditional selects a different branch.

## What the mapper knows

* Kida tokens mark template boundaries. Masked expressions preserve HTML tag
  positions even when an attribute contains quoted template expressions.
  Plume records half-open UTF-8 byte offsets, source lines, parents, inferred
  data arguments and concrete view keys. The split checks the compiled render
  against the input and checks that the original source can be recovered.
* Named definitions, headers, navigation, footers, dialogs, `data-component`
  landmarks and quoted `data-page` roots are eligible. A direct loop such as
  `{% for item in stories %}<article data-page="{{ item.id }}">…</article>{% end %}`
  stays together. One template owns all its records. Ambiguous names, overlapping
  views, unsupported loop shapes and mismatches between declared and rendered
  keys stop extraction. Use unique static IDs for repeated landmarks.
* Repeated tag and class combinations appear in `suggestions` with locations
  and owners. These are hints. Decide whether similar buttons or tabs have the
  same contract before extracting a shared definition.
* `split` creates ordinary `page.plume` and `_components/*.plume` sources with
  `.plume-map.json`. Keep the generated calls, signatures and definition markers
  intact. `fold` restores a standalone source folder for the original renderer.
  To change topology, edit that source and split into a fresh app.
* Gilded keeps one root URL and 15 hash views. Choosing new server routes,
  converting hash anchors or adapting the client router needs an explicit
  [migration](migration.md) with `plume migrate`. The host-relative `Valley.html` link remains visible as BNG-523
  in the route checker. The host provides that file beside its packaged HTML.
  Plume checks hash roots and ordinary IDs. Host-defined subfragments and
  interactions require browser tests.

## Existing apps and assets

```sh
plume assemble examples/routes/dashboard dashboard.plume-edit
plume review examples/routes/dashboard dashboard.plume-edit
```

An existing route tree keeps its nested layouts, pages, dynamic picks, shared
components and declared data. They appear once per file in the edit envelope.
Review renders enumerable URLs and checks Plume contracts. Only mapped projects
can use `fold`. A `.plume-edit` file is an editable source bundle. It cannot
run as HTML. Render the app through your trusted host for visual review.

For standalone imports, repeat `--asset site.css --asset site.js` at split
time. Explicit files travel under `.assets/` and return to their relative
locations on fold. On a native tree pass the same asset list at assembly
and review. Script or stylesheet edits require approval for all views.
Plume never guesses host dependencies or copies a whole project. An edit
bundle includes actual data values. Treat it as private source.

## Guardrails

The envelope binds to the source snapshot. Review regenerates source paths
from the current project and rejects stale snapshots, altered markers, changed
declarations, identity drift and new route diagnostics. It stages separate
sources and never merges conflicts or writes over an app. The digest checks freshness. Authenticate edits separately.

Impact means observed HTML differences for the current inputs. Shared shell
changes count against every mapped view. Alternate runtime state, hidden
branches, script behavior, CSS cascade, host authentication and arbitrary
rendered HTML are outside the guarantee. Use source review, strict checks
and browser tests together. No-op recovery preserves original bytes, including
UTF-8 characters and CRLF line endings.
