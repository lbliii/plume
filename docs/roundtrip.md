# Edit a prototype and recover the original file

Suppose an editor needs to change one line on the publishing screen.
The whole site lives in a single file. Do you edit the HTML, a template
shared by several screens, or a record in a collection?

The Gilded fixture has 15 views under one URL. You'll use `map` to find
their boundaries, `split` to extract components and `assemble` to read
the sources together. After the edit, `review` shows where the line came
from. `fold` puts the project back in the form its original renderer expects.

If your site already has a folder for each route, [start with assembly](#existing-apps-and-assets).
If you want to give each view its own URL, use [migration](migration.md).

Use trusted sources and fresh output paths. These editing commands return
versioned JSON. They leave host handlers and browser scripts alone. Check
route diagnostics separately before publishing.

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

The words live in `pages.json`. Only the `publishing` view changes.
A review without `--out` writes nothing. Compare the candidate with `app`
and the restored source with the original. A fresh split and fold with
no edits recovers the original bytes.

To stage a larger change, repeat `--owner` and `--view` for each file and
view you've agreed to change. Bring the reviewed diff back to the maintained
project. Keep the host files that sit outside the mapped sources. Start
your next edit by assembling a new draft from the accepted version.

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

## Named blocks

`map` and `split` keep automatic landmarks and definitions that overlap a
`{% block %}` in `page.plume`. Warning BNG-525 names the skipped boundary,
source line and affected blocks. For example, a header around a `modes`
block stays in the page. Use `--owner page.plume` for edits to that header
or its block. Independent siblings can still become components. If every
candidate is skipped, the mapped page can still be edited and folded.

Explicit `data-component` and `data-page` boundaries that overlap a block
stop conversion before output is written. Move the boundary clear of the
block or remove the explicit extraction request. Splitting checks the full
HTML, the page's block names and each `render_block` result against the
standalone source. A block must render independently with the current inputs.

If an RC1 split moved a block into a component, `fold`, `assemble` and
`review` reject that mapping. Start from the standalone source. If edits
exist only in the old project, use RC1 to fold a trusted copy first, then
inspect the recovered source. Split into a fresh directory and assemble a
new draft. Review the new owners before staging edits.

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

## When a review stops

If someone changed the sources while you were editing, assemble again
and transfer your edits. Review checks the draft against the current
project. It refuses altered markers, changed declarations, different
view identities and new route diagnostics. It leaves conflict resolution
to you. A matching digest tells you the source is current. You still
need to know who sent the edit.

Impact includes independent block output even when the full HTML stays
identical. A standalone block is callable from every hash view, so changes
to its output require approval for all mapped views, as do shared shell
changes. Native apps compare page and layout blocks per enumerable URL.
Checks use the current inputs. Alternate runtime state, hidden
branches, script behavior, CSS cascade, host authentication and arbitrary
rendered HTML are outside the guarantee. Use source review, strict checks
and browser tests together. No-op recovery preserves original bytes, including
UTF-8 characters and CRLF line endings.
