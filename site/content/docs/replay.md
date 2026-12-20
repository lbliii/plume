---
title: Can a Python rewrite keep the rules of a Next.js app?
description: Two password forms showed the same success message. Following the database writes revealed what one of them had left out.
weight: 112
---

We removed one line from a Python version of a password form. You could still change your password. You could sign in with the new one. The first person likely to notice the missing line was a teammate looking for the change in the activity log.

We’d removed the audit event on purpose. We wanted to find out whether a test built from the original Next.js application could tell the difference. Comparing the operations the two handlers requested caught the missing event. It also caught two other deliberate mistakes, an update aimed at the wrong user and a write after a rejection.

## Try the example without the original app

The [example directory](https://github.com/lbliii/plume/tree/master/docs/experiments/saas) contains a saved description of the application, small Python validators, generated tests and recorded observations. From a current Plume checkout with pytest installed, run both test modules.

```sh
python -m pytest -q docs/experiments/saas/test_replacement.py docs/experiments/saas/test_relationships.py
```

To see what one test protects, make a scratch copy of that directory. Remove the password confirmation check in the copy’s `conftest.py`, then run the tests against the copy. Look for the case where only the confirmation differs. Every field meets its length limit and the new password differs from the current one. The failing case isolates the missing rule.

## What Plume extracted

We pinned [one revision of the Next.js SaaS starter](https://github.com/nextjs/saas-starter/tree/6e33e58b1e553a41fe22e6b941a7229a002de361). Plume read the source without starting the app. The resulting file, which we call a snapshot, gives three ways to look at the same form.

| Question | Where to look |
| --- | --- |
| Which page calls this action? | Structure connects routes, views and actions. |
| Which values does the handler accept? | Behavior records validation, comparisons and database dependencies. |
| What does the browser actually submit? | Presentation describes the controls and their bindings. |

The distinction mattered for team removal. The form submitted a membership ID as text. The validator expected a number and rejected the numeric text in our replay. A rewrite has to choose whether to preserve the rejection or convert the ID and make the form work. We needed to know about the difference before making that choice.

Plume found seven validation schemas and generated 47 input examples. Three more cases isolated the two password comparisons. We checked their outcomes by running the original validation wrappers and password callback in a separate replay. For three other actions the scanner couldn’t identify a supported validation boundary. It left those cases open for review.

## Which operations happened?

We wrote eight scenarios for the original password handler and supplied simulated users, password checks and database operations. Submit the same incomplete form twice and you can see the order of the checks. A signed-out visitor gets an authentication failure. A signed-in visitor gets an input error.

On success the handler asked to update the current viewer. If the viewer belonged to a team, it also requested an activity entry. The Python example reproduced those decisions and the arguments passed to the database. At this stage we knew which operations the code requested. Whether a real database committed them was still an open question.

## From recorded calls to a running account page

Our [first working account page](https://github.com/lbliii/plume/tree/master/docs/experiments/saas/password) used Plume, Chirp, Kida and SQLite. The saved snapshot supplied the form, field rules, comparisons and database columns. We filled in the viewer check, row selection and the conditions for a team event by hand. We already knew the results of the original replay.

In the same eight scenarios the decisions and affected rows agreed with the original handler’s requested operations. A successful change updated only the signed-in viewer, invalidated that viewer’s sessions and added an activity entry when a team existed. Rejected forms left both tables unchanged.

We also made two choices that deserve separate review.

- **What comes back after a rejection?** Both comparison failures in the original returned submitted passwords in the handler state. The local page returned empty fields.
- **What happens if logging fails?** We forced the SQLite insert to fail. The local password and sessions stayed intact. In the original replay we saw an update request before the simulated failure. A database stand-in couldn’t tell us whether a real transaction would have committed.

### Where the two implementations diverged

We tried 28 forms in each of four viewer states. All 104 submissions using only declared fields matched on the decision and requested effects. These cases included simultaneous errors in two fields, visually similar strings with different Unicode sequences and a password with four emoji occupying eight UTF-16 units.

The remaining eight submissions included an unexpected viewer ID or an unrelated field. Both applications turned away the anonymous requests. For the other six, the original ignored the extra field and proceeded with the signed-in viewer. Our version rejected the request. That stricter choice also turned away harmless metadata.

## Could a fresh agent recover the policy?

We wanted to separate what the snapshot said from what we remembered. We gave a new builder a directory containing just the snapshot and asked for a local password workflow. The brief named the Python stack but supplied no field names, business rules, earlier code or expected answers. We froze the result before scoring it.

By then Plume could follow the viewer from a verified session through the account lookup to the row selected for update. It also recorded the order of the checks, how the replacement credential was derived and when logging was required.

The first build got every decision and write target right. But all ten team entries used a null IP address. The original helper supplied an empty string when the caller omitted that argument. We taught the scanner to recognize this kind of default and gave a second builder the revised snapshot.

| Across the same 112 requests | First builder | Second builder |
| --- | ---: | ---: |
| Decisions, credential changes and audit targets | 112 | 112 |
| Also matching the audit IP field | 102 | 112 |

The second build also matched the earlier eight scenarios. Those samples overlap. Different agents wrote the two implementations, so we can’t attribute the improvement to the extra field alone.

Both builders rolled back a password change when logging failed. The scanner saw two writes scheduled together and no explicit transaction boundary. It left rollback unknown. The builders had independently made the same decision about a gap in the evidence.

[Inspect the brief, snapshots, frozen submissions and measurements](https://github.com/lbliii/plume/blob/master/docs/experiments/saas/independent-study.md).

## Could the whole starter travel?

We gave two fresh agents the same 158 KB snapshot of the entire application. Neither received the original code, screenshots, earlier ports or scoring cases. Both named their application Orbit. More interestingly, they made the same five changes to its behavior.

Each used Plume for the landing and pricing pages, Chirp for requests and Kida for the application layout and forms. Both reproduced all 35 column names across five tables in SQLite. In a browser we could create an account, edit the profile, change the password, sign in again, start a simulated trial and invite someone.

| What we compared | Cedar | Alder |
| --- | ---: | ---: |
| Page access for guests and signed-in viewers | 16/16 | 16/16 |
| API outcomes and selected effects | 16/16 | 16/16 |
| Server action outcomes | 54/57 | 54/57 |
| Same actions, also requiring matching writes, activity and session effects | 52/57 | 52/57 |
| Screens with every selected heading and named field | 7/8 | 6/8 |

Each build matched **84 of 89 observations**. We counted access, API results and the stricter action score once each. We scored the screens and the earlier password grid separately. Both builds matched all 112 password decisions, credential-change flags and audit-presence flags.

Two invalid invitations produced the same rejection everywhere. By the time it rejected them, the original handler had inserted a user. Both Python builds left the database unchanged. The other three differences involved the membership ID. Both builders converted the browser’s text to a number. A removal outside the team still affected no membership, but the builds reported success and logged the attempt.

A separate difference escaped the handler score altogether. The original dashboard disables the invitation form for ordinary members, while its server action accepts a member’s request. Both builders followed the handler and enabled the button. Plume now records the condition on the control separately from the role check it can find on the server. We left the original builds and their scores untouched.

We compared selected requests with the pinned handlers and middleware. The original database and Stripe were simulated. The results tell us little about real payments, production sessions or visual similarity. [Explore the snapshot, both builds and the replay](https://github.com/lbliii/plume/tree/master/docs/experiments/starter).

## Can Plume find disagreements before a rewrite?

The development checkout now checks for disagreements while exporting both ordinary and portable snapshots. Run the commands below against your application directory. Review the output before sharing it because it can contain project names, paths and business rules.

```sh
python -m plume snapshot path/to/app > snapshot.json
python -c 'import json; s=json.load(open("snapshot.json")); print(s["consistency"]); print(*s["review"], sep="\n")'
```

These checks read the static graph. We developed them with four issues in the pinned starter in mind. They found evidence for all four. The table describes what they established and what still needed investigation.

| Area | What the evidence says |
| --- | --- |
| Membership ID | The form sends text to a strict number validator. |
| Signup | An awaited user insert precedes a lookup that can reject the request. Rollback needs runtime evidence. |
| Invitations | The controls check for an owner. The scanner found a viewer check on the write but couldn’t establish an equivalent owner check. Another policy layer could supply it. |
| Trial duration | Both price cards fall back to seven days. The checkout helper requests fourteen. Live price metadata can replace the fallback. |

Another finding concerned login. The form limited email to 50 characters and validation allowed 255. An editor might choose that narrower limit deliberately. Each item in `review` includes source locations, a reason, confidence and a suggested follow-up so you can make that judgment.

Read `consistency.coverage` alongside the findings. A form counts as compared when at least one name matches a handler or declared model, or a required input is missing from a form Plume can read. Zero findings mean little if the scanner couldn’t connect the relevant controls to their handlers.

For Chirp, Plume follows literal form targets in Kida and Plume, file-based submissions, named actions, direct request reads and local dataclass-backed declarations. It distinguishes submit buttons that choose an action from fields in the payload. It can also flag length limits that look equal but count differently. An emoji can push a text input past a Chromium limit while Python’s `len` still fits.

The Next.js checks require a trusted TypeScript compiler and recognize specific Drizzle, Zod and Stripe patterns. Dynamic templates, indirect validation, external policy and transactions can remain unresolved. Finding the four cases we designed for gives us a regression check. It doesn’t measure accuracy on an unfamiliar project. [Read the comparison guide](https://github.com/lbliii/plume/tree/master/docs/experiments/starter#automatic-consistency-review).

## How much work did reuse save?

We generated the two Python test modules from the source, then generated them again from the saved snapshot. The files matched byte for byte. Each timed run used fresh CLI processes. We alternated the order, discarded a warm-up pair and took medians over 12 pairs on free-threaded CPython 3.14.8 with the GIL disabled.

| Work | Rescan | Reuse snapshot |
| --- | ---: | ---: |
| Generate both modules | 415 ms | 174 ms |
| Generate and run with pytest | 609 ms | 369 ms |

Loading an unchanged snapshot saved about **39% of elapsed time** through pytest. Once the source changes, take a new snapshot. These times exclude the original action replay, building the port and model inference. The [reproduction guide](https://github.com/lbliii/plume/blob/master/docs/experiments/saas/README.md) separates the generated inputs from the scenarios we wrote by hand.

## Can Plume improve its own graph?

Reusing a saved snapshot led us to look at the exporter itself. We found that it was copying lists it had just built. [See what happened when we removed those copies](/docs/optimization/#can-plume-improve-its-own-graph) and checked that callers could still edit each snapshot independently.

## Can Plume run the next round itself?

Plume then dispatched two agents at a time for five rounds. [Follow the two apparent wins that disappeared on retest](/docs/optimization/#can-plume-run-the-next-round-itself) and see why we changed how the evaluator measures performance.
