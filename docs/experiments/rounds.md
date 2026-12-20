# How long does automated graph optimization keep paying off?

A round starts with the current best Plume implementation and its profile. Plume sends two jobs concurrently. One agent works on Python graph discovery and the other on snapshot export. They propose edits. A separate evaluator controls the workloads, acceptance rules, and decision to stop.

## Five rounds on Plume

**No additional speedup survived confirmation.** On free-threaded CPython 3.14.8 we started with the [previously optimized implementation](self-improvement.md) and its corrected Furatena reader. Plume launched ten fresh Codex sessions across five rounds, two in parallel per round. Seven sessions proposed edits, three abstained. We reviewed every diff before executing it. All seven entered measurement. Agents supplied the proposals and Plume chose the provisional winners, generated the next briefs, and withheld the final patch.

Each cell shows the median paired reduction in elapsed time for the proposed operation across Plume, the Next.js starter, Sunwell, Furatena and Elbysodic. Negative numbers mean more time. The comparisons use the current best implementation at the beginning of each trial. They cannot be added together.

| Round | Graph construction | Snapshot export |
| --- | --- | --- |
| 1 | Reuse a list of syntax nodes, −0.64% | Supply a list to the identity counter, +0.23% |
| 2 | Skip mount traversal without app bindings, −13.44% | Materialize view lists before sorting, +8.24% |
| 3 | Index test filenames with a set, −0.20% | Use itemgetter to count identities, +10.13% |
| 4 | Abstained | Abstained |
| 5 | Prune leaf nodes during mount discovery, −0.89% | Abstained |

The second and third snapshot proposals passed the first timing comparison, unchanged evidence and full suite. The second proposal became part of the source given to the third agent. When Plume raced both changes together against the original, the pair won only three of six trials and took **0.22% more time** at the median. Plume rejected the combination. No graph implementation changes from this campaign shipped.

The stopping reason was the five-round budget. We never saw two consecutive fully measured rounds without a provisional win. The absence of a confirmed improvement limits what we can claim about this search. It does not establish that every possible optimization has been exhausted. We did not compare against agents without feedback, so these results cannot isolate the value of learning.

### Why the second comparison matters

A discovery-only edit coincided with a measured 37.11% slowdown in snapshot export despite unchanged snapshot code and evidence. Those measurements were noisy enough to question apparent wins. During the campaign we independently alternated the second snapshot proposal and the original on identical graphs. It lost 14 of 24 pairs. After the campaign we repeated that diagnostic for both steps and their combination.

| Same-graph comparison | Median time saved | Wins out of 24 |
| --- | ---: | ---: |
| Round two vs original, initial diagnostic | −1.36% | 10 |
| Round two vs original, replay | +1.63% | 15 |
| Round three vs round two | −0.92% | 9 |
| Combined vs original | +1.75% | 20 |

This additional comparison now runs before a promising snapshot proposal can become the next round's starting point. The original experiment used the six-pair confirmation after both provisional wins. The shipped evaluator also requires final confirmation for a single winner. A measured rejection now completes the report without an accepted patch.

Codex reported 310,336 input tokens, including 121,728 cached input tokens, and 3,840 output tokens across the ten sessions. These figures are provider usage observations, not a bill. [Download the paired measurements and usage](rounds.json). Run the offline decision replay without any model access or downstream checkouts.

```sh
python -m pytest -q tests/test_graph_rounds.py -k replay_campaign
```

### Could this reject a useful change?

We also ran a separate positive control. A local executable returned the already reviewed [first snapshot optimization](self-improvement.md) on its original Plume baseline using the current downstream inputs. This replay needed no model calls. Export took 35.57% less time across six pairs and won all six. Construction took 5.02% longer at the median and lost five pairs, narrowly crossing the existing 5% regression limit. Plume rejected the proposal before the same-graph check.

