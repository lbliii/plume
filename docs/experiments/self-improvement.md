# Can Plume improve its own graph?

One shortcut made exporting a snapshot much faster. Another let a caller
edit the diagnostics in a snapshot and accidentally change the next
snapshot too. A stopwatch alone would have missed that difference.

Plume profiled itself while reading its own repository. Two agents used
the profile to propose changes. A separate evaluator compared each
proposal on the same five applications. A qualifying change produced a
local patch for a person to review and integrate.

## First round on free-threaded Python

The change we kept cut snapshot export time by **40.65%** at the median.
This measures the export step. Graph construction has its own timing.
See [the follow-up](rounds.md) for what happened when agents tried to
improve the faster version.

During calibration we fixed an unstable source line separately. We then
froze that revision and tested the agents' unchanged proposals. We added
a deliberately broken exporter to see whether the evaluator would catch
the shared diagnostics. Neither agent controlled the scoring code.

We used CPython 3.14.8 with the GIL disabled. Each percentage is the
median of six paired reductions in elapsed time. A positive value means
less time. The [raw measurements](self-improvement.json) preserve both
times in every pair so the decision test can replay the scoring rules.

| Proposal | Outcome | Evidence |
| --- | --- | --- |
| Share the diagnostics list with callers | Rejected before timing | Mutating the first snapshot changed the next one on Plume itself. |
| Combine three walks of the Python syntax tree | Rejected | Two wins in six pairs, with a 6.54% median increase in build time. The starter also crossed the slowdown threshold. |
| Copy borrowed data and reuse route traversal | Retained | Six wins in six pairs, with 40.65% less snapshot time and unchanged reference outputs. |

| Frozen input | Snapshot time saved | Faster pairs |
| --- | ---: | ---: |
| Plume | 57.40% | 6/6 |
| Next.js starter | 33.06% | 5/6 |
| Sunwell | 36.21% | 6/6 |
| Furatena | 54.74% | 6/6 |
| Elbysodic | 47.53% | 6/6 |

The rejected proposal targeted three walks with 174,295 visits apiece in the Plume profile. On Furatena, the measured build gain was 13.04%. Machine load varied, including on the starter where little Python work occurs. The evidence was too weak to keep this change or conclude that a shared traversal inherently costs more.

The retained proposal reuses graph reachability and avoids recopying newly created structures. A shared copy memo preserves relationships within an export. On Plume, calls to `deepcopy` fell from 24,711 to 4,319 and total profiled snapshot calls fell from 97,047 to 24,967. Each application kept the same report, exported values and review findings. The runner also required unchanged rendered examples and test inventory. The full suite ran on the frozen baseline and on the qualified proposal.

Graph construction still dominates a fresh scan. Adding one measured export to each measured build gives an estimated 0.93% median saving with wins in four pairs. That falls short of the performance rule for a new build. This is an estimate from component timings. The 40.65% result applies to exporting graphs already in memory. The median of paired changes differs from comparing independent medians when machine load varies.

## Run one round

Use a Plume development checkout with its test dependencies, Chromium, and the trusted Node and TypeScript setup from [the starter study](starter/README.md). Use free-threaded CPython 3.14 with Kida 0.15.0. Match [the wheel test setup](../../.github/workflows/verify.yml) for the hosted dependencies. If `chirp_desktop` is outside the environment, set `PLUME_TEST_DESKTOP` to the absolute path of its parent directory. Workers use their own import path. Run from the checkout root. Inputs for Plume itself come from the committed revision. Use a new output directory outside the checkout for each run.

```sh
export PYTHON_GIL=0
python tests/graph_evolve.py --profile --output ../plume-profile
```

The JSON briefs identify the measured work, the files an agent may change and the requirement to preserve graph behavior. Give each agent its own clean copy of that revision. Return only complete replacement files in a flat directory per proposal. The build scope accepts `_graph_project.py` and `_graph_python.py`. The snapshot scope accepts `snapshot.py`. The agent service and file review are external to this runner.

Review proposals **before** running them. The evaluator imports and executes Python in temporary directories on the host. These directories keep candidate edits separate, but provide no security isolation. Use only trusted code and a test environment without deployment credentials. The evaluator limits the files admitted and excludes test, benchmark and dependency changes. It cannot prevent a hostile implementation from interfering with the process.

