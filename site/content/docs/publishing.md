---
title: Publishing and delivery
description: Choose what to ship and check which files a visitor will receive on each route.
weight: 65
---

For a journal entry that changes only when you edit it, you can build the HTML once and serve it as a file. The reader can still follow links and open the elevation chart. If readers can submit corrections or see private notes, you’ll need [a host that can handle those requests](/docs/running/#with-a-host).

## Build, then inspect

First, [publish the reviewed journal to a local folder](/docs/routes/#build-and-open-the-site). Open an entry directly as well as through the home page. A visitor with a bookmark skips your navigation, so a broken direct URL can be easy to miss.

Before uploading the folder, look through the generated HTML. Values that a loader returned at build time can become part of the files you publish. Use public data for a public build, and keep drafts and reports outside the output directory.

## What does each route cost?

The full Field notes example has an elevation chart on the entry page. A visitor who only opens the home page has no use for the chart’s stylesheet.

[Find which component uses the stylesheet](/docs/delivery/#find-the-owner), then [compare the two builds](/docs/delivery/#compare-two-builds). Plume can [measure generated files](/docs/delivery/#measure-delivery) before you deploy. Once you have a server, use a browser’s network panel to check what a visitor actually downloads.
