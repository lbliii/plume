---
title: What survives an app rewrite?
description: We rebuilt a print desk from a Plume graph, then checked which sentences in the manual still held up.
weight: 110
---

Our guide said the overview listed jobs alphabetically. The sample data looked right in every reference image. All three builders got it wrong.

Pressroom is a small app for a risograph studio. It tracks print jobs and paper stock. We wanted to know whether an agent could rebuild it from a description of its behavior and design, and whether we could still trust the documentation afterward.

**32 of 34 checkable statements survived each first attempt.** The other two described the order of jobs and paper on the overview. Another 29 sentences remained open for review throughout the experiment.

## A screenshot that could settle the question

Our sample jobs happened to be in alphabetical order when we entered them. The same screenshot could support two different explanations of how the queue worked.

We renamed an earlier job to *Woven Light*, leaving *Sunday Market flyers* farther down the queue. The release and the rebuilds now disagreed.

| Position | Released desk | First rebuilds |
| --- | --- | --- |
| First | Sunday Market flyers | Woven Light |
| Second | Woven Light | Sunday Market flyers |

The mistake was ours. The design brief told the agents to order by ID. The released app orders by title and paper name. The graph flagged extra ID reads on the overview. The renamed job showed why that difference mattered to a reader.

Of five views of the overview, only one distinguished those explanations. An empty queue gave us no evidence. Showing the same already-sorted records at three widths gave us no more.

## What we gave the builders

Three independent agents using the same model each built the entire app. We supplied a graph of routes, forms, data dependencies and expected behaviors, along with sample records, design rules and measured page landmarks. Two agents also saw six reference images. The third worked without images. None received the app’s source, stylesheets or vector artwork.

The two builds with images averaged 95.8% foreground pixel agreement on first submission. We corrected the two sort clauses in each build and left the visual work alone. Agreement rose to 96.2%. The build without images reached 87.9% after the same correction.

We compared full pages at identical coordinates in Chrome on macOS, including tablet, empty and changed-record views the builders never saw. A pixel counted as foreground if either rendering differed from the ivory paper by more than 16 levels in any RGB channel. A match allowed 16 levels per channel. Each view had equal weight. The high scores tell us how closely the pages looked alike. They missed a difference that mattered to the person picking the next job.

## How a sentence found its evidence

We used the original README and wrote six short guides before running the comparison. They contained ordinary Markdown, with no claim IDs or links to test cases. Patitas parsed the paragraphs. A Plume prototype used sentence patterns, navigation labels, links and route names to find evidence in the application graph and in observations from a running desk.

For example, “The copies field ranges from 1 to 5000” follows the Jobs link in the guide. The checker found the copies input on that route and compared its minimum and maximum. That checks the form. Verifying that the server rejects an out-of-range submission takes a separate request.

For sorting, we supplied deliberately out-of-order records to the running app. For storage, we opened a temporary database, added sample records and restarted the desk. The rules and the Pressroom probes were written by hand. Linking each sentence to the resulting evidence was automatic.

| Source | Prose sentences | Supported on the release | Still needs review |
| --- | ---: | ---: | ---: |
| Original README | 23 | 5 | 18 |
| Six new guides | 40 | 29 | 11 |
| Total | 63 | 34 | 29 |

The difference between the README and the guides matters. We wrote the new guides for this experiment. The README includes project history and setup advice that a route graph cannot establish. Even a sentence as simple as “Stock never goes negative” demands more than observing a few successful requests. The prototype left it open.

## What changed after a rewrite

We kept the documentation fixed and repeated the comparison against several versions of Pressroom. Each run started from the released desk’s documentation cache.

| Version | Supported out of 34 | Pages rebuilt out of 7 |
| --- | ---: | ---: |
| Two earlier builds with different interface text, each | 30 | 2 |
| Three independent first attempts, each | 32 | 1 |
| Same three after correcting the brief and queries, each | 34 | 0 |
| A copy with five deliberate changes | 29 | 3 |

The earlier interfaces changed headings and buttons. In the last run we changed a heading, a button, the copy limit, a sort order and a missing-record response. The checker caught all five. That small control gives us a way to detect a cache that simply approves everything.

## What work did we actually save?

A full build read and parsed all seven Markdown files, linked and checked the sentences, rendered HTML and wrote each page and its evidence report. The incremental build read the same files and reused a page when its source and the facts it depended on were unchanged. We compared the outputs byte for byte on every run.

| Median on the corrected rewrites | Full build | With reuse |
| --- | ---: | ---: |
| Documentation with evidence ready | 3.22 ms | 0.30 ms |
| Including a fresh app graph and live probes | 33.41 ms | 31.36 ms |

The documentation stage took about **91% less time**. The complete run took about **6% less**. One corrected build was slower end to end with reuse. On the uncorrected builds the pooled median also went up slightly, from 38.42 to 39.05 ms. Reading the application and gathering fresh evidence dominated the work.

We used free-threaded CPython 3.14.8 with the GIL off. We alternated build order, discarded two warm-up pairs and pooled equal numbers of runs per rewrite. Each version contributed 60 pairs with evidence ready and 12 pairs with fresh evidence. These are local, warm-process measurements for a small app. They exclude model inference, writing new prose, browser screenshots and deployment. [Inspect the measurements and checked statements](https://github.com/lbliii/plume/blob/master/docs/experiments/pressroom.json).

## What we would keep

The most useful thing to preserve was the small example that could prove the manual wrong. When a query changes, we want to know which examples to rerun and which sentences deserve an editor’s attention. Repeating every probe still costs most of the time. The next experiment is to choose probes from the graph and compare their findings against a complete run, counting every stale claim that slips through.

This is a research prototype on one application. The claim checker is experimental and is not part of the published Plume CLI. For the edit tracing available today, try [reviewing two edits](/docs/review/).
