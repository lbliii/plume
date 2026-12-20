# Replay a Next.js form in Python

A visitor fills in a new password and types something different in the
confirmation field. Does the replacement app reject the request? Does it
leave the account alone? Those are two different checks. We started with
form rules and then compared the writes a handler attempted.

This directory contains three ways to explore the same workflow.

1. Run the generated form tests below. They use recorded inputs.
2. [Try the account page](password/README.md) to see a real SQLite write.
3. [Compare two independent builds](independent-study.md) to see what
   happened when a builder had to supply a missing default.

## Run the saved form tests

From the repository root, use Python with pytest installed. This step
requires neither Plume nor Node.

```sh
python -m pytest -q docs/experiments/saas/test_replacement.py docs/experiments/saas/test_relationships.py
```

The generated modules carry their own inputs. The fixture in `conftest.py` approximates the sampled validators. It is not a production validator or a complete implementation of Zod email semantics.

## Run the account page

[Start the local password change demo](password/README.md) to try the form, exercise real SQLite writes and compare the rendered decisions with the recorded scenarios. The app itself reads only the saved snapshot and its own local files.

## Regenerate the tests from the saved snapshot

Install the development checkout of Plume. These commands use only the saved snapshot and recorded observations.

```sh
kit=docs/experiments/saas
work=$(mktemp -d)
python -m plume contracts "$kit/snapshot.json" > "$work/cases.json"
python -m plume contracts "$kit/snapshot.json" --cross-field > "$work/guards.json"
python -m plume contracts "$kit/snapshot.json" --pytest > "$work/test_replacement.py"
python -m plume contracts "$kit/snapshot.json" --cross-field --pytest > "$work/test_relationships.py"
cmp "$kit/test_replacement.py" "$work/test_replacement.py"
cmp "$kit/test_relationships.py" "$work/test_relationships.py"
python tests/graph_saas_replacement.py "$work/cases.json" "$work/guards.json" "$kit/replay.json"
```

The last command compares a handwritten decision model with eight observed scenarios. Its inputs are the synthetic form and simulated viewer state. It also checks that the comparator detects three deliberately changed operation traces. No passwords, sessions or database connections are required.

## Compare the three snapshots

The [policy snapshot](policy-snapshot.json) adds automatically inferred viewer checks, credential checks, write conditions and transaction evidence. The earlier [snapshot](snapshot.json) stays unchanged for the original reconstruction. The current scanner and timing harness use the [final snapshot](rebuild/snapshot.json), which also resolves an omitted argument in the audit insert. [See the independent study](independent-study.md) for both fresh builds and the exact comparison procedure. The archived timings describe the original run. All three versions generate identical form tests.

## Repeat the source measurements

Use a clean [pinned checkout](https://github.com/nextjs/saas-starter/tree/6e33e58b1e553a41fe22e6b941a7229a002de361) as `SOURCE`, Node 24 and free-threaded Python 3.14. Keep the shell variables from above.

```sh
npm install --prefix "$work" --ignore-scripts --no-audit --no-fund zod@3.24.4 typescript@5.9.3
export PLUME_TYPESCRIPT="$work/node_modules/typescript/lib/typescript.js"
python tests/graph_saas.py "$SOURCE" --output "$work/scan.json"
python "$kit/benchmark.py" "$SOURCE" > "$work/timings.json"
node tests/graph_saas_oracle.cjs "$work/node_modules/zod" "$work/cases.json" "$work/guards.json" > "$work/verified.json"
```

The benchmark verifies that each fresh snapshot equals the saved data and that both test modules match byte for byte. The timing includes Python subprocess startup and excludes the comparisons. The graph score in `verified-saas.json` covers manually labeled relationships. Review its six gaps before relying on a migration. The independent Zod transcription reports deliberate rule changes in `verified.json`.

## Optional execution of the original handlers

This step runs two reviewed upstream files after checking their SHA-256 digests. It substitutes simulated dependencies and checks the requested writes. It cannot validate a real transaction. Only use trusted dependencies. Never use this harness as a sandbox for arbitrary application code.

```sh
node tests/graph_saas_replay.cjs "$SOURCE" "$work/node_modules" "$work/cases.json" "$work/guards.json" > "$work/replay.json"
cmp "$kit/replay.json" "$work/replay.json"
```
