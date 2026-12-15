---
title: Page format
description: Look up section order, typed data sources, named blocks and route-only features.
weight: 80
---

Version 1 files start with `@plume 1`. Write each section header on its own line. Use TOML for declarations and Kida for the layout.

| Section in order | Purpose |
| --- | --- |
| `@plume 1` | Set the required title and optional route or description |
| `@data` | Declare types, values, inputs and local state |
| `@layout` | Write HTML, template expressions, components and blocks |
| `@interactions` | Connect controls to actions |
| `@islands` | Declare a bounded interactive region in the [0.3 preview](/docs/preview/) |
| `@live` | Subscribe a hosted route to events |
| `@keep` | Retain fields or elements across partial navigation |

A minimal file needs only the header and layout. [Render a page](/docs/get-started/) shows a complete file.

## Pick one data source

| Declaration | Source |
| --- | --- |
| `value = 3240` | Literal in the page |
| `file = "products.json"` | JSON alongside the page |
| `input = true` | Host input or route parameter |
| `load = "run"` | Python loader in the 0.3 preview |
| `shared = "authors"` | Route tree’s `_data/authors.json` |

Use `type = "str?"` for optional text. Define records under `[types.Product]` and declare a collection with `type = "list[Product]"`. A state field needs `state = true` and an initial value.

## Render only a block

From the repository, supply a string to the signup page and request its status fragment.

```sh
plume render examples/signup.plume --block status --input message=Thanks
```

The result contains the status paragraph. The form stays outside the block. During a [review](/docs/review/), Plume also checks independently rendered blocks. Keep explicit extraction boundaries clear of named blocks.

[Full specification](https://github.com/lbliii/plume/blob/master/SPEC.md) · [Local bindings](/docs/interactions/)
