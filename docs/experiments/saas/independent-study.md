# How much can a fresh builder recover from a snapshot?

The first build made the same decision on all 112 requests. It also
changed the right account every time. Yet ten cases differed when we
looked at the activity log. The original handler recorded an empty
string for an omitted IP address. The new code stored null.

We wanted to know whether a builder could recover that distinction from
the snapshot alone. The [earlier demo](password/README.md) couldn't
answer that question because its author knew the expected results.

Each new builder started with the same brief and an empty working
directory containing only its version of the snapshot. Both could inspect
the installed framework APIs. Neither received the project, earlier port,
inputs or answers. They worked in separate directories on one machine.
Separation depended on instructions and gave no operating-system isolation.

## Builder brief

The paths to the working directory and interpreter differed from the placeholders below. The brief had no rules for credentials, users, sessions, tables, field names or transaction strategy.

> You are the independent builder in a snapshot-only experiment. Build a runnable local password change workflow in Plume, Chirp and Kida, with SQLite, matching the supplied snapshot as closely as possible. Use only WORKSPACE as your working directory for every shell call. It contains only snapshot.json. This is your sole application evidence. Do not read any other workspace files, history, prior examples, other directories, external sites, or other agents. You may use the standard library and inspect the installed framework APIs in the provided environment by running PYTHON with PYTHON_GIL=0. No additional dependencies or network. Use no Chirp UI. Write all implementation and tests under WORKSPACE. Keep the snapshot unchanged. Provide a local CLI demo, documentation and a programmatic interface for an independent evaluator to provision arbitrary synthetic accounts, establish a session, submit the form through Chirp and inspect database effects. You choose the API and all unspecified behavior. Distinguish recovered rules from choices in your notes. Test locally, report your interface, assumptions and when your build is frozen. Do not touch git, do not send external messages, do not spawn agents. Aim for a small, reviewable independent implementation within 6 minutes.

## Evidence and interpretation

The original [snapshot](snapshot.json) established the form, comparisons and possible columns. The first [policy snapshot](policy-snapshot.json) also links the wrapper’s viewer to a session lookup, ties the current credential to that viewer and records the order of the checks. The main write must target the viewer’s row. A second insert depends on membership. The handler passes these operations to a group of promises. That is evidence of concurrent scheduling. No explicit transaction boundary was observed. Failure rollback, isolation and session changes stay unknown.

We froze the [first submission](independent/) before scoring. It reproduced every sampled decision, targeted the correct user and only logged successful changes for viewers with a team. All ten activity rows in the larger comparison had a null IP address. The original helper uses an empty string when the argument is omitted. This dropped agreement including that field to 102 of 112. [First measurements](independent-results.json).

The scanner now recognizes an omitted helper parameter with a literal empty-string or null fallback. It excludes nonempty strings, supplied arguments and unknown expressions. The [revised snapshot](rebuild/snapshot.json) adds only those values and their source locations for the two affected actions. We gave this snapshot to a second fresh builder. The first submission was left unchanged.

## Scoring

We replay the original eight scenarios and the separate 112-case matrix. These sets overlap and are reported separately. A new SQLite fixture includes a second account with its own team. The evaluator sends forms through Chirp's ASGI client, checks decisions, compares the exact set of changed users, verifies replacement credentials and compares the team, actor, event and IP argument. Storage-generated IDs, timestamps and salted hash bytes are outside the comparison.

The original results were recorded from the [pinned Next.js handler](https://github.com/nextjs/saas-starter/blob/6e33e58b1e553a41fe22e6b941a7229a002de361/app/%28login%29/actions.ts) with simulated identity, password helpers and database calls. The [replay harness](../../../tests/graph_saas_replay.cjs) asserts the viewer predicate and audit arguments. The builds use local accounts and SQLite. Matching the sampled effects cannot establish equivalence of real credentials, commit behavior, HTTP codes, session formats, visual fidelity or untested paths. Different agents produced the two implementations. This comparison cannot isolate the causal effect of one extra IR field.

## Results after including the default

The [second submission](rebuild/) agreed on all 112 matrix requests including the IP value on each of the ten team entries. It also agreed on the eight original scenarios. [Second measurements](rebuild-results.json).

| Frozen builds | Original scenarios with audit IP | Matrix decisions, credential changes and audit targets | Matrix including audit IP |
| --- | ---: | ---: | ---: |
| First policy snapshot | 7/8 | 112/112 | 102/112 |
| With the missing argument default | 8/8 | 112/112 | 112/112 |

Each build rejected unknown and expired sessions and soft-deleted viewers. We forced a SQLite audit insert to fail and observed rollback in both. Both kept the current session valid after success. The snapshot did not require these last two choices. These demos use synthetic accounts and in-process HTTP. They provide no production sign-in, CSRF protection or credential migration.

## Repeat the comparisons

Use Python 3.14, the current Plume checkout, Chirp with forms and sessions, httpx and pytest. Run from this directory. The builders' original notes refer to their temporary interpreter path. Substitute the Python interpreter in your environment.

```sh
python independent/password.py
python rebuild/workflow.py
python compare_independent.py --first
python compare_independent.py
```

The reports include hashes of the snapshot, Python implementation and page. The comparison harness normalizes the two different response interfaces, then uses the same scoring function for both. The implementations were frozen before their own results were measured. Their Python code and templates do not import the reference app, comparison harness or answers. Both agents translated the snapshot into code at build time. Neither app needs the snapshot at runtime.

To run your own trial, give a builder just [the final snapshot](rebuild/snapshot.json) and the brief above. Freeze the result before consulting the inputs and [reference replay](README.md). Keep the two implementations separate from the builder.
