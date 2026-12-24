# Maintenance Baseline (60-Day GitHub Actions Snapshot)

Captured on **2026-12-24** from lbliii/plume GitHub Actions history. 301 stored workflow runs were collected, created from 2026-12-12 20:09 UTC (3:09 PM ET) to 2026-12-21 02:36 UTC (2026-12-20 9:36 PM ET), so the sampled period is about 9 days rather than a full 60 days. Plume's default branch is master. Use this for weekly flaky-test, CI-speed, and tech-debt maintenance.

## 1. CI workflow duration baseline (p50 / p90)

Durations are measured from run_started_at to updated_at for completed runs with conclusion success or failure.

| Workflow | Event | Sampled (success+failure / all) | Created window (UTC) | Success / Failure / Cancelled | Reruns (attempt > 1) | p50 | p90 |
|---|---|---:|---|---|---:|---:|---:|
| Verify Plume | pull_request | 90/98 | 2026-12-12 .. 2026-12-21 | 87 / 3 / 8 | 2 | 7.2m (432s) | 8.6m (515s) |
| Verify Plume | push | 65/82 | 2026-12-12 .. 2026-12-21 | 64 / 1 / 17 | 2 | 7.5m (452s) | 8.8m (525s) |
| Verify Plume | workflow_dispatch | 1/1 | 2026-12-14 .. 2026-12-14 | 1 / 0 / 0 | 0 | 6.9m (412s) | 6.9m (412s) |
| Publish verified Plume website | workflow_run | 59/75 | 2026-12-13 .. 2026-12-21 | 58 / 1 / 0 | 1 | 0.4m (24s) | 0.6m (34s) |
| Publish Plume to PyPI | pull_request | 34/34 | 2026-12-12 .. 2026-12-20 | 34 / 0 / 0 | 0 | 0.3m (18s) | 0.5m (28s) |
| Publish Plume to PyPI | release | 8/8 | 2026-12-12 .. 2026-12-20 | 8 / 0 / 0 | 0 | 6.9m (412s) | 8.5m (512s) |
| Publish Plume to PyPI | workflow_dispatch | 2/2 | 2026-12-12 .. 2026-12-20 | 2 / 0 / 0 | 0 | 0.3m (17s) | 0.3m (19s) |
| pages build and deployment | dynamic | 1/1 | 2026-12-13 .. 2026-12-13 | 1 / 0 / 0 | 0 | 0.5m (29s) | 0.5m (29s) |

## 2. Flaky-test and flaky-job inventory

Signals: reruns (attempt > 1), and failures that do not track a code change.

| Date (UTC) | Run ID | Workflow | Failure | Later attempt |
|---|---|---|---|---|
| 2026-12-12 | 49034907632 | Verify Plume (PR) | tests/test_stack.py:52 assertion; Kida TemplateRuntimeError "NameError: name '_ls' is not defined" | none recorded |
| 2026-12-14 | 49320627455 | Publish verified Plume website | "Multiple artifacts named github-pages were unexpectedly found" (both attempts) | failed |
| 2026-12-15 | 49671502962 | Verify Plume (PR) | wheel-kida-015 "Build and install the wheel": install exit 100 | passed on attempt 2 |
| 2026-12-16 | 49700167767 | Verify Plume (push master) | wheel-kida-015 tests/test_wiring.py:121, browser assertion pg.url.endswith("#c") | passed on attempt 2 |
| 2026-12-18 | 50390539822 | Verify Plume (push master) | wheel-kida-015 tests/test_wiring.py:121 AssertionError | none recorded |
| 2026-12-20 | 50582048768 | Verify Plume (PR) | "Build and check the guide alongside the gallery": "Invalid state in plume-review. Check the trajectory and controls (route selection and count disagree)." | none recorded |
| 2026-12-20 | 50583667724 | Verify Plume (push master) | wheel-kida-015 tests/test_wiring.py:121, pg.url.endswith("#c") | passed on attempt 2 |
| 2026-12-20 | 50627739103 | Verify Plume (PR) | attempt 1 guide check: Playwright TimeoutError waiting for main h1 "Review two edits" | rerun cancelled |
| 2026-12-20 | 50634711071 | Verify Plume (PR) | guide check: "Locator expected to be visible" | none recorded |

### Top candidates

1. **tests/test_wiring.py browser test near line 121 (test_browser_keys_and_flush_on_close), wheel-kida-015.** Three master-push failures or failed first attempts on 2026-12-16, 2026-12-18, and 2026-12-20; two passed on rerun. This is the main flaky candidate.
2. **Guide and gallery checks on wheel-kida-015.** Three PR failures on 2026-12-20 in "Build and check the guide alongside the gallery" (plume-review state, an h1 timeout, and a locator visibility failure).
3. **wheel-kida-015 wheel install exit 100** on 2026-12-15, passed on rerun. Depends on package availability.
4. **Pages deploy duplicate github-pages artifact** on 2026-12-14.

Verify Plume cancels in-progress runs for the same ref (concurrency group verify-<ref>), which explains many cancelled push and PR runs.

## 3. CI parity (pull request vs push to master)

- .github/workflows/verify.yml (Verify Plume) runs on pull_request, push to master, workflow_call, and workflow_dispatch. The three matrix jobs (wheel with Kida 0.14.0, wheel-kida-015 with 0.15.0, wheel-kida-016 with 0.16.1) run for every event. Only the step "Save the tested public site" is limited to master pushes and dispatches; it uploads the verified-site artifact that the Pages workflow deploys.
- Publish verified Plume website (pages.yml) runs only on completed Verify Plume runs on master.
- Publish Plume to PyPI runs on published releases, workflow_dispatch, and pull requests that touch the publish workflow, pyproject.toml, or README.md; PRs only build.
- No rulesets exist on lbliii/plume, and master has no branch protection ("Branch not protected"), so no status checks are required and there is no merge queue. merge_group is not configured.
- **Recommendation:** no workflow change is needed for PR-vs-push parity. Consider requiring the three Verify Plume jobs before merging to master. TODO(lawrence): decide whether master should be protected and CI checks required.
