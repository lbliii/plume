---
title: CLI and diagnostics
description: Choose a Plume command by the question you need to answer, then read the result before editing a file.
weight: 90
---

If you have a file and want to know whether it’s valid, start with `check`. If the page renders but you can’t reach it, use `journeys`. If you need to know where a field is read before changing its type, use the `graph` command.

Run the examples from the repository root. `plume --help` lists the commands available in your environment. Install `python -m pip install "plume-pages>=0.4.0"` to use all three commands with the [example files](https://github.com/lbliii/plume/tree/master/examples).

## Validate inputs

```sh
plume check --strict --json examples/hello.plume examples/routes/chat
```

The command checks both inputs. In the JSON, `results` follows the order of the arguments, so you can tell which diagnostics came from the file and which came from the directory. At the top level, `version`, `strict` and `ok` describe the report and the outcome.

An exit status of 0 means the check passed. A validation failure returns 1. Strict mode also returns 1 for warnings, but the report still labels them as warnings. In a script, branch on the diagnostic code. When fixing the source, start with the path and line, then read the message and any recovery hint.

| Code | Where to look first |
| --- | --- |
| `BNG-109` | Can this process open the path and read it as UTF-8? |
| `BNG-422` | Does the template bind an element to the local state that the action changes? |
| `BNG-520` | Can you supply a concrete URL for the dynamic route? |
| `BNG-525` | Does the edit cross a named block? Edit the block in its page. |

## Trace a field change

Suppose the run monitor is getting a new status value. You want the template that displays the status, the source of its initial value and the events that can replace it. Run these two queries.

```sh
plume graph examples/live/runs --focus Run.status --brief
plume graph examples/routes/store --focus 'field:page.plume#Product.price' --json
```

The first follows `Run.status` through the Kida `status` block to the initial data file, the live topic and `GET /runs/{run_id}`. The same page also has a terminal stream. It stays out of the answer because it doesn’t read that field.

The second query names a specific declaration in the shop index. Try shortening the focus to `Product.price`. Now you’ll see both declarations that share the name.

| Option | What you get |
| --- | --- |
| `--brief` | A small JSON report with source locations, reads, routes, bindings and open questions |
| `--json` | The graph’s nodes, directed edges and the evidence behind them |
| Neither | A text report for the terminal |
| Omit `--focus` | The whole application rather than the dependencies of one field |

A path lets Plume inspect declarations and syntax without importing application Python. To inspect a mounted Chirp application, `plume graph --trust-host app.py:app --focus Note.body --brief` **executes the Python file**. Use it only with code you trust. For a host with multiple mounts, select one with `--mount /prefix`.

If Plume recognizes a Burrow watch, the report includes column names, the tenant and partition keys and whether the shape permits row updates. To find out whether a particular viewer can see those rows, check the [host’s access policy](/docs/live/#who-can-share-a-watch).

For a worked example, [follow the status field through the application](/docs/graph/) and see how to plan two agents’ work from a draft.

## Find a component or style token

With Plume 0.5.0 or later installed, run the following commands from the repository root.

```sh
plume design site/fieldnotes --focus elevation
plume design site/fieldnotes --json > before.json
```

The first command shows where `elevation` is defined, which arguments it takes and where the entry page calls it. The second saves a complete inventory. For an app with an `--ink` custom property, use `--focus=--ink` to see its definitions, references and possible page matches. Add `--json` to get a focused answer for an agent.

Plume reads the selected site’s `.plume-site.json` and uses its declared stylesheets. For a hosted app, select the live templates and CSS directories together. For example, run `plume design . --include site --include static/css --json` from an app that keeps prototypes elsewhere. Include the files behind CSS imports. Plume never follows URLs or runs application Python.

For a hosted project, put the source selection in `pyproject.toml` so that `plume design --check` scans the same files on every run. Explicit `--include` arguments replace this list.

```toml
[tool.plume.design]
include = ["site", "static/css"]
```

### Check an edit

After editing Field notes, compare the same sources with the saved inventory.

```sh
plume design site/fieldnotes --baseline before.json --check
```

An exit status of 1 flags a new occurrence. Moving a rule down a few lines is fine. Copying it adds another occurrence. Plume matches the file, selector, enclosing conditions, property, finding code and value. Without a baseline, every occurrence counts. A scan or input error returns 2. Save a full report from the same source selection for comparison.

| Finding | What to review |
| --- | --- |
| `literal-color` | A named, hex or functional color outside a custom property or fallback. Check whether the app has a semantic token for that role. |
| Spacing, stroke, radius, shadow, size and minimum | A length in a themeable property. Fixed widths and heights count. Grid tracks, viewport geometry and media queries stay structural. |
| Type size, family, weight, tracking and leading | A type decision in a longhand or a `font` shorthand. |
| Duration, easing, opacity and layer | A motion or stacking decision expressed directly in the rule. |
| `self-reference` | A custom property refers to itself. A declaration such as `--z-10: var(--z-10)` can invalidate the inherited stacking order. |
| `unresolved-token` | A variable without a fallback or a definition in the selected sources. A host or another theme can supply it at runtime. |

Use `--check-literals` to make only new literal findings fail the check while still reporting unresolved variables. A custom property definition, a fallback inside `var()`, a reset such as zero padding, or a font face descriptor can legitimately contain values. The check leaves these alone. Plume recognizes property names in inline styles such as `--x: {{ position }}%` without evaluating the expression. It cannot see styles constructed by scripts, selectors chosen at runtime or arbitrary template branches.

The full `plume.design/1` JSON contains component parameters, call locations, pages, token definitions and references, media and container queries, findings and parse errors. The analysis follows static calls and includes. For CSS, `candidate_pages` follows token aliases and literal class, ID and data attribute matches. These are places to inspect. A selector may never apply there, and dynamic markup, host bindings and templated styles can hide other uses. Check the rendered state before changing a theme.

### Review design consistency

Run `plume design --review` from the app root. Each comparison points to the declarations or control that prompted it. Check the rendered state before changing a rule. A theme override can be intentional, and a browser can supply its own focus indicator.

| Review | Evidence in the selected sources |
| --- | --- |
| `inconsistent-spacing` | Two rules give the same selector different gaps, margins or padding. |
| `competing-variant` | A class receives conflicting visual styles, or two named variants have matching declarations across multiple visual properties. Plume recognizes both `.btn--quiet` and `.btn[data-variant="quiet"]`. |
| `one-off-token` | A token used once is close to a reused value for the same purpose. Plume compares spacing, font size, line height, corner radius and motion timing within the same root selector, file and conditions. |
| `component-override` | Two or more containers restyle the same property of a shared component, such as `.nav .btn` and `.card .btn` changing the padding set by `.btn`. |
| `missing-state` | A control has pointer styling without matching keyboard focus styling, a focus outline is removed, or a disabled, invalid, pressed, selected, expanded or busy control lacks a matching state rule. |
| `inverted-hierarchy` | A lower heading level or paragraph has a larger explicit font size than a higher heading in the same selector context. |

For a one-off token, check whether the existing scale works at both narrow and wide widths. The difference must be within 10% of the reused value and at most 1px, 0.0625rem, 0.0625em, 0.05 for unitless line heights or 20ms. Plume keeps units separate except for seconds and milliseconds.

For repeated overrides, start with the base component. If the difference serves a distinct purpose, give it one named variant that works in every container. This check compares simple class selectors across files and skips grouped rules, conditional rules, state classes such as `.is-active`, and explicit modifiers such as `.toolbar--compact`.

Spacing, variant and hierarchy comparisons stay within one file and the same enclosing conditions. They follow unambiguous token aliases. Spacing and appearance checks skip grouped defaults. Type comparisons require matching `px` or `rem` units. State checks look for shared selectors across the selected files. They can miss dynamic markup, complex selectors, theme boundaries and styles applied by scripts.

Full JSON reports keep these candidates in `reviews`. Plain `--check` still checks only `findings`. Add `--review` to make new review candidates fail `--check` too. The comparison uses both sides of a pair and ignores line shifts. Older baselines without `reviews` treat every candidate as new.

```sh
plume design --json > before.json
# After an edit
plume design --review --check --baseline before.json
```

For computed styles, pass a loaded Playwright page to [`review_design(page)`](https://github.com/lbliii/plume/blob/master/docs/browser.md#compare-rendered-designs). This separate step can reveal spacing outliers, competing variants and heading inversions that depend on the viewport or multiple stylesheets.

## Trace and edit CSS

Use the same `[tool.plume.design].include` paths for design checks and theme reviews.
Choose the CSS and templates the app ships. Include imported sheets explicitly or
select the folder that owns them. Plume never downloads imports or executes templates.

```sh
plume css --json > graph.json
plume css --impact=--ink
plume css --set=--ink='#19382f' --output .plume-theme/trial
```

The impact view follows `var()` references through aliases and fallbacks. For example,
if a link uses `--accent` and that token uses `--ink`, the trace reaches the link.
When a name has several definitions, copy one location from the trace and add
`--at path/to/tokens.css:12:3`. The output directory must be new. Compare its
CSS with the original before adopting the edit. Embedded styles contribute evidence
but stay read-only. No generated overlay is needed in the app.

The Python API exposes the same intermediate representation.

```python
from plume.css import load

sheet = load(".")
trace = sheet.impact("--ink")
trial = sheet.replace("--ink", "#19382f", at="path/to/tokens.css:12:3")
files = trial.compile()
```

The `plume.css/1` JSON graph contains ordered nodes, parent indexes and token
indexes into those nodes. A declaration carries its selector stack, enclosing
conditions, state mentions, priority and references. Standalone CSS spans are
half-open character offsets in the original UTF-8 text. Locations use one-based
lines and columns. Node indexes apply to a single snapshot. Compilation preserves
file boundaries, imports, comments and line endings outside the selected value.

These are possible dependencies across all selected themes. Only the browser
can establish which rules win for a specific element. Script-supplied variables
can have consumers without a local definition. Malformed source and invalid edits
fail. The CLI also refuses edits that introduce a dependency cycle within a rule.

With source selection configured, theme previews show potential consumers beside
the actual screen differences. Recordings save token definitions alongside the
screenshots. Checks against these recordings and pull request reviews highlight
changed definitions even when the edited theme is inactive on the sampled pages.
Only rendered changes require visual approval.

## Edit a theme in Plume Studio

Install the `visual` extra and Chromium as described below. Run the app from
its checkout, using a trusted local test host. If the project has a theme
launcher, point `PLUME` at the isolated Plume executable and use the launcher.

```sh
.venv/bin/python scripts/theme_preview.py studio
```

For an already running test host, run the following from the project root.

```sh
plume theme studio --url http://127.0.0.1:8000
```

Studio opens a private loopback URL in your browser. Keep the terminal open.
Use `--no-open` to print the URL without launching a tab or `--port` to
select the editor's port. Never share the URL. Stop Studio with Control-C.

1. Choose a page, width and color scheme. Studio renders the configured fixture in
   isolated Chromium. Click a visible element to inspect computed values,
   then open **Trace styles**. Pick a token under a declaration to see its
   source, scope and possible consumers. Clicking never activates a link or form.
   Studio asks Chromium to resolve competing declarations of the same property,
   including inherited aliases. Shorthands, fallbacks and nested selectors can
   leave extra candidates or gaps. Check **Computed values** for the result.
   A stylesheet path without a line means the source match was uncertain.
2. Choose a token. Check its source location and scope. Adjust its color,
   numeric value or CSS expression. Use **Compare live** to add another page,
   width or color scheme. Both views update as you type. Click the second
   preview to inspect it and swap sides. Select **Compare live…** again to close
   it. The editor changes the matching browser rule
   in memory. It reads `[tool.plume.design].include` to find the original CSS.
   Inline, ambiguous and unmatched definitions stay read-only.
3. Try the project's palette or one of the type, spacing, shape and motion
   experiments. They use the active screen and recognizable token names and units.
   Use **Undo**, **Reset** or **Revert** to discard an experiment. Drag the
   **Split** slider to compare the original and edited render. Choose **Pin view**
   to hold the current image while trying another direction. Changing page,
   viewport, scheme or scroll position releases the pin. Review always compares
   against the original source.
4. Select **Review** to recapture the configured matrix and inspect the
   before, after and pixel differences. A missing capture or horizontal overflow
   blocks application. A token can have no visible effect on these screens.
5. **Save patch** downloads a unified diff. **Apply to source** asks for
   confirmation and runs Git against the app checkout. It requires a successful
   review of those exact edits and unchanged source CSS. It does not stage,
   commit, push or update baselines.

For exported sites, pass `--reference-css DIR` once per generated CSS directory
alongside the project’s source list. Use distinct directory names and exclude
copies of authored CSS. A reference-only project can omit the source list.
These tokens are labeled **Preview only**. Review shows their effects and a
diff under `@preview/`. Revert all reference edits before saving or applying
a source patch. Make permanent changes in the upstream theme.

Restart after applying, switching revisions or rebuilding the host. Drafts last
for the current editor tab. Browser inspection covers accessible stylesheet rules.
Computed values come from Chromium. Matching declarations and alias paths are
evidence, especially when templates, inheritance or scripts supply other values.
Run the normal build and visual checks on the saved source to verify the shipped
stylesheets. Keep CI approval separate.

### Design from a brief

In **Tokens**, choose **Design from a brief**. Describe the feel and constraints,
for example “A quiet observatory at night. Give prose more breathing room.
Keep brass for actions and green for verified results.” Click **Prepare prompt**.
Inspect the prompt, copy it into your preferred assistant and paste its JSON reply
into Studio. No model or credentials are required by Plume.

For one-click generation, start Studio with a trusted executable you control.

```sh
plume theme studio --url http://127.0.0.1:8000 --generator /path/to/theme-assistant
```

**Generate three directions** passes the brief and editable palette to that program
as UTF-8 text on standard input. The executable runs with your account, environment
and working directory. Choose one you trust with the project and check where it
sends data. Plume never reads a command from app configuration or browser input.
The generator has 90 seconds to return only a JSON array on standard output,
for example for a project with `--paper` and `--gap`.

```json
[
  {"name":"Vellum","tokens":{"--paper":"#fff9ec","--gap":"1.25rem"}},
  {"name":"Porcelain","tokens":{"--paper":"#f8fbff","--gap":"1.5rem"}},
  {"name":"Graphite","tokens":{"--paper":"#e6e6e6","--gap":"0.9rem"}}
]
```

Studio offers unambiguous active hex colors, hex `light-dark()` pairs and
simple numeric tokens. Keep units intact. Aliases and compound expressions
stay in the source. If any option fails validation the draft stays unchanged.
The first direction opens in preview. Use **Pin view**, then switch in the
direction menu to compare. Each starts from the same draft. Switching replaces
later adjustments, which you can recover with **Undo**. Check real text contrast,
responsive layout and interaction states before applying a patch.

## Preview a theme

Install the optional visual tools in a separate environment and start your app on loopback.
Use public or synthetic data. The screenshots in the reports and baseline include visible text.

```sh
uv venv --python 3.14 .venv-visual
uv pip install --python .venv-visual/bin/python 'plume-pages[visual]==0.5.1'
.venv-visual/bin/playwright install chromium
export PLUME="$PWD/.venv-visual/bin/plume"
```

In the app’s `pyproject.toml`, choose representative screens and a small experiment.
The palette in the app’s own stylesheet remains the source of truth.

```toml
[tool.plume.theme]
widths = [390, 1280]
height = 844
schemes = ["light", "dark"]

[tool.plume.theme.pages]
home = { path = "/", ready = "main h1" }
account = { path = "/account", scope = ".app", mask = "[data-clock]" }

[tool.plume.theme.preview]
"--accent" = "#176653"
"--space-panel" = "1.25rem"
```

From the app root, run the experiment and open `.plume-theme/preview/index.html`.
Compare the two views or select **Difference** to highlight changed pixels.
Each screen runs in a fresh Chromium context. Plume captures the current page, sets existing
custom properties in memory, then captures the same page again. Closing the browser discards the changes.

```sh
"$PLUME" theme preview --url http://127.0.0.1:8000
"$PLUME" theme preview --url http://127.0.0.1:8000 --set='--accent=#394a92'
"$PLUME" theme preview --url http://127.0.0.1:8000 --theme trial.toml
```

A trial file contains just the quoted property assignments from the preview table.
Explicit inputs replace the sample. Repeated `--set` values take precedence over the file.
To keep a design, edit the corresponding definitions in the app’s existing token source.
Avoid shipping the experiment as a second stylesheet.

Each page takes a root-relative `path` and optional selectors. Use `ready` for an element
attached after rendering, `scope` for the element that defines the properties (default `html`),
and `mask` for genuinely volatile details. A missing ready or mask target fails the run.
With `frame`, Plume waits and masks inside the first matching iframe and tries the scope
in both documents. The report lists tokens outside a screen’s scope. A token missing from
every screen fails the run. A property can exist without changing any visible pixels.

### Stress-test a theme

Map four roles to existing custom properties. Use length tokens for spacing and corners,
a family stack for font and a color for accent. Keep these independent of the palette preview.

```toml
[tool.plume.stress]
font = ["--font-body", "--font-display"]
spacing = ["--space-unit"]
corners = ["--radius"]
accent = ["--accent"]
```

Run `plume theme stress --url http://127.0.0.1:8000` or use the same app launcher as
`preview`. Open `.plume-theme/stress/index.html` to compare the current theme with
compact monospace and roomy serif versions. Each runs on the configured pages, widths
and color schemes in a fresh context. The check never reads or updates a baseline.

A missing token, a role without a computed style change anywhere in the matrix, page or
frame overflow, clipped heading or control text, insufficient text contrast, a primary
heading with less emphasis than body copy or missing visible focus fails the check.
Plume probes focus without activating controls. The heading and focus checks are heuristics.
Contrast uses solid backgrounds and skips uncertain samples such as gradients. Review
those, pointer interactions and the reading order manually. Use `--json` for the same
results without images.

Two checks catch layout defects that fit inside the viewport.

- **Typography.** Plume measures the lines occupied by words in headings, including
  words styled with inline emphasis. The check fails if a word splits across lines,
  even if only its last letter wraps. Ordinary wrapping between words,
  explicit break opportunities and automatic hyphenation are allowed. This check
  covers horizontal Latin, Greek and Cyrillic text.
- **Surfaces.** When a rounded panel fills a plain wrapper, Plume checks for a
  visible wedge of the wrapper color between the panel and its surroundings.
  Remove an unnecessary background or match the corner radii. Inset panels,
  bordered frames, elliptical corners and complex backgrounds need visual review.

Run `plume css --sprawl` to review same-block duplicate values, single uses and tokens
without CSS references. The stress report includes this review when CSS sources are
configured. Keep distinct roles separate even when their current values match. Check
script references and public overrides before removing any names.

Set `stress: true` alongside `python` in the reusable workflow's `with` block to run
the same checks on the candidate and download the `theme-stress` artifact. A visual
approval cannot override a stress failure.

### Check visual regressions

Record from trusted, reviewed sources. Keep the reference independent of the code under test.

```sh
"$PLUME" theme record --url http://127.0.0.1:8000 --baseline /tmp/reference
# Change a token in the app, rebuild if needed and restart the local server.
"$PLUME" theme check --url http://127.0.0.1:8000 --baseline /tmp/reference --json
```

The default reference is `.plume-theme/baseline/baseline.json`. Save it as a versioned artifact
for repeatable checks on the same system, architecture, fonts and Chromium version.
For CI, restore the reviewed artifact before running `check`. Archive the HTML and JSON
in `.plume-theme/check/` even on failure. Use `--output DIR` to choose a different report folder.
After reviewing an intentional change, `record --replace` explicitly replaces the reference.
Recording rejects overrides. Preview and check never update it.

A comparison fails for any changed pixel by default. Set `channel_tolerance = 1` under
`[tool.plume.theme]` to ignore one level of RGB rounding or use `--max-pixels N` on
`check` for a per-screen budget. Horizontal overflow above one CSS pixel always fails.
Exit codes are 0 for success, 1 for a failed visual check and 2 for setup or capture errors.
Missing baselines, incompatible matrices, failed page loads and unstable captures fail closed.

This covers the selected viewports and initial states. Model additional states as fixture URLs.
Chromium uses a fixed locale and timezone, reduced motion, disabled screenshot animations and a
device scale of one. Use local assets and deterministic data. Plume restricts browser requests
to same-origin HTTP reads and blocks service workers and web sockets. Use trusted pages only.
Keep interaction and accessibility tests alongside pixel comparisons.

### Review changes on a pull request

Use the reusable [Plume visual review workflow](https://github.com/lbliii/plume/blob/master/.github/workflows/theme-review.yml)
with an app that has a `scripts/theme_preview.py` launcher, the theme table above
and a frozen uv development environment. Pin the caller to a reviewed Plume
commit. Set `plume-version: '0.5.1'` under `with` for the 0.5.1 release.
The runner installs the published visual tools in a separate environment and
rejects a version that differs from the pinned workflow's package metadata.
Omit the input to test the runner from the pinned source checkout. Both modes
use the same runner for both app revisions.

The comparison records the pull request's base and checks GitHub's proposed merge
on the same machine. It never commits or restores baseline images. On first adoption,
the base borrows the launcher and screen configuration only. Once adopted, the base
uses its own launcher and matrix. The app supplies public fixtures and deterministic data.

1. If screens change, open **Visual approval** in the run summary. Download the
   linked archive, extract it and open `index.html`. The picker marks every changed
   screen. Compare both versions and select **Difference** to locate changed pixels.
2. For a regression, push the fix. For an intentional change, a person with write
   access can post the exact approval line from the summary as a PR comment and
   choose **Re-run failed jobs**. The summary also provides a single terminal command.
3. The approval job checks the comment, author permissions, PR head and immutable
   artifact ID. A new commit or full recapture needs a fresh decision. Merge through
   normal review to make the new appearance the next reference.

Only the comparison job runs app code. It has read-only access and no publishing
credentials. The isolated approval job reads comments without executing app code
or downloaded artifacts. A failed build, broken fixture, incompatible matrix or
horizontal overflow requires a fix. Approval covers visual differences only.
Reports are retained for 14 days. To require this for merges, add the **Visual approval**
check to the repository ruleset after the first successful run.

## Trace a journey

```sh
plume describe examples/routes/dashboard --json
plume journeys examples/routes/dashboard --to /settings/team --max-clicks 2
plume journeys examples/routes/dashboard --html > journeys.html
```

Open `journeys.html`. The shortest route to the team page follows **Settings** and then **Team**. Rerun the middle command with `--max-clicks 1`. It fails because the destination requires two clicks. That’s a useful check if your design calls for a direct link.

For a route without enumerable values, pass a concrete URL with `--sample`. Journeys follow links in rendered markup. Use a browser to test visibility and script behavior, and a running host to test submissions and access. Keep reports with private labels or URLs out of the public build.

## Find the next command

- [Preview an edit and approve its affected routes](/docs/review/)
- [Check why a screenshot misses a changed link name](/docs/review/#why-a-screenshot-misses-an-accessible-name-change)
- [Find the owner of a stylesheet and compare builds](/docs/delivery/)
- [Serve a trusted application locally](/docs/hosting/)
