# Rebuilding the same SaaS app twice

Two builders recovered every route in the starter. Each matched the
reference on 84 of 89 sampled requests when we counted both the response
and the selected database effects. The interesting cases were the other
five. For example, what happens to a newly created account if the
invitation turns out to be invalid?

Start with [the findings](#findings) to compare those choices. To repeat
the study, use the original input below. The [smaller account study](../saas/independent-study.md)
explains how we decided what to compare.

## Recover the exact input

The [frozen export](snapshot.json) is the only application artifact given to the independent builders. It covers the pinned [Next.js SaaS starter](https://github.com/nextjs/saas-starter/tree/6e33e58b1e553a41fe22e6b941a7229a002de361). See [the upstream license](UPSTREAM-LICENSE).

To regenerate the exact blind input, use [the original exporter](https://github.com/lbliii/plume/tree/a8773e6d84715758ea7faeaa7071ee4a8eccea9f) for these commands with the trust configuration described in [the earlier study](../saas/README.md). Point SOURCE at a clean checkout of that revision and set PLUME_TYPESCRIPT to the absolute path of TypeScript 5.9.3's lib/typescript.js outside that checkout.

```sh
python -m plume snapshot --portable "$SOURCE" > /tmp/starter.json
cmp /tmp/starter.json docs/experiments/starter/snapshot.json
```

This opt-in export adds structural model hints, behavior flow hints and presentation hints to the ordinary static snapshot. They come from a single compiler pass over source, without running application modules. An entry point and its statically resolved imports supply the file scope. Flow records include source locations, partial branch predicates, calls, filters, redirect paths, event names and selected database writes. Public labels, links and pricing fallbacks help reconstruct screens.

Review the export before sharing it. Short headings, field names, model names, paths, enum members and other identifiers can disclose private information. Omitted expressions and dynamic values are unknown. A source-order list does not establish runtime order, reachability, authorization, rollback or completeness. There is no JavaScript, SQL text, styling, migration script, live provider, populated database or original application implementation in the snapshot.

## Whole-app reconstruction study

[Cedar](cedar/) and [Alder](alder/) each started with a separate copy
of the 157,954-byte export. We asked each fresh agent to build the whole
application in Plume, Chirp and Kida with SQLite and simulated providers.
They could inspect installed framework APIs. We supplied no application
source, screenshots, previous conversation, scoring scenarios or access
to the other submission. Network use and new dependencies were excluded.

The agents worked in separate directories on a shared host. That separation
relied on instructions. The common testing interface also gave the builders
some clues about the application.

The shared harness brief specified a runnable localhost CLI, notes and tests, plus an app.py Site with .app, .db, .provision(uid,email,password,*,team_id=None,role='owner'), .session(uid), .actions mapping action names to POST paths and an X-Result response category on POST. It asked for a documented local callback simulator. The brief therefore supplied the concepts of a session and team role, plus the target storage and stack. No field constraints, page descriptions, expected policies or provider outcomes were supplied separately. We kept each submission unedited, omitted caches and kept one shared copy of snapshot.json. For Alder's original checksum list place a copy of snapshot.json in alder/ first. Neither runtime reads it.

### Findings

| Observation | Cedar | Alder |
| --- | ---: | ---: |
| Original route paths reached | 12/12 | 12/12 |
| Original actions attached to rendered POST forms | 10/10 | 10/10 |
| Original columns found by name in the expected tables | 35/35 | 35/35 |
| Page render vs redirect across two audiences | 16/16 | 16/16 |
| API outcomes and projected state | 16/16 | 16/16 |
| Action outcomes alone | 54/57 | 54/57 |
| Action outcomes with projected state | 52/57 | 52/57 |
| Pages with every selected label and field | 7/8 | 6/8 |
| Password grid using decision, update and audit presence | 112/112 | 112/112 |

**84/89 (94.4%)** per build counts page access, API requests and the stricter action result once each. It describes this sample. The scenarios are neither random nor weighted by traffic or severity. The two agents share a model and a brief. Agreement between them is no guarantee of correctness. The password grid, markup, browser journey and schema checks are separate, overlapping measurements.

- Both rejected two bad invitations without leaving a user. The reference handler inserts before looking up the invitation. The reference database double retains that insert. The builds chose atomic writes.
- Both converted text membership IDs to integers. The original Zod number validator rejects the string sent in FormData. The two in-team submissions therefore changed membership only in Python. The other-team submission changed no membership but logged an attempt and reported success in both builds.
- Neither dashboard disabled invitation submission for a member. The [original client](https://github.com/nextjs/saas-starter/blob/6e33e58b1e553a41fe22e6b941a7229a002de361/app/%28dashboard%29/dashboard/page.tsx#L190-L262) checks owner status on the controls. The action accepts a team member. We separately inspected the enabled submit button on both dashboards after the first comparison. Resolve the intended policy before reusing this code.
- Both missed “Faster Than Ever” inside the landing page heading. Alder also changed the signup heading. The label check searches normalized page text and named controls, without judging visual similarity or hierarchy. Both builders invented branding, layout and styles.
- A follow-up export from the same source now finds both missing labels and all three disabled conditions in InviteTeamMember. The component's local comparison links isOwner to user.role. These are presentation hints only. We did not give this revision to either agent or rescore their work.

### Reproduce locally

Use synthetic data on localhost only. The simulators and example sessions are development fixtures. Use the following commands from the Plume repository root. The example notes refer to the original demo-env interpreter. Substitute your activated Python. We used free-threaded CPython 3.14.8 with PYTHON_GIL=0, Chirp 0.15.1 and Kida 0.15.0.

```sh
uv venv --python 3.14t .venv
. .venv/bin/activate
uv pip install . 'bengal-chirp[forms,sessions]==0.15.1' bengal-pounce==0.11.1 kida-templates==0.15.0 httpx
export PYTHON_GIL=0
cd docs/experiments/starter
python compare.py cedar --check
python compare.py alder --check
# Run in separate terminals
python cedar/app.py --database :memory: --port 8000
python alder/app.py --db :memory: --port 8080
```

For the optional Chromium journey, install Playwright and its Chromium browser, then run `python browser.py` in this directory. An optional existing output folder receives screenshots. The journey exercises signup, profile edit, password change, a new login, simulated checkout, invitation and activity over HTTP. It also visits all screens at a mobile width. It uses a fresh temporary database per app. We exercised the Python builds in Chromium, without rendering the Next.js app.

### Reference and measurement boundaries

[The reference runner](../../../tests/graph_starter_oracle.cjs) checks exact SHA-256 digests for ten reviewed TypeScript files before transpiling them. It executes the original middleware, queries, action wrappers, actions, payment helpers and API handlers. This opt-in runner executes code and requires trusted dependencies. It is separate from Plume's static export.

Use a clean checkout of the revision linked above and a trusted external node_modules directory containing typescript@5.9.3 and zod@3.24.4. From the Plume root run the following.

```sh
node tests/graph_starter_oracle.cjs "$SOURCE" "$DEPS" > /tmp/oracle.ndjson
cmp /tmp/oracle.ndjson docs/experiments/starter/oracle.ndjson
```

[The reference](oracle.ndjson) contains synthetic inputs and projected results. The reference uses in-memory relational operations, fake hashing, cookies, Next.js redirects and local Stripe responses. It does not exercise PostgreSQL transactions, live integrations, hydration, real token handling or the actual Stripe event format. Identity and team APIs compare status and ID or null. Billing compares routing, webhook status, plan, subscription status and presence of provider identifiers. Callback completion in Python follows the app's simulated checkout URL. Webhooks use each simulator's own signing adapter. We ignore generated IDs from external providers and timestamps.

[The comparison](compare.py) sends requests through Chirp's ASGI test client into real SQLite-backed applications. Each case starts with an owner, a teammate and another team. Cases vary viewer, membership, prior invitation and paid status. We compare redirect destinations for navigation actions, otherwise success or rejection. We record session set or clear on actions and successful checkout, excluding routine GET renewal. We compare user identity, role, profile, soft deletion and whether an existing password hash changed, plus membership, invitations, ordered activity with actor and team, and the billing fields above. We omit team names, exact error text, cookie attributes, audit IPs, hashing algorithms and database constraints. A separate browser check signs back in with the changed password.

[The Cedar report](cedar.json) and [the Alder report](alder.json) list observed differences from each reference row. Empty differences mean the selected fields agreed. Run without --check for new JSON. The password grid reuses [the earlier inputs](../saas/probe_inputs.py) and [reference](../saas/grid-reference.json).

## Automatic consistency review

`build(path).snapshot()`, `python -m plume snapshot PATH` and the Next.js `--portable` export produce the same consistency review for the same graph. A normal snapshot keeps the detailed JSX labels and control-flow hints out of its output. The checker reuses the parser pass. Existing archived snapshots are unchanged. Regenerate from source for the new fields.

Look at three parts together.

- `review` contains individual source-backed observations. The stable reason identifies the rule. Each finding includes a message, relevant sites and a confidence label. A direct finding describes an observed transport mismatch. Conditional findings depend on a fallback. Review items require checking intent, unresolved code or runtime effects.
- `consistency.by_reason` counts observations, including one per affected offer. `consistency.coverage` counts resolved forms, field comparisons, matched model declarations and specialized comparisons. An action can have several forms and one form can dispatch to several actions. Counts overlap. A matched field does not imply validation, authorization or full coverage.
- `gaps` and `diagnostics` identify missing evidence. The review is advisory. Unknown or unsupported checks never establish correct behavior.

The pinned starter returns six observations across five reasons. Both pricing cards share one discrepancy. The earlier blind reconstruction study supplies separate evidence for the form submission and database outcomes. Two findings merit special care. The absence of a recognized owner guard does not prove access. The presence of a direct insert before a rejection does not establish rollback. The checker looks for an awaited top-level insert followed by a filtered lookup and a rejection on the missing result, excluding nested callback returns.

Use `python tests/graph_saas.py "$SOURCE" --output /tmp/starter-report.json` to repeat the four-issue regression benchmark. It requires a clean checkout at the pinned revision and the external TypeScript parser above. `python tests/graph_downstream.py --help` describes the static Python corpus benchmark, which also emits coverage and reason counts. Neither command needs runtime credentials for static measurement.

For native forms the review pairs resolved route and handler bindings with recognized HTML controls. It supports literal request keys, simple string normalizations, direct length comparisons and local dataclasses declared through Chirp FormContract. It excludes route parameters from required action inputs. Submitters outside a model are counted separately. An alternate form can deliberately supply extra data. Dynamic includes, script-added fields and validators in other modules can affect the result. Review before distributing an export, since field names, source paths, role names and schema metadata can be sensitive.
