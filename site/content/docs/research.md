---
title: "Plume research on preserving behavior during app rewrites"
description: "Compare a print queue and a password flow to see which business rules survived a rewrite and which needed a test."
weight: 105
nav_title: "Research"
---

When you [review an edit](/docs/review/), Plume can show you that the HTML changed on two routes. What if you replace every line of the application and still expect the reader to see the same result?

We tried that with a print desk and a subscription app. The most revealing checks were small enough to try yourself.

## Which print job comes first?

Three independent agents rebuilt the same print desk. The jobs looked right in the sample queue. Then we renamed a job. All three implementations put it in the wrong place, exactly as our instructions had told them to.

[Read the Pressroom study](/docs/pressroom/) to see how we traced the error back to the brief, and which sentences in the manual we could check after a rewrite. You can [inspect the statements and measurements](https://github.com/lbliii/plume/blob/master/docs/experiments/pressroom.json). The claim checker was a research prototype.

## Can a Python rewrite keep the rules of a Next.js app?

A password can change successfully while the team’s activity log stays empty. [Try the password example](/docs/replay/) to see what the forms, application graph and database calls each told us. You can run the first comparison without installing the original application.

For a larger test, we gave two independent builders a [snapshot of the whole starter](/docs/replay/#could-the-whole-starter-travel). They reproduced the same five differences. Some would be reasonable product decisions if made deliberately.

## Can Plume improve itself?

An earlier change made [snapshot export much faster](/docs/optimization/#can-plume-improve-its-own-graph). We then let Plume [dispatch agents for five rounds](/docs/optimization/#can-plume-run-the-next-round-itself). Two proposals looked fast enough to keep. Measuring them together changed the decision. The [experiment log](https://github.com/lbliii/plume/blob/master/docs/experiments/rounds.md) includes the raw timings and an offline replay.

The research scripts live in the development checkout. To try a change with the published package, [edit the Field notes masthead](/docs/review/#change-the-masthead) and see which pages would change.
