---
title: When a faster benchmark disappears
description: Two edits to Plume’s snapshot exporter looked faster on their own. We put them together and timed them again.
weight: 114
---

One agent made Plume’s snapshot export look 8.24% faster. The next agent started with that version and appeared to save another 10.13%. We put the original and the final version side by side. The final version took **0.22% longer**.

The most useful thing our automated reviewer did that afternoon was refuse to keep either edit.

## What we were timing

Plume can scan an application and build a graph of its routes, data and templates. A snapshot turns selected facts from that graph into a portable description of the application. Building a graph and exporting one are separate jobs. A tool that scans a project once and exports it many times spends its time differently from a developer running a one-off command.

We used the same five inputs for both sides of each comparison. They included Plume itself, the [Next.js starter](/docs/replay/), Sunwell, Furatena and Elbysodic. Free-threaded CPython 3.14.8 ran with the GIL disabled.

## Can Plume improve its own graph?

We first profiled Plume while it scanned its own repository. Two things stood out. The Python reader visited the same syntax nodes three times. The exporter copied entire structures that it had just created. We gave one problem to each agent.

Sharing a traversal helped Furatena but won only two of six comparisons across the workload. We kept the existing reader.

The exporter had a better opportunity. When you ask for two snapshots, editing the first must leave the second untouched. That requires copying mutable data borrowed from the graph. If the exporter has just built a new list for you, copying that list again buys nothing.

We tested the distinction by deliberately sharing a list of diagnostics. A caller could edit one export and change the next. Plume rejected that version before timing it. The successful version copied borrowed values and reused the route traversal within each export. On Plume’s own repository, calls to `deepcopy` fell from 24,711 to 4,319.

| What the caller does | Time saved |
| --- | ---: |
| Export a graph already in memory | 40.65% across the five inputs |
| Build a graph and export it once | Under 1%, estimated from the two timings |

All five graph reports and snapshots matched their originals. That check can preserve a mistake too. For example, both scans missed 36 Furatena routes after its catalog settings moved. We handled that separately, comparing the recovered routes and 81 document policies with Furatena’s own request and permission logic.

[Read the first experiment and its measurements](https://github.com/lbliii/plume/blob/master/docs/experiments/self-improvement.md).

## Can Plume run the next round itself?

For the next experiment Plume launched two fresh Codex sessions per round. Each received the relevant source files, a profile and a summary of earlier proposals for that part of the code. We reviewed each diff before executing it. Plume decided which proposals to carry forward.

The evaluator alternated which implementation ran first over six pairs of fresh processes. An edit had to save at least 5% at the median and win at least five pairs. We also checked for slowdowns elsewhere, compared the exported evidence and ran the existing examples and tests for qualifying edits.

| Round | What happened |
| --- | --- |
| 1 | Neither proposal cleared the threshold. |
| 2 | Preparing lists before sorting views appeared to save 8.24% on export. |
| 3 | Changing how Plume counted node names appeared to save another 10.13% against round two. |
| 4 | Both agents declined to propose a change. |
| 5 | The discovery proposal fell short. The export agent abstained again. |

The first two apparent wins came from different pairs of runs. Adding their percentages would have given us a particularly misleading answer. In the direct comparison with the original, the combination won only three of six pairs. No proposed code from those five rounds went into Plume’s graph implementation.

We used all five rounds. Our definition of a plateau required two consecutive rounds where both agents supplied measurable changes and neither improved the result. An agent running out of ideas tells us very little about the speed of code it never tried.

## A second way to measure the same work

One change to discovery coincided with a 37.11% slowdown in export, even though the export code and the resulting evidence were the same. We wanted to know how much of a difference we’d see if both exporters worked on the very same object.

We built each graph once, alternated the two exporters on it and checked the result of every call. Over 24 pairs the combined changes saved **1.75%** at the median. The evaluator now requires this additional comparison before a promising snapshot change can become the starting point for another agent.

There’s a cost to being cautious. When we replayed the earlier successful optimization, the same-graph comparison showed a 41.26% saving. The full evaluator still turned it down. Construction measured 5.02% slower, just beyond the 5% limit. We kept the limit. Another run on a quieter machine could help separate measurement noise from a real construction cost.

[Inspect the round-by-round data and replay the decisions](https://github.com/lbliii/plume/blob/master/docs/experiments/rounds.md) without calling a model or checking out the downstream applications.