We ran that check independently on the same control inputs. The earlier optimization saved 41.26% and won all 24 comparisons. This confirms that the export check can recognize a substantial gain. It also shows the risk of rejecting useful changes when a separate metric varies. We did not override the decision or relax any threshold. Repeated runs on a quieter host would help distinguish timing variation from an actual construction regression.

## Run a campaign

Start from a clean Plume development checkout. Use the [same prerequisites and four external inputs](self-improvement.md#run-one-round) as the single-round study. The evaluator archives the current commit once and keeps that copy as the fifth application. It ignores uncommitted Plume changes.

```sh
export PYTHON_GIL=0
python tests/graph_evolve.py --agent codex --rounds 5 --output ../plume-campaign \
  --starter "$STARTER" --sunwell "$SUNWELL" \
  --furatena "$FURATENA" --elbysodic "$ELBYSODIC"
```

Use an authenticated Codex CLI that supports read-only ephemeral sessions and structured responses. This option starts up to two model calls per round and can consume account usage. Each invocation gets the Plume files for one scope, the measured profile, and a summary of previous attempts on that scope. The prompt excludes downstream app sources. Treat the Plume files and local run directory as potentially sensitive.

By default the runner writes a diff and waits up to 15 minutes for review before executing each proposal. Inspect the diff, then put its printed SHA-256 or the word `reject` in the named `.review` file. Approval lets the proposal enter evaluation. It cannot override a failed benchmark. The runner never edits the original checkout, merges a patch or schedules another campaign.

The Codex read-only setting applies to proposal generation. The evaluator runs Python and tests on the host. Temporary directories and a file allowlist provide no security boundary. Only use `--trust-proposals` for unattended execution inside an isolated environment that you control, with trusted agents, appropriate input data, and no deployment credentials.

## What carries over

Each agent sees the source of the latest winner, its current profile, and the hypotheses, outcomes, paired gains and win counts from its own earlier attempts. A win directs the next agent to look for more work it can remove from the updated implementation. A loss directs it to change approach. The evaluator skips identical diffs and never copies rejected source into the next round. Learning here means feedback within one run. Model weights and benchmark thresholds stay fixed.

Plume waits for both agents to finish before measuring either change. It evaluates discovery first and then export against the current winner. Each proposal has a disjoint file scope. Timing follows the [single-round protocol](self-improvement.md#how-a-proposal-qualifies) with six alternating pairs, checks on both metrics and each application, and a fresh suite on each qualifying implementation. The shipped version adds a second check for any promising snapshot change. It exports the **same graph object** using each implementation with alternating order for 24 pairs. Each export must match its reference. The median paired improvement must reach 5%, with at least 20 wins and no repeated per-app regression over 10%. The runner performs garbage collection before each call, outside the timer. Builds use separate processes because their inputs and state differ from exports.

At the end, even one remaining proposal needs a fresh comparison against the original baseline. If any improved metric fails confirmation, the evaluator withholds the entire patch.

Two consecutive rounds in which **both** proposals reach timing and miss the performance gate count as a plateau. A win or an incomplete round breaks that streak. Exhausting the budget, malformed edits, or losing access to a provider cannot establish a plateau. The default budget is five rounds and the maximum is eight.

Inspect `report.json` for `complete`, `campaign.stop`, the candidate history, measurements, and any final confirmation. Only use an `accepted.patch` from a completed run after checking its digest and base revision. Treat individual retained decisions as provisional until the campaign completes.

## Connect a different agent

Pass the path of a trusted executable to `--agent`. Plume runs it in its own job directory, writing one JSON object to standard input and accepting a single JSON object on standard output. The request includes `instructions`, `round`, `target`, `source` (filename to text), `profile`, `walks`, `history`, `strategy`, and `requirement`. The worker has five minutes. A custom executable is responsible for its own isolation.

```json
{"hypothesis":"Reuse a single traversal","edits":[{"file":"snapshot.py","old":"exact unique source text","new":"replacement text"}]}
```

Edits apply in order. Each old string must match exactly once. Use only the supplied filenames. Return an empty edit list to abstain.
