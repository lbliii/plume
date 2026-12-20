# Which pages need this stylesheet?

In [Field notes](first-edits.md), the home page links to the journal entry.
Only the entry draws an elevation chart. Does the home page need to download
the chart's CSS?

Run these commands from a checkout. Use a fresh directory for each output.

```sh
plume owners site/fieldnotes --html > owners.html
plume owners site/fieldnotes --out suggested
plume analyze suggested --html > costs.html
plume build suggested dist --optimize
```

Open `owners.html` and find `elevation.css`. Plume traces the selectors to
`_components/elevation.plume` and the component to `/field`. Look at
`dist/index.html` and `dist/field/index.html`. Only the second document
links the stylesheet. Both retain the paper styling they share.

## Read a proposal

An owner is a component that needs an asset. Plume can leave that asset
off routes that never reach the component. For a local document site
with fixed public routes, try `plume owners app --json > owners.json`.
The report gives reasons, source and asset digests, affected routes and
one-based line and column numbers. The command renders pages without
running JavaScript or importing application handlers.

Follow a suggestion back to its evidence.

1. **Find the marker.** A class, ID or data attribute appears in the
   rendered app. One component defines it. Plume follows nested and
   conditional calls and checks that the marker never appears outside
   those routes. A script adding the class elsewhere counts against the
   match. An owner used everywhere saves no requests.
2. **Read every selector.** For `.chart, .caption`, both alternatives
   need positive evidence. A marker inside a pseudo-class doesn't suffice.
   Plume uses tinycss2 to examine rules inside media, container and support
   queries. A single global rule can keep the whole file shared.
3. **Look for mixed responsibilities.** If half the rules belong to the
   chart and half to the site header, the report can locate the boundary.
   The file stays together. Moving a rule by hand can change the cascade.

## Why scripts need a separate decision

Plume uses esprima2 to inspect classic scripts. It follows literal DOM
queries, simple constant query wrappers, top-level calls and handlers.
An early return when a selector is missing can guard a feature without
telling you who owns it. Dynamic lookups, unknown calls, global writes
and references from other scripts can rule out a suggestion.

Script evidence appears even when you stage only styles. After reviewing
the evidence, use `plume owners app --include-scripts --out reviewed`
to include eligible scripts in the policy preview and staged manifest.
Check event handlers, evaluation order and alternate states in a browser.

## What changes on disk?

`--out` stages the editable public sources, bound data and declared
assets. Only the manifest changes. Explicit owners take precedence.
Plume validates the staged site and recomputes the delivery plan.
A plain build keeps the original order. An optimized build applies its
own size and reference checks. Inspect [the delivery report](analysis.md)
to see what it accepted.

An inferred owner becomes an ordinary declaration once saved. After a
component or asset changes, rerun inference from the original sources.
Files over 2 MiB are skipped. Indirect calls, shadowed names, runtime DOM
changes, CSS transforms and consumers outside the project can all hide
a dependency. Sites with live data, posts or dynamic routes need a
different delivery policy.

## Check the result against Gilded

Start with a copy of the [converted app](migration.md#reproduce-gilded)
using the [delivery adapter](../tests/fixtures/gilded/convert.py).
Remove only `delivery.owners` from the copy and repeat the analysis with
`--include-scripts`. Compare the manifest and optimized files with the
reviewed app. Both reader modules belong to the guides component. Four
other assets stay shared. In the unsplit fixture, the report finds the
guide code within the theme and navigation files and keeps both intact.
