# Work on the Plume website

The homepage and the searchable guide come from two builds. If you can
see an edit in one preview but a link to the other part of the site
doesn't open, check which build you're looking at.

| To change | Edit | How to see it |
|---|---|---|
| Home, gallery, workshop or tour | [page.plume](page.plume) | Build the offline gallery below |
| Featured examples | `PICKS` in [build.py](build.py) | Open `gallery.html` and the home page |
| Motion examples | [studio.plume](motion/studio.plume) | Open `motion.html` over localhost |
| Searchable guide and research articles | [content/docs](content/docs) | [Run Furatena](#furatena-documentation) |
| Downloadable Markdown in the workshop | [repository guides](../docs) | Rebuild the gallery and open `docs.html` |

## Preview the offline gallery

Run these commands from the root of a trusted Plume checkout with Python
3.14. Choose an empty output directory. For the full public gallery, add
`--gilded site/gilded` to the build command.

```sh
uv sync
uv run python site/build.py build/preview
```

Open `build/preview/index.html` directly or serve the directory locally.
The builder renders five screens. It runs both Field notes reviews at
build time. The homepage links to both pages of each draft and to `try-plume.zip`,
which contains the exact site and drafts used in the comparison.
`fieldnotes.zip` still contains just the journal. If you change the example,
check the download instructions in [try-plume.txt](try-plume.txt).

For a featured example, give the reader a reason to open it, choose a
route that demonstrates that behavior and point to the relevant guide.
The first two picks also appear on the homepage. Check the preview mode
on the card so readers know which parts they can try.

## Motion Studio

Open `motion.html` for the [interactive studies](motion/studio.plume). The builder attaches the packaged motion controller, local bindings and region runtime only to this screen. The navigation study loads the exported print gallery. Serve the output over localhost to see cross-document transitions in supporting browsers. File URLs still allow navigation.

Run `uv run --extra dev --extra browser pytest tests/test_motion_browser.py -k motion_fuzz` to exercise interrupted motion with the project's normal Hypothesis budget. For a longer run, set `PLUME_FUZZ=random PLUME_FUZZ_EXAMPLES=1000`. Replay with the reported `--hypothesis-seed` or add the minimized action list as an `@example`.

### Visual motion fuzzing

Use a checkout with the dev and browser extras installed. Run the visual suite on Chromium, then optionally repeat it with an installed WebKit browser.

```sh
uv run --extra dev --extra browser pytest -q -s tests/test_motion_visual.py
PLUME_MOTION_BROWSER=webkit uv run --extra dev --extra browser pytest -q -s tests/test_motion_visual.py
PLUME_FUZZ=random PLUME_FUZZ_EXAMPLES=600 uv run --extra dev --extra browser pytest tests/test_motion_visual.py --hypothesis-seed=788423
```

Use `-k scene` on the visual suite to exercise the [choreography examples](../examples/choreography). A test clock advances real browser effects through generated actions, comparing every track's opacity and bounds before and after interruptions. A smaller raster pass compares the full scene on a direct seek and a reverse traversal at the same progress, then checks the return to rest. Failed images go to the pytest temporary directory. Native playback, drag, focus, scrolling, reduced motion and remounting have separate checks.

### Scene performance

```sh
PLUME_FUZZ=random PLUME_PERF_EXAMPLES=20 PLUME_PERF_HOLD_FRAMES=10 \
PLUME_PERF_REPORT=scene-perf.jsonl uv run --extra dev --extra browser \
  pytest -q -s tests/test_motion_visual.py -k scene_performance --hypothesis-seed=4821
```

The [performance probe](../tests/scene_performance.js) runs generated actions on
real frame callbacks, switching layouts during playback. It reports median,
95th percentile and maximum frame gaps in milliseconds, estimated missed
intervals against an idle sample, time spent issuing commands, geometry reads
and concurrent effects. This estimates browser pacing. It cannot count physical
display drops. Chromium also reports layout and style recalculations, listener
and node deltas and heap change after garbage collection. A heap delta includes
browser caches and warmup. Investigate trends over repeated runs.

CI checks bounded geometry reads, effects and cleanup. Runs default to three
generated examples plus fixed interruption and repeated-toggle cases per scene and three frames
between commands. A JSON Lines report appends one record per workload, including
the action list. On dedicated hardware set `PLUME_PERF_P95_MS` or
`PLUME_MOTION_MAX_FRAME_MS` for timing gates. `PLUME_PERF_HEAP_BYTES` gates
Chromium heap growth per workload. Set `PLUME_PERF_LISTENER_DELTA=0` to catch
additional listeners. Omit the heap and listener budgets on WebKit.

The state tests cover which items are visible and where focus lands. The [visual suite](../tests/test_motion_visual.py) interrupts real animations, samples opacity and rectangle edges, and checks continuity at the cut, along the path and at rest. Hypothesis shrinks failing recipe sequences and interruption times. Keep the minimized case as an explicit example. The [browser probe](../tests/motion_probe.js) reads the rendered elements without accessing the controller's internal state.

The smaller screenshot pass compares the same browser's pixels before and after a replay and against its own resting frame. A movement check catches a missing animation. Failures save the resting, interrupted, restarted and final PNGs in the reported pytest directory. The fixture keeps the tile on one composited layer to avoid changes in edge antialiasing. No baseline images or image libraries are required.

The live playback test reports animation frame gaps with `pytest -s`. These timings measure browser callbacks. Physical display refresh requires separate measurement. Set `PLUME_MOTION_MAX_FRAME_MS` to enforce a maximum gap on dedicated hardware. Shared CI gates visual continuity and leaves hardware timing as a diagnostic.

## Furatena documentation

Furatena publishes the searchable guide at `/plume/docs/`. Keep the
identity in `brand/brand.yaml` and its feather in sync with `mark.svg`.
Use the same publisher versions as CI in a separate environment.

For an editing session, run the setup through `uv pip check`, then run
`.publisher/.venv/bin/fura --app-root site serve --author`. Stop the
server when you're ready to export. The complete static check follows.

```sh
export PYTHON_GIL=0
export FURA_OUTPUT_ROOT="$(mktemp -d)"
uv venv --python 3.14t .publisher/.venv
uv pip install --python .publisher/.venv/bin/python -r site/publisher.txt
uv pip check --python .publisher/.venv/bin/python
fura=.publisher/.venv/bin/fura
"$fura" --app-root site check --content-only --warnings-as-errors
"$fura" --app-root site export --fresh --base-path /plume --base-url https://lbliii.github.io/plume
.publisher/.venv/bin/python site/verify_pages.py
```

The verifier stages HTML, search and Markdown under `$FURA_OUTPUT_ROOT/pages`.
The Pages workflow combines this with the gallery and checks link previews.
Run `.venv/bin/python site/check_guide.py PATH_TO_COMBINED_SITE` with the browser extra to check search, navigation and phone widths.

## Gilded

Use `--gilded site/gilded` for the complete public build. The checked-in Gilded document app starts with no declared owners. Inter and Outfit notices are copied into the output. Treat edits to the artwork and adapters as reviewed source changes. The [fixture](../tests/fixtures/gilded) also supports the original mapping exercise.

GitHub Actions checks the full gallery on pull requests and master. After a successful master push, the Pages workflow publishes the verified artifact for that revision. A newer head prevents a stale deployment. For a retry, run Verify Plume on master. The gh-pages branch retains the last manual snapshot.

The builder infers stylesheet owners and, for this reviewed Gilded fixture, script owners. It measures the plain and optimized build before converting paths for offline browsing. Source panels show template files and selected assets. A standalone map identifies boundaries, a route chain identifies layout files, and only eligible document apps get inferred asset ownership. File counts and byte totals describe generated output, not network savings.

## What visitors can try

The gallery publishes example sources and runs their JavaScript. Use only
reviewed public inputs. Keep private projects and secrets out of the build.

| Example | What the preview does |
|---|---|
| Messages | A browser adapter shows attachment names. It intercepts submission. |
| Live runs | Simulates two readers. Over HTTP, tabs on the same origin can synchronize through BroadcastChannel. |
| Dashboard | Includes nine rendered chart variants so a visitor can switch locally. Larger datasets need a host endpoint. |
| Feed | Runs explicit browser code for local actions. |
| Field notes | Uses a bound local toggle for the elevation profile. |

Messages and runs are transient. For real subscriptions, viewer
authorization and persistence, see the [host guide](https://lbliii.github.io/plume/docs/live/).

## Verify changes

Install the browser extra and Chromium, then run the gallery check against a fresh build.

```sh
uv sync --extra browser
uv run --extra browser playwright install chromium
uv run --extra browser python site/check.py build/preview
```

The check covers all built routes at mobile and desktop widths and exercises the featured interactions. Test host code separately using the repository test suite.
