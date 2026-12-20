---
title: Can a Python rewrite keep the rules of a Next.js app?
description: A password change looked successful in two apps. Comparing their writes caught a missing activity entry.
weight: 112
---

Imagine changing your password, seeing the success message, then opening your team’s activity log. The change is missing. A test that checks the message alone would accept this rewrite.

We deliberately removed the audit event from a Python example. The result still said the password changed. A comparison with the original Next.js handler caught the missing operation. It also caught a write targeting another user and a write after a rejection.

## Try the example without the original app

The [example directory](https://github.com/lbliii/plume/tree/master/docs/experiments/saas) contains a snapshot, generated tests, small Python validators and recorded observations. From a current Plume checkout with pytest installed, run the following.

```sh
python -m pytest -q docs/experiments/saas/test_replacement.py docs/experiments/saas/test_relationships.py
```

In a scratch copy of the directory, remove the confirmation check in `conftest.py`. Run pytest again. The failing example changes only the confirmation. The current and new passwords still differ and every field meets its length requirement.

## What Plume extracted

We used a [fixed revision of the Next.js SaaS starter](https://github.com/nextjs/saas-starter/tree/6e33e58b1e553a41fe22e6b941a7229a002de361). Plume read its source without starting the app. The snapshot groups related evidence under three headings.

| Question | Evidence in the snapshot |
| --- | --- |
| Where does this action belong? | Structure connects routes, views and actions. |
| Which rules govern the input? | Behavior records validation, comparisons and database dependencies. |
| What does the user submit? | Presentation describes form bindings and control attributes. |

Plume found seven validation schemas and generated 47 input examples. Three additional examples isolate the two password comparisons. We checked the decisions against the original validation wrappers and password callback in a separate, opt-in replay. Three other actions lacked a supported validation boundary. The snapshot lists those uncertainties for review.

The graph also raised a migration question. The team removal form submits a member ID as text. Its validator expects a number. The original wrapper rejected the numeric text in our replay. A faithful port can preserve that rejection. A product owner can instead decide that removal needs to work with this input and change the contract.

## Which operations happened?

We wrote eight scenarios around the original password handler and supplied simulated users, password checks and database operations. The handler checked the viewer before validating the form. A signed-out viewer with missing fields received an authentication failure. A signed-in viewer submitting the same form received an input error.

For a successful request, the handler targeted the current viewer and requested an activity entry when a team existed. Without a team it still requested the update. The Python example reproduced these decisions and call traces. The harness checks arguments at the database boundary. A real database transaction, a browser session and a full account migration remain untested.

## From recorded calls to a running account page

We then built [a runnable Plume, Chirp and Kida example](https://github.com/lbliii/plume/tree/master/docs/experiments/saas/password) using the saved snapshot as its only input from the original application. The snapshot supplied the form, field rules, comparisons and database columns. We supplied the missing policy by hand, including the viewer check, row selection and conditions for recording a team event. We already knew the earlier replay results.

Across the same eight scenarios, the decisions and affected rows agreed with the original handler’s requested operations. The reconstruction used local SQLite. A successful change updated only the signed-in viewer and invalidated that viewer’s sessions. With a team it also inserted one activity entry. Rejections left both tables unchanged.

Two questions went beyond matching the original. Could a rejected form avoid returning submitted passwords? Both comparison failures in the original returned submitted values in the handler state. The new page returned empty fields. Could an audit failure leave a password changed? We forced the SQLite insert to fail and verified that the password and sessions stayed intact. The original replay recorded an update request before the simulated failure. Its database stand-in cannot establish whether a real write committed.

### Where the two implementations diverged

We then tried 28 form shapes in each of four viewer states. All **104 scenarios using declared fields** matched on the decision and requested effects. These included a password with four emoji that together occupy eight UTF-16 units, errors in two fields at once and strings that look alike but use different Unicode sequences.

Eight more submissions included an unexpected viewer ID or an unrelated field. Both implementations turned away the anonymous requests. On the other six, the original ignored the extra field and continued. The local version rejected the request. The original still targeted the signed-in viewer. The stricter policy also rejects harmless metadata, a compatibility cost to consider before adopting it.
## Could a fresh agent recover the policy?

We gave a new builder a directory containing only an application snapshot. The brief asked for a local password change workflow using Plume, Chirp, Kida and SQLite. It provided no field names, business rules, previous implementation or expected results. We froze the build before scoring it.

This time Plume had followed the viewer from a verified session through the account lookup and into the update predicate. It also recorded the order of the checks, how the replacement credential was derived and when the team activity entry was required.

The first build got every decision and write target right. But its ten team entries used a null IP address. The original helper supplied an empty string when the caller omitted that argument. We taught the scanner to recognize this kind of default, then gave a second fresh builder the revised snapshot and the same brief.

| Across the same 112 requests | First builder | Second builder |
| --- | ---: | ---: |
| Decisions, credential changes and audit targets | 112 | 112 |
| Also matching the audit IP field | 102 | 112 |

The second build also agreed on the eight earlier scenarios. These are overlapping samples. Different agents wrote the two implementations, so the results alone cannot tell us how much the new field helped.

Both builders rolled back a password change when logging failed. The scanner saw two writes scheduled together with no explicit transaction boundary. It left rollback unknown. Both builders made the same choice in that gap. Only a real transaction comparison could establish whether the original behaves that way too.

[Inspect the builder brief, snapshots, frozen submissions and measurements](https://github.com/lbliii/plume/blob/master/docs/experiments/saas/independent-study.md).

## Could the whole starter travel?

Two fresh agents each received the same 158 KB snapshot and built a complete local app independently. Neither received the Next.js source, screenshots, previous password ports or scoring cases. Both chose the name Orbit. They also made the same five behavior changes.

Each build used Plume for the landing and pricing pages, Chirp for requests and Kida for the application shell and forms. Both reproduced the names of all 35 columns across the five application tables in SQLite. A browser could create an account, change the profile and password, sign back in, start a simulated trial and invite another person.

| What we compared | Cedar | Alder |
| --- | ---: | ---: |
| Page access for guests and signed-in viewers | 16/16 | 16/16 |
| API outcomes and selected effects | 16/16 | 16/16 |
| Server action outcomes | 54/57 | 54/57 |
| Same actions, also requiring matching writes, activity and session effects | 52/57 | 52/57 |
| Screens with every selected heading and named field | 7/8 | 6/8 |

**Each matched 84 of 89 observations** when we counted access, APIs and the stricter action comparison once each. The screen review is separate. So is the earlier password grid, where both matched all 112 decisions, credential-change flags and audit-presence flags.

Two invalid invitations produced the same rejection everywhere. The original handler had already inserted a user. Both Python builds left the database unchanged. Three removal requests differed because a browser sends the membership ID as text and the original validator requires a number. Both builders converted the text. A removal outside the team still affected no membership, but the builds reported success and logged the attempt.

One important difference was invisible to the handler score. The original dashboard disables the invitation form for ordinary members. Its server action accepts a member’s request. Both agents followed the handler and enabled the button. **A disabled control and a permission check are distinct facts.** Plume now records the control condition and nearby role comparison separately from server behavior. We left the builds and scores frozen.

This compares a selected set of requests with the pinned TypeScript handlers and middleware under controlled dependencies. The original database and Stripe were simulated. We did not compare pixels, production sessions or real payments. Treat the two apps as local experiments with synthetic data.

[Explore the snapshot, both builds and the replay](https://github.com/lbliii/plume/tree/master/docs/experiments/starter).

## Can Plume find disagreements before a rewrite?

Every new application snapshot now compares the evidence it can join. The checks run during both a normal export and a portable export. They use the static graph without running the application. The original blind inputs above remain frozen.

```sh
python -m plume snapshot path/to/app > snapshot.json
python -c 'import json; s=json.load(open("snapshot.json")); print(s["consistency"]); print(*s["review"], sep="\n")'
```

The pinned starter produced evidence for all four issues we looked for. We developed the rules with these examples in mind, so this is a regression benchmark. It cannot estimate accuracy on an unfamiliar app.

| What disagrees | What the snapshot can establish |
| --- | --- |
| Membership ID | An HTML form sends text to a strict number validator. |
| Signup | An awaited user insert comes before a lookup whose missing result rejects signup. Whether a transaction rolls back needs runtime evidence. |
| Invitations | The controls check for an owner. Plume found a viewer gate on the write and could not establish an equivalent owner check. A separate policy layer can change this conclusion. |
| Trial duration | Both price cards fall back to seven days. Their checkout action reaches a helper that requests fourteen. Live price metadata can replace the fallback. |

There was another discrepancy. The login form limits email to 50 characters while validation allows 255. A stricter UI can be deliberate.

Each entry in `review` gives a reason, source locations, a confidence label and a follow-up. The `consistency.coverage` section records how much evidence the checker could join. A form counts as compared when at least one name matches a handler or declared model, or a required input is missing from a statically readable form. Other checks have their own counts. Read zero findings alongside those counts and the snapshot gaps.

On Chirp projects, Plume follows literal Kida and Plume form targets, file-based page submissions, named actions, direct request reads and local dataclass-backed form declarations. It separates submit buttons that select an action from fields in the payload. It can also spot equal-looking limits that count differently. In Chromium, an emoji at the end of an otherwise full text input can exceed the browser limit when Python's `len` still fits.

The rule families vary by adapter. The Next.js comparisons use a trusted TypeScript compiler, resolved actions and supported Drizzle, Zod and Stripe patterns. Dynamic templates, indirect validation, external policy and transaction boundaries can remain unresolved. [Read the comparison guide](https://github.com/lbliii/plume/tree/master/docs/experiments/starter#automatic-consistency-review).

## Can Plume improve its own graph?

We pointed Plume at its own repository. Two agents used its performance profile to suggest changes. One proposal combined three walks of the Python syntax tree. The other reused data while exporting a snapshot. We also tried a deliberately broken export that shared a mutable diagnostics list.

The evaluator rejected the broken export when editing a snapshot changed the next one. It dropped the combined walk too. That version helped Furatena but won only two of six comparisons across the five projects.

The remaining proposal cut **snapshot export time by 40.65%** across Plume, the starter and three downstream apps. It won all six paired comparisons on free-threaded CPython 3.14.8. All five graph reports and snapshots matched their references. On Plume itself, the number of deep copy calls fell from 24,711 to 4,319.

The gain matters most when reusing a graph. For a fresh build and one export, the estimated saving was under 1%. Comparing against the same starting point also preserves existing gaps. The evaluator packages qualifying changes for review. Changing what Plume understands takes a separate correctness check.

A separate check exposed one of those gaps. Furatena moved its catalog settings, so Plume had lost sight of 36 route patterns. A follow-up change recovered them and 81 document policies. We compared the result with Furatena’s own request and permission logic before keeping the change.

[Read the experiment and replay the timing decisions](https://github.com/lbliii/plume/blob/master/docs/experiments/self-improvement.md).

## Can Plume run the next round itself?

We let Plume launch two Codex agents at a time for five rounds. Each received the current source for its assigned files, a performance profile and the results of its previous attempts. We reviewed the proposed edits before running them. Plume chose which changes advanced.

Seven proposals reached timing. Two snapshot changes looked promising independently, saving 8.24% and 10.13% against their respective starting points. Together they took 0.22% more time than the original. **Plume withheld both changes.**

The surprise was how easily an apparent win could disappear. Replaying both implementations on the same graphs showed just 1.75% savings for the combination. Plume now requires this additional comparison before a snapshot change can advance. The run used its full budget without establishing a plateau.

The gate can also reject a useful change. In a separate replay, the earlier optimization saved 41.26% on the same graphs but missed the construction time limit by 0.02 percentage points. The evaluator kept the original.

[Read the round-by-round results and replay the decisions](https://github.com/lbliii/plume/blob/master/docs/experiments/rounds.md).

## How much work did reuse save?

We generated both Python test modules from a fresh scan, then compared that path with loading the saved snapshot. Both paths produced byte-identical modules. Each timed run started fresh CLI processes. We alternated the order, discarded a warm-up pair and took medians over 12 pairs on free-threaded CPython 3.14.8 with the GIL disabled.

| Work | Rescan | Reuse snapshot |
| --- | ---: | ---: |
| Generate both modules | 415 ms | 174 ms |
| Generate and run with pytest | 609 ms | 369 ms |

Reusing an unchanged snapshot saved about **39% of elapsed time** through pytest. These times exclude the original action replay, building the Python port and model inference. Refresh the snapshot after changing the source.

The [reproduction guide and measurements](https://github.com/lbliii/plume/blob/master/docs/experiments/saas/README.md) distinguish the generated inputs from the handwritten scenarios. The snapshot and contract commands in this experiment require the development checkout of Plume.
