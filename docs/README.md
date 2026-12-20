# Working on Plume

If you're here to build a page, start with the [guide](https://lbliii.github.io/plume/docs/).
This directory explains how the pieces fit together and records the
experiments behind them.

## Change a working site

Start with [two edits to Field notes](first-edits.md). Both change a few
words. One changes a single page and the other follows a shared component
onto every page. [How Plume works](architecture-guide.md) follows the same
edits through the reader, renderer and reviewer.

| What are you changing? | Where to start |
|---|---|
| A value, block or event in a page | [Format reference](../SPEC.md) |
| A button that opens a panel | [Local state](local.md) and [motion](motion.md) |
| A prototype you still need to recover as one file | [Round-trip editing](roundtrip.md) |
| A prototype whose views need their own URLs | [Route migration](migration.md) |
| A stylesheet that only one page uses | [Find its owner](ownership.md), then [measure the build](analysis.md) |
| A link that works in the HTML but fails on screen | [Browser checks](browser.md) |
| The public guide, gallery or examples | [Website build and checks](../site/README.md) |
| The distribution on PyPI | [Package release](publishing.md) |

## Investigate a change

The [graph tutorial](https://lbliii.github.io/plume/docs/graph/) follows a field to a live update.
The [engineering notes](design/application-graph.md) include commands for
repeating the studies, and the [follow-up log](design/application-graph-follow-ups.md)
separates observations from open questions. Use a development checkout for this work.

* **Can someone reconstruct an app from a description?** Start with
  [one account workflow](experiments/saas/README.md), then compare
  [two independent builds of the starter](experiments/starter/README.md).
* **What happens to the documentation after a rewrite?** Follow
  [Pressroom](https://lbliii.github.io/plume/docs/pressroom/) through two implementations.
* **Can the graph help improve Plume itself?** Compare the
  [first experiment](experiments/self-improvement.md) with
  [five rounds of proposals](experiments/rounds.md).

[Design notes](design/) record tradeoffs and early proposals. Check the
[format reference](../SPEC.md) for current syntax. When updating a study,
leave its original briefs, submissions and measurements intact so readers
can reproduce the comparison.
