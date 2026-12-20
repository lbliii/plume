---
title: Plume documentation
description: Use a field journal to learn how Plume turns a page into HTML and checks which URLs an edit affects.
---

Imagine you’re correcting the title of a journal entry. The same words appear in the browser tab, the heading and a link on the home page. Which file would you edit? Which pages would you open afterwards to check your work?

The examples in this guide use a small journal called **Field notes**. You’ll write an entry, give it a URL and put the journal name in a shared header. Then you’ll change a few words and see exactly which pages a reader would see differently.

## Start here

If you have Python 3.14 or later, [render your first page](/docs/get-started/). The example fits in one file. Once it works, you can [add a home page and a shared header](/docs/routes/) without rewriting the entry.

If you’d rather see the result first, [replay two edits in the browser](https://lbliii.github.io/plume/#study). The demo uses reports from the same journal you can download for the [Offline workshop](https://lbliii.github.io/plume/docs.html#start).

## Use cases

| What are you trying to do? | Where to start |
| --- | --- |
| Give a template typed values and catch mistakes before rendering | [Pages](/docs/pages/) |
| Give each entry a URL or reuse navigation across a site | [Sites and routes](/docs/sites/) |
| Check whether a wording change affects more than one page | [Reviewing changes](/docs/review/) |
| Add a toggle, accept a form or refresh part of an open page | [Running pages](/docs/running/) |
| Export a site and find out why a page loads a stylesheet | [Publishing and delivery](/docs/publishing/) |

## Reference

Keep the [page format](/docs/format/) handy while you write. If a check fails, the [command guide](/docs/cli/) explains how to read its report. The [gallery](https://lbliii.github.io/plume/gallery.html) pairs each example with its source, and the [documentation catalog](/develop/) lists the available exports.

If you work from the development checkout, [follow a change through an application](/docs/graph/). The example starts with an unfamiliar run monitor and ends with a plan for dividing a new app between two agents.

## Research

[Browse Plume research](/docs/research/) to see what we learned by rebuilding applications from descriptions of their structure, behavior and appearance. In [Pressroom](/docs/pressroom/), a perfectly plausible screenshot hid a sorting mistake that only showed up when someone renamed a print job.
