---
title: Publishing and delivery
description: Build static output, trace assets to their users, and measure what a build actually writes.
weight: 65
---

Publishing starts with a choice: build HTML and public assets, or serve pages through a Python host. Static output does not run server handlers. If your page needs requests, write access, or a live connection, start with [Running pages](/docs/running/).

## Build, then inspect

For a first build, [publish the reviewed journal to a local folder](/docs/routes/#build-and-open-the-site). Then [compare builds of the full Field Notes example](/docs/delivery/). The elevation chart uses a stylesheet on one route. Follow the asset to its source, inspect the proposed ownership, and keep ambiguous usage shared.

- [Find an asset’s owner](/docs/delivery/#find-the-owner).
- [Compare two builds](/docs/delivery/#compare-two-builds).
- [Measure file sizes and footprint](/docs/delivery/#measure-delivery). Output bytes are not browser transfer or latency measurements.

Only publish the content you mean to expose. Keep private data and draft projections out of a static export.
