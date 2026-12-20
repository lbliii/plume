---
title: What survives an app rewrite?
description: A print job called Woven Light exposed a mistake in our instructions and two sentences we could no longer trust.
weight: 110
---

When we renamed a job in Pressroom, the job at the top of the print queue changed. When we made the same edit in three independent rebuilds, it stayed put.

Pressroom is a small application for a risograph studio. It keeps track of print jobs and paper stock. We’d given three agents a description of the application and asked them to build it from scratch. All three had followed our instructions. We’d given them the wrong rule.

## A screenshot that could settle the question

Our guide said the overview listed jobs alphabetically. By chance, we’d entered the sample jobs in alphabetical order. Sorting by title and sorting by the order of entry produced exactly the same screen.

We renamed an early job *Woven Light*. That put it after *Sunday Market flyers* in the alphabet, while its ID stayed the same.

| Position | Released desk | First rebuilds |
| --- | --- | --- |
| First | Sunday Market flyers | Woven Light |
| Second | Woven Light | Sunday Market flyers |

The released application sorted jobs by title and paper by name. Our brief said to sort by ID. Plume’s graph had flagged extra reads of the IDs on the overview. Renaming one record showed us what those reads meant to the person deciding which job to print next.

Of five views of the overview, only one could distinguish the two rules. The empty queue couldn’t tell us anything about order. Three different screen widths gave us three good looks at the same unhelpful sample.

## What we gave the builders

Each agent used the same model and built the whole app independently. We supplied a graph describing routes, forms, data dependencies and expected behavior, plus sample records, design rules and measurements of where elements appeared on the page. Two agents also got six reference images. The third worked without images. None received the source, stylesheets or vector artwork.

The two builds with images averaged 95.8% foreground pixel agreement on first submission. We corrected two sort clauses in each build and left the visual work alone. The score rose to 96.2%. The build without images reached 87.9% after the correction.

We measured full pages at identical coordinates in Chrome on macOS. The comparison included tablet, empty and renamed-record views that the builders hadn’t seen. We counted a pixel as foreground if either rendering differed from the ivory background by more than 16 levels in any RGB channel. A match allowed 16 levels per channel, and each view had equal weight. Those figures describe visual similarity. To check the sorting rule we needed the renamed record.

## How a sentence found its evidence

Consider the sentence “The copies field ranges from 1 to 5000.” A human reader follows the Jobs link, finds the field and looks at its limits. We tried to give a program enough information to follow the same path.

We took the original README and wrote six short guides before running the comparison. They were ordinary Markdown, without claim IDs or test links. Patitas parsed the paragraphs. A Plume prototype used sentence patterns, navigation labels, links and route names to connect each claim to the application graph or an observation from a running desk.

For the copies field, the prototype found the form and compared the input’s minimum and maximum. That establishes what the form declares. Whether the server rejects 5,001 copies takes a separate request.

For sorting, we supplied deliberately unordered records. For storage, we added records to a temporary database and restarted the desk. We wrote these probes and the matching rules by hand. The prototype made the links between sentences and evidence automatically.

| Source | Prose sentences | Supported on the release | Still needs review |
| --- | ---: | ---: | ---: |
| Original README | 23 | 5 | 18 |
| Six new guides | 40 | 29 | 11 |
| Total | 63 | 34 | 29 |

We wrote the newer guides with this experiment in mind. The existing README also covers project history and setup advice, which the route graph can’t establish. Even a short sentence like “Stock never goes negative” makes a stronger promise than a handful of successful requests can support. The prototype left it open.

## What changed after a rewrite

We held the documentation fixed and started each comparison with the released desk’s documentation cache. Of the 34 statements we could support on the release, **32 survived each first rebuild**. Both missing statements described the order of items on the overview.

| Version | Supported out of 34 | Pages rebuilt out of 7 |
| --- | ---: | ---: |
| Two earlier interfaces with different headings and buttons, each | 30 | 2 |
| Three independent first attempts, each | 32 | 1 |
| Those three after the sorting correction, each | 34 | 0 |
| A copy with five deliberate changes | 29 | 3 |

In the last copy we changed a heading, a button, the copy limit, a sort order and the response to a missing record. The checker caught all five. That was our control against a cache that simply returned yesterday’s answer.

## What work did we actually save?

A full build parsed all seven Markdown files, linked and checked the sentences, rendered HTML and wrote each page and its evidence report. The incremental build still read the files. It reused a page when its source and the facts it depended on were unchanged. We compared the outputs byte for byte on every run.

| Median on the corrected rewrites | Full build | With reuse |
| --- | ---: | ---: |
| Documentation with evidence ready | 3.22 ms | 0.30 ms |
| Including a fresh app graph and live probes | 33.41 ms | 31.36 ms |

The documentation stage took about 91% less time. Once we included gathering fresh evidence, the saving fell to about 6%. One corrected build was slower with reuse. For the uncorrected builds the pooled median rose slightly, from 38.42 to 39.05 ms.

We ran the comparison locally on free-threaded CPython 3.14.8 with the GIL off. We alternated build order, discarded two warm-up pairs and pooled equal numbers of runs per rewrite. Each version contributed 60 pairs with evidence ready and 12 pairs with fresh evidence. These warm-process measurements exclude model inference, writing new prose, screenshots and deployment. [Inspect the measurements and checked statements](https://github.com/lbliii/plume/blob/master/docs/experiments/pressroom.json).

## What we would keep

If we could keep just one fixture from this study, it would be the job whose title and ID sort differently. It gives an editor a cheap way to find out when the manual has gone stale.

Most of the time still went into observing the application. The next question for a documentation build is which observations to repeat after a particular change. A useful comparison would run the full set alongside the selected probes and count the stale sentences the shorter run missed.

The sentence checker described here was a prototype for one application. To try the edit tracing in the published Plume package, [review two edits in a field journal](/docs/review/).
