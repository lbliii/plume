---
title: Research
description: Experiments on what a page graph can tell us about edits, rebuilds and documentation.
weight: 105
---

Plume can already show which source files and rendered routes an edit changes for known inputs. Research asks a different question: how much of an application’s behavior can we check from that structure and from observations of the running app?

## Pressroom: what survives an app rewrite?

A print queue looked correctly sorted in the reference screenshots. Three rebuilds matched the visible order in the sample but followed the wrong sorting rule. Changing the sample data made the difference visible.

[Read the Pressroom study](/docs/pressroom/) for the rebuilds, the checks and their limits. The team wrote the rules and runtime probes by hand. The prototype linked selected documentation claims to that evidence; it did not verify the whole manual. This checker is not part of the published Plume CLI.

[Inspect the measurements and checked statements](https://github.com/lbliii/plume/blob/master/docs/experiments/pressroom.json).

## Can a Python rewrite keep the rules of a Next.js app?

A password change can look successful even when a team’s activity log is missing the event. [Replay the password change study](/docs/replay/) to see how generated form inputs and recorded operations caught different mistakes. You can run the Python example without the original application.

## The graph you can use today

[Review two edits](/docs/review/) in Field notes. A page heading changes one route; the shared masthead changes both. The review identifies the owning source and compares rendered output for the supplied inputs. It does not establish what happens for every input or prove browser and host behavior.

## Next question

Can the graph help pick which checks to rerun? The next experiment would compare graph-selected checks with a complete fresh run and count any stale claims the smaller run misses. It has not been run as part of this study.