```sh
python tests/graph_evolve.py --output ../plume-round \
  --starter "$STARTER" --sunwell "$SUNWELL" \
  --furatena "$FURATENA" --elbysodic "$ELBYSODIC" \
  --candidate build ../discovery-proposal \
  --candidate snapshot ../export-proposal
```

Use [this pinned Next.js checkout](https://github.com/nextjs/saas-starter/tree/6e33e58b1e553a41fe22e6b941a7229a002de361). The Python downstream inputs use the same tracked working-tree file selection as `tests/graph_downstream.py`. Each app is copied once per experiment. The report includes source digests, so keep it local for private projects. The same Plume revision serves as the application under study throughout the round. Only the implementation doing the scanning changes. The runner never pushes, deploys, installs packages or modifies the source checkout.

## How a proposal qualifies

1. Build the baseline from Git, profile Plume on its own repository, and snapshot all five inputs. The repository includes independent examples and intentionally invalid fixtures. Its whole-repository diagnostics are part of the reference. Each application gets its own full-report and snapshot digest, including gaps, locations and review findings. The exported data must stay repeatable even after a caller mutates the previous snapshot.
2. Run the existing rendered-change benchmark and full pytest suite on the baseline. An incomplete suite blocks the experiment. The runner compares test identities, rendered changes, context sizes and coverage. Example timing noise does not cast a vote.
3. Apply a proposal to a temporary copy of the current winner. Require matching reference outputs before timing and on every measured run. Alternate which side runs first over six pairs of fresh Python processes. For each input, time a static graph build and the median of five snapshots of that graph. Process launch and verification are excluded. Sum times across the fixed corpus within each process.
4. Require a median paired gain of at least 5% on the nominated operation and a win in at least five pairs. Reject a median slowdown above 5% across the corpus or above 10% on any individual input when slower in at least five pairs, for either operation. These are decision thresholds for this study. A difference below them, an untested input or an unmeasured resource can still regress.
5. Require exact benchmark agreement and a complete unchanged test inventory on the combined candidate. Reprofile the winner and generate the next briefs from its profile. Later proposals must preserve earlier accepted work. At most one proposal per scope qualifies in a round.

Inspect `report.json` for completion and the reason behind each decision. A rejected proposal produces no patch of its own. If any proposals qualify, `accepted.patch` contains only those changes against the recorded base. Review the diff and check the base before applying it. A later round starts from the new committed winner. The runner does not start additional agents, schedule work, or change its own rules.

## What the loop can and cannot learn

This experiment rewards speed while preserving observed behavior. It disallows a changed interpretation of the graph, even a better one. A correctness change needs independently reviewed expected outputs first. We encountered this while establishing the baseline. Multiple calls to the same SQL helper could produce different source lines across processes. We made the first source line deterministic and added an independent check before benchmarking either optimization.

The comparison protects the existing downstream evidence. It cannot certify that all historical expectations are met. Two historical checks were already failing in the frozen baseline. The current Sunwell input had 219 asset uses against a minimum of 284. Furatena had moved the catalog mount list into its main configuration, and the scan found 71 routes against a minimum of 105. Both results were identical after optimization. Neither expectation was lowered. Fixing either gap requires a separate correctness comparison.

## A separate coverage improvement

The historical Furatena failure led to a different kind of agent brief. Furatena now puts its mount list inside `docs.yaml`. The original reader only looked for a sibling `mounts.yaml`. Before integrating the proposed reader we tested the same catalog in both formats. The first proposal dropped catalogs that explicitly referenced the older file. We corrected it and added checks for stale files, malformed declarations and paths outside the supported format.

On the same Furatena sources, discovery went from 71 to 107 routes. It recovered 36 catalog patterns and 81 documents with their policies. We checked the inferred catalog against Furatena's own loader, registration, permission and request logic, including 4,800 request cases. There were no differences. This required a separate review and an independent reference because it changes graph output. The original speed measurements still describe the frozen inputs and behavior above.

To repeat the comparison, use a clean Furatena 0.8.0 development checkout with its matching dependencies and editable installation. This opt-in verification executes the trusted application locally. It includes the existing historical coverage checks.

```sh
python tests/graph_downstream.py --only furatena --furatena "$FURATENA" \
  --verify-furatena "$FURATENA/.venv/bin/python" --check
```
