# Inferring component owners

`plume owners` proposes which components need an existing stylesheet or script. It works on a local public document app with fixed routes. The default command renders the known routes without importing app handlers, executing JavaScript, or editing sources.

```sh
plume owners app
plume owners app --html > owners.html
plume owners app --json > owners.json
plume owners app --out suggested
plume owners app --include-scripts --out reviewed
plume analyze reviewed --html > costs.html
plume build reviewed dist --optimize
```

Use fresh, separate output folders. Each output contains the editable Plume snapshot, its bound sources and declared public assets. This projection excludes host code, secrets and unrelated files. Only the manifest changes. Explicit owners take precedence. Plain builds retain the full original file order. Inspect the delivery report to see whether the size and reference checks accepted a proposal.

## What the command checks

1. Find literal class names, IDs and data attributes in components, layouts and pages. Follow component calls from each route, including nested and conditional calls. A marker qualifies when it has one component source, appears in the rendered app, and never appears outside that component's reachable routes. Components reached everywhere cannot narrow delivery. Literal client additions such as `classList.add("selected")` also count against exclusivity.
2. Parse selectors with tinycss2. Check comma-separated alternatives independently. Each needs a positive component marker. An argument inside a pseudo-class supplies no positive evidence. A global rule, mixed owners or an unresolved alternative keeps the file shared. The report counts nested media, container and support rules by their contents.
3. Parse classic scripts with esprima2. Inspect literal DOM lookups, simple constant query wrappers, top-level function calls and handlers. A direct negated query in an if condition can guard behavior but supplies no ownership evidence. Unknown calls, dynamic queries, common global writes, unsupported scripts and references from other scripts can veto a suggestion.
4. Propose a whole file only when its units agree on one owner. A stylesheet is eligible for staging by default. JavaScript requires `--include-scripts` because a listener or global dependency can have effects outside its apparent component. The flag controls staging and the JSON policy preview. Script evidence is always visible.
5. Validate the staged projection and recompute its delivery plan before publishing the new directory. The optimizer separately follows the declared owner's route graph. Inference never proposes deletion.

The JSON report records source and asset digests, effective route sets, reasons and per-unit line and column evidence. Locations are one-based. In a shared asset, local candidates identify useful boundaries for review. They do not imply that moving a rule preserves cascade order or that moving a statement preserves evaluation order.

## Verification and limits

Treat the proposal as a reviewable snapshot. Rerun inference from the original sources after modifying components or assets. Once saved, inferred owners become ordinary explicit declarations. Check interactions and alternate states before shipping. Dynamic DOM construction, external consumers, indirect calls, script shadowing, CSS transformations and ambient host behavior can invalidate an otherwise plausible match. The parser skips files larger than 2 MiB. Sites using post actions, live subscriptions or dynamic routes need a separate delivery contract.

The Gilded exercise starts with the reviewed [delivery adapter](../tests/fixtures/gilded/convert.py). Remove only `delivery.owners` from a copy of the converted manifest, run the command with `--include-scripts`, and compare the staged manifest and optimized files against the reviewed app. Both reader modules map to the shared guides component. The other four assets stay shared. In the separate unsplit fixture, the report locates guide candidates within the theme and navigation assets. It preserves those files intact. That distinction matters when a stylesheet combines responsive overrides and common rules.

See [delivery analysis](analysis.md) for byte budgets and optional Chromium measurements.
