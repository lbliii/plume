# Change a password in the reconstructed account page

This demo starts with the [first saved snapshot](../snapshot.json).
Try a mismatched confirmation, then a valid change. The first request
lets you inspect the form rules. The second lets you check which account
changed and whether an activity entry appeared.

The app runs from local files with SQLite. You can leave the Next.js
project, Node, the generated tests and the scenario files out of the
runtime. The Python adapter fills in policies the snapshot left open.

The author had already seen the original handler's results. To see what
builders recovered without those answers, read the [independent comparison](../independent-study.md).

## Run locally

Use Python 3.14 with the Plume development checkout and Chirp installed. From the Plume repository root, in an isolated virtual environment, run the following.

```sh
python -m pip install . 'bengal-chirp[forms,sessions]==0.15.1' 'bengal-pounce==0.11.1' 'kida-templates==0.15.0'
cd docs/experiments/saas
python -m password
```

Choose a throwaway demo password of 8 to 100 characters. Open [the local demo](http://127.0.0.1:8000/), sign in, then change it. The previous password and existing sessions stop working. Stop with Control-C. Each run uses a fresh temporary SQLite database. Keep this single-account HTTP demo on loopback. It has no production identity provider or recovery flow and cannot import existing credentials. Use a dedicated browser profile and an unused local port.

## What came from the application graph?

| Evidence in snapshot.json | How the reconstruction uses it |
| --- | --- |
| Security page, GET path and action binding | Select the supported form and route. The host chooses POST on the same path. |
| Three password controls and their order, required flags and bounds | Render and validate from one contract. The layout, labels and autocomplete hints are new. |
| Two comparisons | Reject password reuse and mismatched confirmation. Test field length in UTF-16 units to match JavaScript. |
| Read dependencies and write columns | Require the reviewed tables and columns before starting. Bind fixed parameterized SQL. Snapshot text never becomes SQL or executable template code. |

The adapter supports this workflow only. It checks that the snapshot fits its reviewed shape and refuses missing comparisons, unsupported controls and changed write targets. A test changes the minimum lengths in both projections and checks that validation changes. The original snapshot cannot prove the identity predicate, verify a password, choose audit conditions, define transaction boundaries or prescribe session invalidation.

## What did the host choose?

- Resolve an opaque, expiring session before parsing the form. Accept only the viewer’s own active account. Require a session-bound form token, reject duplicate or extra fields, check the current password, then apply the comparisons. Never repopulate password fields.
- Use a fresh salt and the standard library’s scrypt implementation. Keep at most two derivations running at once. The [OWASP password storage guide](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#scrypt) documents this parameter set.
- Derive the replacement outside the write lock. In a single transaction check the session again, compare the original stored hash, update only that user, append the team event if membership exists and revoke that viewer’s sessions. The demo assumes at most one team per viewer. Audit failure rolls everything back. Added session writes belong to the host.
- Keep the sign-in helper separate from the snapshot action. It authenticates only the demo account. Tests enroll distinct accounts through the adapter to check isolation.

## Measure agreement

From the Plume repository root run the following with pytest installed.

```sh
python docs/experiments/saas/password_replay.py
python -m pytest -q tests/test_password_reconstruction.py
```

The comparison regenerates form inputs from the snapshot and reads the [recorded original decisions](../replay.json) only in the harness. It drives Chirp through ASGI, checks the rendered response, compares before and after database state, verifies the new credential and records request duration. Each scenario starts with a new database and a second, unrelated viewer. Reported times include actual hashing and SQLite for the request, exclude setup, and offer no speed comparison with Next.js.

All eight sampled outcomes and intended effects agreed. The authenticated success with a team changed one user and inserted one activity row. With no team it changed just that user. The two anonymous requests, malformed input, wrong current password, reuse and confirmation mismatch changed neither table. This compares normalized decisions and the target of each requested write. It does not compare identical response bodies, original HTTP status codes, UI pixels or commits in the original database.

For a separate comparison of rejected return values and an audit failure, follow the [source replay setup](../README.md) and append `--contrast` to its Node command. Use a separate output file. Both rejected comparison results carried at least one submitted value in the original handler state. The Python response echoed none. With a deliberately failing audit stub, the original handler requested a password update before the failure. This records a call, not a committed row. The Python test injects a failing SQLite trigger and checks the hash, log and sessions are unchanged.

## Probe the boundaries

Run the larger comparison from the Plume repository root. It uses the saved reference and no upstream code.

```sh
python docs/experiments/saas/grid.py
```

A separate set of 28 form shapes crosses four viewer states. Each group tries a member with a team, a member without a team, an incorrect current password and no session. The 26 shapes using declared fields include omitted values, minimum and maximum lengths, astral characters, whitespace, differently normalized Unicode and simultaneous errors. The two additional shapes submit an unexpected viewer ID or an unrelated extra field.

All 104 combinations using declared fields agreed on the normalized decision, intended viewer update and activity entry. Of eight extra-field combinations, both anonymous requests agreed. Six authenticated requests differed. The original continued with the known fields, always targeting the signed-in viewer on success. The local host refused extra fields before verifying credentials. This policy can also reject harmless metadata.

To regenerate the original observations, follow the [trusted source setup](../README.md) and run these commands from the Plume repository root. The optional Node step runs the two hash-pinned files with simulated dependencies. It outputs no submitted values. Use synthetic inputs only.

```sh
python docs/experiments/saas/grid.py --inputs > "$work/grid-inputs.json"
node tests/graph_saas_replay.cjs "$SOURCE" "$work/node_modules" "$work/grid-inputs.json" --grid > "$work/grid-reference.json"
cmp docs/experiments/saas/grid-reference.json "$work/grid-reference.json"
```
