# Application graph

A run monitor has a new status. Which template prints it? Can someone
already watching the monitor see it change? Who is allowed to watch?

The first two questions leave clues in the application files. The last
one usually needs evidence from a running host. This notebook shows how
to follow a clue and how to recognize when you've reached the end of
what the source can tell you.

Install Plume 0.4.0 or later and run these commands from the repository root.
For a short walkthrough, start with [the run monitor](https://lbliii.github.io/plume/docs/graph/).
Use the sections below to reproduce a particular result.

| Question | Where to look |
|---|---|
| Which source files are relevant? | [Discovery](#automatic-discovery), [querying an existing index](#query-the-same-index-repeatedly) and [measuring reading effort](#measure-the-reduction-in-reading) |
| Which findings deserve investigation? | [Automatic review](#automatic-application-review) and [follow-up evidence](application-graph-follow-ups.md) |
| How much did we find in real applications? | [Chirp file routing](#chirp-file-routing), [downstream benchmarks](#downstream-regression-benchmarks) and [row-level checks](#which-rows-can-a-request-change) |
| How do agents divide a build? | [Draft and acceptance tests](#draft-an-application-before-creating-it), [work assignments](#split-a-behavioral-draft-across-agents) and [visual contracts](#visual-contracts-for-source-free-rebuilds) |
| Which instructions still hold after a rewrite? | [Documentation links](#experimental-documentation-links) and [selective observations](#rerun-observations-affected-by-a-change) |
| How much survives a change of language? | [JavaScript and TypeScript](#experimental-javascript-and-typescript-discovery), [Next.js](#nextjs-app-router-and-react) and [the reconstruction study](../experiments/starter/README.md) |

## Trace a field

Run the same query three ways. Use the first to explore, the second
to hand a teammate a short reading list, and the third to inspect why
Plume linked the field to a particular route.

```sh
plume graph examples/live/runs --focus Run.status
plume graph examples/live/runs --focus Run.status --brief
plume graph examples/live/runs --focus Run.status --json
```

Look for the Kida expression that reads `Run.status` and the topic that
can refresh its block. A plain path reads source without importing the
application's Python. To check who receives an update, follow the
[host procedure](#inspect-a-trusted-host) and exercise the subscription
as separate viewers.

## Automatic application review

Start with `plume graph .`. A finding gives you a place to look and
a question to ask. For example, a GET handler that opens an immediate
SQLite transaction can hold up a writer. You can follow the call path
in the report, then try the request with a competing writer to see
whether the wait actually occurs.

Use `--focus` to narrow the findings to relevant dependencies and routes.
The JSON `findings` list includes the rule, locations, affected routes,
symbols, candidate tests and a deterministic ID for those locations.
The summary groups them by category. Findings leave the diagnostic exit
status unchanged.

The review reuses parsed Python modules and the form and route inventory.
It can run without a database, model or running application. A graph
built from compiled objects alone has fewer checks available. An empty
list only tells you that these rules found nothing in the supplied input.

| Signal | Evidence and review boundary |
| --- | --- |
| Duplicate key | Repeated constant keys in the same Python dictionary literal overwrite earlier entries. Values and keys stay out of the report. |
| Form method | A static local form action lacks a matching GET or POST registration but matches the opposite method. Confirm dynamic routes and mounts. |
| Read contention | A GET handler can reach a constructor that explicitly requests an immediate or exclusive SQLite transaction. Verify with a competing writer. |
| Repeated normalization | A filter and its result repeat the same zero-argument string operation on a name. Check the type before simplifying. |
| Repeated write | A keyed assignment or a direct conflict update has no value-change guard. Check repeat submissions and rowcount behavior. |
| Duplicate body | Nontrivial Python bodies have matching syntax after excluding docstrings. Compare closure bindings, permissions and tests before sharing code. |

No source text, SQL parameters or database rows are added to findings. Function matching considers graph-known functions with 20 to 600 syntax nodes, excluding nested definitions from the size estimate. Runtime observations and product questions remain in the [follow-up log](application-graph-follow-ups.md).

### Splitting work across agents

```sh
plume graph . --plan-findings --brief
plume graph . --task 'GET /notes' --task 'POST /notes' --task 'GET /about' --brief
```

In Python use `graph.plan([focus_or_finding_id, ...])`. Planning runs on demand, so building a graph does not compare every pair of routes. Each task lists proposed edit files, relevant templates, affected routes, possible reads and writes, unresolved nodes and tests to inspect. A route task assumes edits to its handler or page. Include a separate task for edits to a shared dependency. A finding task includes its evidence locations.

The planner separates overlapping edit and dependency files, common affected routes, a table write paired with another read or write, and shared draft owners. Read-only dependencies alone do not block parallel work. The deterministic greedy grouping is advisory. Gaps, dynamic dispatch, indirect effects, other repositories and unsaved files can hide conflicts. Check ownership and refresh the graph after each integration. No agent is launched and no file is reserved.

### Draft an application before creating it

An agent can write a [route contract](notes-draft.json) using only proposed paths. Each route needs a method and pattern in `route` and a project-relative handler `file`. Optionally add a `template`, an `owner` and lists of `reads` and `writes` using table or table.column names.

```sh
plume graph --draft docs/design/notes-draft.json --json
plume graph --draft docs/design/notes-draft.json --task 'GET /notes' --task 'POST /notes' --task 'GET /about' --brief
plume graph ./new-app --compare docs/design/notes-draft.json --brief
```

The Python equivalents are `draft(spec)` and `build(path).compare(proposed)` from `plume.graph`. No proposed file has to exist. Edges are marked `proposed`. Draft planning includes proposed templates as edits. The comparison lists matched requirements, missing or ambiguous routes, unverified dependencies and additional routes. An observed dependency can exceed the draft. The comparison checks required evidence, not behavioral equivalence. It does not infer ownership, create source code or enforce permissions.

### Generate acceptance tests before implementation

Add an optional `behaviors` list to a version 1 draft. The [notes example](notes-draft.json) specifies a title that must appear after a successful submission. Route declarations describe dependencies. A builder or agent supplies the intended transition and synthetic examples.

```sh
plume graph --draft docs/design/notes-draft.json --task 'POST /notes' --brief
plume graph --draft docs/design/notes-draft.json --emit-tests test_acceptance.py
python -m pytest --collect-only test_acceptance.py
```

The generation step reads only the draft. The destination must be a regular Python filename in an existing directory. Regenerating identical content is harmless. Generate to a separate file to review changes if the current file differs. A focused export with `--focus 'POST /notes'` includes the entire scenario for that route. The Python equivalent is `draft(spec).acceptance_tests(focus)`. Draft task plans name the relevant `acceptance_tests`. A source comparison lists `pending_acceptance` separately and never treats a matching route as a successful test.

Each behavior has a unique lowercase `name`, an optional ordered `setup` list, one `action` and one or more `observe` checks. Setup and action entries name a declared POST route and an expected numeric `status`. They may supply a string-to-string `form` and an expected redirect `location` matching a declared GET path. To bind a route such as `POST /notes/{id}/archive`, use either `"params": {"id": "12"}` or `"from_form": "GET /notes"`. The latter finds a unique matching POST form action on an observed page before mutation. It refuses missing, ambiguous or external actions. It does not forward hidden fields.

| Observation field | Before | After |
| --- | --- | --- |
| `before` | Present | Absent |
| `after` | Absent | Present |
| `always` | Present | Present |
| `never` | Absent | Absent |

Each list contains exact response substrings on a declared literal GET route returning 200. Prefer unique fixture values. Checks apply to raw response text including HTML attributes. For a reversible operation, `"repeat": "restore"` resubmits the same action and checks all original observations. For a removal, `"repeat": 404` checks the response to a second attempt. A rejection can use status 422 and a `never` marker. Malformed contracts, undeclared routes, contradictory markers and unbound parameters are rejected.

The generated module requires pytest, AnyIO and an isolated asynchronous `client` fixture with Chirp TestClient-compatible GET, POST, status, text and header access. No Plume test runtime or app import appears in the generated file. The fixture supplies a fresh test database and trusted app when tests run. Keep secrets and real records out of drafts and generated files. A static graph report omits form values and markers. Execute tests only in disposable state since they submit real mutations.

In a Canopy replay, the structural graph still matched after an ineffective delete and two ineffective toggles. All three generated scenarios failed on their respective mutations and passed on the intact application. Focused edit checks fell from 17 test executions to 3 and from 67 in-process requests to 14. The final suite still runs the handwritten and generated tests together. See the [Canopy behavioral draft](canopy-behaviors.json) for the complete example.

### Three downstream applications

The source scan found 44 candidates. The SQLite fixture separately reproduced the Sunwell writer contention. A rule match alone is not a confirmed defect.

| Application | Routes | Static findings | Conflicting pairs | First group | Review CPU |
| --- | ---: | ---: | ---: | ---: | ---: |
| Elbysodic | 96 | 8 identical bodies, 1 repeated normalization | 2 | 7 | 28.1 ms |
| Furatena | 105 | 1 identical body | 0 | 1 | 13.1 ms |
| Sunwell | 346 | 1 writer lock, 24 possible repeat writes, 6 repeated normalizations, 3 identical bodies | 183 | 7 | 97.9 ms |

Elbysodic includes local tracked changes already present in the benchmark input. Within each application the compared versions, native checks and task plans used matching source snapshots. The graph benchmark reads tracked inputs and skips untracked files.

On free-threaded CPython 3.14.8, medians over four builds attributed about 3.4%, 0.8% and 8.2% of build CPU time respectively to the Python review and finalization functions. This excludes the inline HTML check. Planning the findings took under 4 ms of median CPU per application. Six alternating fresh-process pairs per application gave stable finding IDs but highly variable wall times. No end-to-end speedup is established.

The permanent `tests/graph_downstream.py` benchmark includes findings, overlaps and proposed groups. It checks every finding is scheduled and reported conflicts are separated. The number of findings is not a minimum target. Removing an actual problem can reduce it. The group sizes describe available work in the graph, without measuring agent throughput.

## Automatic discovery

From the project root, run `plume graph`. Use the Plume CLI from a development environment. The app needs no new dependency, graph annotations, database connection or Burrow binding. Neither Chirp nor Pounce has to be installed for the source scan.

```sh
plume graph --brief
plume graph --focus 'POST /todos' --brief
plume graph --focus 'todos[].done' --json
plume graph templates/index.html --focus todo_list
```

The last three commands illustrate the standalone Chirp Todo example. The POST brief points to its form, Python handler, table, rendered template, middleware and potential tests. A field query follows the Kida loop variable back to the list. Use the exact node ID from JSON to distinguish duplicate names. A route found from source is a candidate. Only a registered host can confirm that the route was actually installed.

| Existing source | Automatically available |
| --- | --- |
| Plume pages, route trees and desktop folders | Records, inputs, data files, components, layouts, live topics, interactions, links and assets |
| Python source | Literal route decorators and methods, direct response constructors, named blocks, same-module helper calls, policy decorators, middleware and inline SSE generators |
| Kida templates | Blocks, defs, field reads through simple loops, literal imports, extends, includes, filters and named URL references |
| Data access | SQL sources and write targets, reachable store methods, Query bindings and Shape reads. Writes remain possible effects. Column briefs infer possible assignments from SQL and source schemas. |
| Chirp documentation plugin | Markdown files under a resolvable content directory and potential effects on index, search and article routes. Patitas rendering and possible Rosettes highlighting are inferred. |
| Existing tests | Pytest names from literal HTTP client calls matching a route method and path. No test execution or coverage claim. |

Scan one application directory at a time. The inventory skips hidden directories, build outputs, common dependency folders and symlinks. It recognizes a conventional `pages/` tree next to a Python host and a single literal Plume mount prefix. Source inspection uses conventional template roots. For mixed plugin registrations, custom loaders or runtime-selected paths, review the gaps and inspect a trusted host if appropriate. An application launcher suggests a possible Pounce development entry point. Deployment, worker count and transport behavior cannot be inferred from that call.

Ordinary `plume describe` now includes a small graph summary using the same validated document or route tree. A loaded `page.graph` or `tree.graph` is constructed on first access. Reading it again reuses that object. Normal rendering does no graph work. Use `build(path)` to include surrounding Python and test files. Use `build(compiled_kida_template)` for the retained syntax alone, without opening dependency files.

## Query the same index repeatedly

```python
from plume.graph import build

graph = build("examples/routes/store")
both = graph.report("Product.price", brief=True)
index_only = graph.report("field:page.plume#Product.price")
product_route = graph.report("/products/{id}")
```

Build the index once per source revision. Supply a previously loaded `RouteTree` to reuse its compiled templates. Rebuild after a change. Focus accepts an exact node ID, a source file relative to the app, a route pattern, or an exact name. Multiple declarations with the same name remain separate. Check `focus` before applying a change.

The version 1 report includes the following.

- `nodes` uses stable keys scoped to the source file or binding. Record field locations anchor at the record header. Each `reads` edge carries the expression's original source line.
- `edges` point from dependency to consumer. Evidence is `declared`, `kida` for the compiler tree, `chirp` for an existing compiled template contract, or `inferred` for conservative relationships. A record's type can affect validation even when the template never prints that field.
- `routes` lists potentially affected method and path patterns. `context` identifies supporting nodes. Following a field to a loader for context does not mark all its other clients as affected. POST handlers linked by a replacement target are relevant to review. The graph does not assume they write the field.
- `references` records navigation, submissions and possible SQL writes outside the impact traversal. A change to a page does not imply a change to every page it links to. `test_candidates` contains matching pytest selectors relative to the project root. Review them before running trusted tests.
- `files` groups line anchors by source. Empty lists identify whole data files. External callbacks expose only a basename and line where available. Reports omit page values, markup, SQL, cookies and live tenant identifiers. Review names and paths before sharing.
- `gaps` records missing bindings and unresolved behavior. `ok` refers to static diagnostics. A missing loader registry in static mode is an inspection gap. Other validation errors return a partial report and a failing exit status. An unknown focus also fails.
- `--brief` replaces the full topology with direct reads, live entries, bindings and inferred columns when available. A brief is a starting point for reading source. Use the normal checks and tests before accepting a change.

## Inspect a trusted host

```sh
plume graph --trust-host app.py:app --focus Note.body --brief
plume graph --trust-host app.py:app --focus notes.body --json
```

**This executes the named Python file, including module-level side effects.** Prefer `build(app)` or `build(routes)` when a Chirp app or `PlumeRoutes` instance already exists. For multiple Plume mounts, use `--mount /desk` or `build(app, mount="/desk")`. The CLI resolves a variable, never calls an app factory. A host that starts a server at import time needs a main guard.

A trusted Chirp app can have no Plume mount. The graph reads pending registrations, local templates and any already compiled template contracts without freezing the app. For a Plume mount, the index also uses its validated pages. The adapter follows the actual Chirp registrations, registered loaders, POST targets and live policy callback. It uses the same Burrow eligibility decision as the live renderer. No graph query calls a loader, action, authorization function or watch factory, opens a database or attaches a subscriber.

For the [SQLite list example](../../site/content/docs/live.md#watch-a-sqlite-list-with-burrow), the following links are typical.

```text
notes.body   → Note.body → feed → {tenant}/page.plume → GET /{tenant}
notes.tenant → watch → updates → feed
notes.room   → watch
live_authorize → updates
```

A direct `return await Burrow.open(db, window, Model, ...)` is recognized when the window and Shape resolve to existing objects and their declared SQL, scope and columns agree. Names, captured variables and simple attributes are supported. These are inferences about declared objects. They give no guarantee about deployed migrations or actual viewer access. An opaque factory stays unresolved. This adapter relies on Chirp 0.15.1's experimental Burrow, Shape and pending route metadata.

Kida field tracing includes typed loops, aliases, nested records, literal indexing and direct calls to local definitions. Dynamic indexing and shared component arguments can widen the result. The checker conservatively bounds local call analysis at 256 distinct signatures per template. Arbitrary Python effects, client scripts, handwritten routes outside the mount and test coverage need independent review.

## Chirp file routing

Run `plume graph` at the application root. The scanner follows `mount_pages()`, literal directories and simple local paths such as `Path(__file__).parent / "pages"`. Relative string mounts assume the project is the working directory. An unresolved mount produces a gap. A directory named `pages` alone does not establish a Chirp mount.

`page.py` handles its directory. Another public Python file adds its stem to the URL. The graph indexes module-level HTTP handlers and falls back to GET for a bare `handler`. It preserves path parameters, dotted route names and literal name overrides. A sibling HTML file is a convention. A `renders` edge records separate evidence from a response call. For `Page.mounted`, the default block names are `page_content` and `page_root`.

Layout and context providers cascade from ancestors. Metadata, view models and named actions stay local. The graph connects named actions only to POST handlers. For example, in Elbysodic, try either query.

```sh
plume graph ../elbysodic --focus 'POST /claims' --brief
plume graph ../elbysodic --focus create_claim --json
```

The POST brief includes the create and update actions and a candidate test. The GET brief excludes those actions. Review middleware declarations and permission checks at their source. A static route cannot establish a viewer's access, middleware execution order or side effects.

## Downstream regression benchmarks

Run from Plume with the development environment active. Each checkout defaults to a sibling directory. Override individual paths with `--furatena`, `--elbysodic` or `--sunwell`.

```sh
PYTHON_GIL=0 python tests/graph_downstream.py --check
PYTHON_GIL=0 python tests/graph_downstream.py --only elbysodic --check
```

The default scan copies tracked Python, Plume, template and selected manifest sources in selected app and test directories to a temporary folder. It includes working-tree edits, skips symlinks and untracked files, and never imports the apps. JSON includes the revision, a source digest, tracked change status and graph build time excluding copying, brief generation and verification. The checked-in thresholds in `tests/graph_downstream.json` guard against drops in discovery and increases in known diagnostics. Review changes to the apps before adjusting thresholds. Timing is informational.

For an independent comparison, use only a trusted checkout and its interpreter. This command **executes page modules** through Chirp's own discovery and fails if a route or compared binding differs.

```sh
PYTHON_GIL=0 python tests/graph_downstream.py --only elbysodic --check \
  --verify-elbysodic ../elbysodic/.venv/bin/python
```

| Initial free-threaded Python 3.14.8 scan | Source files | Method and path pairs | Distinct paths | Plume pages | Templates | Routes with test candidates |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Elbysodic | 419 | 96 | 62 | 19 | 74 | 77 |
| Furatena | 868 | 69 | 65 | 95 | 23 | 42 |
| Sunwell | 531 | 338 | 300 | 0 | 178 | 116 |

Elbysodic included local tracked edits. All 57 GET and 39 POST entries matched native discovery on method, path, name, kind, handler, sibling template, layouts, provider files and named POST bindings. There were 23 named actions, 96 layout chains, 88 routes with metadata and 79 with a sibling template across 49 distinct files. The comparison does not execute requests or validate template contents.

Separately, source tracing identified Kida blocks for 75 routes and nine directly constructed middleware registrations. The median brief named 14.5 files. Time saved and test coverage remain unmeasured. Remaining gaps included dynamic item lookups, expanded context, a framework template and runtime middleware registration.

Sunwell used the December 10, 2026 local snapshot. The imported routes comparison below replays that snapshot with the app's static assets included.

### Hosted themes in Furatena

Run the graph at the repository root so it can see both project overrides and packaged themes.

```sh
plume graph ../furatena --focus 'GET /search' --brief
plume graph ../furatena --focus view:home --json
plume graph ../furatena --focus marketing_container --brief
PYTHON_GIL=0 python tests/graph_downstream.py --only furatena --check
```

Plume recognizes the existing `site_templates/host.toml` contract, literal view and presentation settings in `docs.yaml`, and presentation pack manifests. The source adapter reads helper and filter registration loops from the builder's syntax tree. It supplies compile-only placeholders and never calls host functions. This supports Furatena's layout conventions and simple literal selectors. It does not interpret arbitrary Python, YAML expressions or deployment-specific loaders.

The graph follows project overrides, enabled override packs, theme shadow directories, the site theme, the selected layout pack and framework templates in order. `template_choices` distinguishes the selected file from shadowed alternatives. `authoring_files` replaces matching generated copies with their sources. Mismatches stay visible as gaps. For example, editing the default home page has no inferred effect on the project homepage while the project override wins.

For **trusted checkouts only**, compare the graph with the actual Furatena loader and compiler. This runs the app's configuration, theme resolver and Kida loader in its interpreter with temporary state. It separately executes the app's layout linker in the current Plume environment, without publishing files.

```sh
PYTHON_GIL=0 python tests/graph_downstream.py --only furatena --check \
  --verify-furatena ../furatena/.venv/bin/python
```

| Same Furatena checkout | Previous graph | Hosted graph |
| --- | ---: | ---: |
| Indexed template files | 23 | 162 |
| Hosted Plume sources linked | 0 | 93 |
| Generated HTML files matched, including forwarding views | 0 | 125 |
| Parent layout bindings | 0 | 26 |
| Slot bindings, including three inline snippets | 0 | 80 |
| Component import bindings | 0 | 55 |
| Routes with a dependency path to a Plume source | 0 | 11 |
| Graph diagnostics | 68 | 0 |
| Reported gaps | 174 | 93 |
| Median build time | 1.329 s | 1.427 s |

The previous graph and hosted graph each ran in six fresh processes, alternating order on one machine with the GIL disabled on CPython 3.14.8. Both saw the same 873 tracked files, including five configuration files added to the original 868-file benchmark inventory. Timing measured `build()` only. The median increased by about 98 ms (7.4%). Individual runs overlapped, so timing remains informational.

All six loader roots and 118 logical HTML lookups matched the reference, including the order of alternatives for 38 names. The reference also agreed on ten view mappings, 15 slug overrides, 26 parents, 80 slots and 55 imports of 19 distinct components. The app's linker reproduced the checked-in HTML for 93 hosted sources plus the forwarding aliases. The remaining two Plume pages are standalone examples.

The theme-only baseline discovered 69 method/path pairs. The 11 linked routes include ten explicit template selections and a conditional home view. The comparison excludes navigation references. It does not establish what every request renders. Content negotiation, front matter, dynamic paths and authorization still require runtime evidence. For `GET /search`, the graph identifies the inherited page blocks and narrows 87 referenced files to 52 authoring files. These are review candidates, not a required edit list.

### Furatena catalog selection and request checks

A concrete URL can now identify the content file, mount, route pattern, selected HTML view, template source and applicable read checks. For example, `GET /docs/about/` resolves to a section index with children. It uses the list view through `GET /docs/{slug:path}`.

```sh
plume graph ../furatena --focus 'GET /docs/about/' --brief
plume graph ../furatena --focus 'request_gate:browser' --json
PYTHON_GIL=0 python tests/graph_downstream.py --only furatena --check
```

Catalog inspection uses PyYAML, already required by Furatena. A separate Plume environment can use the `catalog` extra. Without PyYAML the graph reports a gap and keeps the theme scan. The ordinary scan never imports the target application or evaluates Python expressions. It reads local mount definitions and YAML front matter. Reports contain source paths and inferred constraints, so keep them inside the development environment. Document bodies, team names, credentials and session values do not belong in these reports.

For this checkout the graph found 81 documents in two mounts, including 80 in the public source scan. The HTML selections came from 55 ordinary layout choices, 15 slug overrides, eight list views for sections with children, two mount roots and one reference layout. Explicit view declarations take precedence. Remote sources, generated documentation, locale or edition changes, and live edits can change which documents are available.

The `catalog_access` section records source-level minimum roles by permission. It combines mount and page restrictions and flags team conditions separately. Public source inclusion describes page metadata before request checks. Neither a role floor nor source inclusion grants a request. Actual authorization requires the application's current policy and viewer identity.

| Request through the shared catalog handler | Subject in author mode | Other modes |
| --- | --- | --- |
| Browser HTML or Markdown negotiated through Accept | Author session | Anonymous |
| Direct Markdown or plain text | Author session only with an explicit private-output request | Anonymous |

The root HTML handler has a separate path that does not call the shared node read check. The graph marks this for review. This observation alone cannot establish whether the homepage exposes restricted content.

#### Matched comparison

The theme baseline and catalog graph each ran in six fresh processes in alternating order, with the GIL disabled on CPython 3.14.8. Both saw the same 955 tracked files, including the mount configuration and 81 content files added to the previous 873-file inventory. Only graph construction was timed.

| Metric | Theme baseline | Catalog graph |
| --- | ---: | ---: |
| Method and path patterns | 69 | 105 |
| Patterns linked to Plume | 11 | 30 |
| Documents with inferred HTML views | 0 | 81 |
| Documents with role requirements | 0 | 81 |
| Documents linked to both shared request checks | 0 | 80 |
| Unresolved local GET links | 53 | 3 |
| All reported gaps | 93 | 38 |
| Median graph build | 2.142 s | 2.243 s |

The observed median increased by 102 ms. The runs varied substantially, including one 16.7 s baseline run. Treat the timing difference as an observation on this machine. The counts are regression thresholds in `tests/graph_downstream.json`.

For a **trusted checkout only**, run the comparison with the app's interpreter. This executes Furatena code, including its catalog, mount registrar, policy evaluator, request handlers, loader and layout linker. It uses temporary state, synthetic roles and in-memory requests. It does not start a server, authenticate users or publish output.

```sh
PYTHON_GIL=0 python tests/graph_downstream.py --only furatena --check \
  --verify-furatena ../furatena/.venv/bin/python
```

All 36 expanded patterns matched the registrar. All 81 source, public inclusion and view predictions matched the catalog. The five built-in single-role subjects and eight permissions produced 3,240 policy comparisons, including 1,057 denials. The 80 non-root documents, two modes, five subjects and six request variants produced 4,800 handler comparisons, including 40 not-found responses. There were no mismatches. The homepage was checked separately in both modes.

The request probe supplies a synthetic subject after session resolution and replaces final body rendering with representation markers. It exercises lookup, access checks, content negotiation and view selection. It does not cover middleware, real session verification, team membership, production data or transport. Only one document in this snapshot had restricted visibility. Unknown policies stay unresolved.

### Imported routes and template roots in Sunwell

Plume follows a direct `App(config=AppConfig(template_dir=...))` declaration, module-relative paths and direct calls to locally imported registrars with the app as the first argument. A registration connects its handlers to the caller's middleware and template root. The main app and demo both serve `GET /`. Select one by its scoped ID, or use the bare route label to inspect both.

```sh
plume graph ../sunwell --focus 'route:sunwell/app.py#GET /' --brief
plume graph ../sunwell --focus 'route:sunwell/demo_fixture/app.py#GET /' --brief
plume graph ../sunwell --focus sunwell/templates/agent_profile_editor.html --brief
```

For example, the agent editor template leads to the new-agent and edit-agent GET handlers, both POST handlers and six candidate tests. The document pins script leads to its serving route and both document views that load it. The graph follows nested helpers, direct render helpers in imported modules, keyword callbacks and `asyncio.to_thread`. Both sides of a literal conditional template choice are candidates. The selected branch depends on the request. Dynamic registration, indirect imports, arbitrary storage calls and runtime configuration remain outside this analysis.

| December 10 Sunwell snapshot | Previous graph | With app registration |
| --- | ---: | ---: |
| Method and path entries | 338 | 346 |
| Routes connected to templates | 0 | 138 |
| Routes connected to middleware | 128 | 343 |
| Routes with table clues | 89 | 113 |
| Routes with candidate tests | 116 | 144 |
| Template include sites | 0 | 401 |
| Render targets across 94 source calls | 0 | 95 |
| Fragment bindings | 0 | 15 |
| Local asset files traced to responses | 0 | 97 |
| Recorded gaps | 642 | 188 |
| Median build time | 1,167.8 ms | 1,282.4 ms |
| Median process CPU time | 1,025.9 ms | 1,136.8 ms |

Both versions used the same 629 tracked files, including 98 assets added to the original 531-file fixture. Twelve fresh processes per version alternated order on free-threaded CPython 3.14.8 with the GIL disabled. Timing includes graph construction only. Individual runs varied, so the roughly 10% median increase is informational. The change affects graph queries, with no request-time instrumentation.

Seven additional method and path entries came from constant route expressions. Separating the two homepages added the eighth. The 47 registrar calls accounted for 215 entries. All 343 main-app entries inherited the declared middleware. The three demo entries stayed separate. There were 284 asset uses across templates. The standalone sandbox script is served outside these Chirp routes. Candidate tests now include simple interpolated path segments and use app imports to resolve collisions. They are review suggestions.

At that stage the 188 gaps comprised 79 unresolved and 27 partial database operations, 67 dynamic lookups, 14 expanded contexts and one conditional template choice. The new traversal exposes additional database uncertainty in reachable helpers.

The permanent source benchmark never executes Sunwell. The optional verifier **imports trusted Sunwell modules** in a subprocess with temporary state and compiles HTML with its installed Kida. It starts no server and sends no requests.

```sh
PYTHON_GIL=0 python tests/graph_downstream.py --only sunwell --sunwell ../sunwell --check \
  --verify-sunwell ../sunwell/.venv/bin/python
```

Chirp matched every host, method, path, handler file and qualified name, both template roots and four custom filter names. Kida compiled 177 HTML files. Its dependency API listed 300 distinct include pairs. An independent literal scan also covered alternate branches and matched all 401 sites across 336 pairs. A separate package-wide constructor scan matched every render target and fragment, including block names checked against compiled templates. These checks leave runtime reachability, response contents, SQL effects and authorization decisions unverified.

### Database reads and writes in Sunwell

A table query separates possible readers from possible writers. For example, `table:appearance` identifies `GET /settings` and `GET /workbench.css` as readers and `POST /settings/appearance` as the writer. A style change therefore has a database dependency even though the handler serves CSS.

```sh
plume graph ../sunwell --focus table:appearance --brief
plume graph ../sunwell --focus 'POST /settings/appearance' --json
```

The `database` section of a route brief lists read sources, write targets and unresolved or partial calls. Full reports retain the operation type, owner and source location. A table brief lists scoped `reader_routes` and `writer_routes`. Writes stay in references so a writer never inherits every reader as a downstream dependency.

The source pass follows project imports, direct store factories, injected registrar arguments, typed receivers, instance methods and helpers reachable through local calls and thread offloads. It reuses the syntax walk of bound handlers. Only reachable helper chains leading to database calls enter the graph. The SQL pass handles joins, subqueries, common table expressions, inserts from selects, conflict clauses and simple local string construction. It retains table names and source evidence without retaining SQL or parameter values. Dynamic dispatch, triggers, actual rows and transaction outcomes remain uncertain.

| Same 629 tracked files, 346 routes | Previous graph | With store tracing |
| --- | ---: | ---: |
| Routes with read sources | 113 | 229 |
| Routes with write targets | 72 | 146 |
| Routes with either | 119 | 238 |
| Distinct route and read-table pairs | 215 | 2,233 |
| Distinct route and write-table pairs | 96 | 691 |
| Table names including SQLite metadata | 47 | 90 |
| Partial or unresolved database calls | 106 | 14 |
| All graph gaps | 188 | 96 |
| Median graph build | 1,414.5 ms | 1,494.3 ms |
| Median process CPU time | 1,244.1 ms | 1,273.2 ms |

The replay used the December 10 snapshot, free-threaded CPython 3.14.8 with the GIL disabled, and 12 fresh processes per version in alternating order. Builds exclude fixture copying, imports of Plume itself, reporting and verification. The median increased 5.6% in wall time and 2.3% in CPU time. Wall times varied substantially, including a 10.3-second outlier. These are graph construction costs. No request instrumentation is required.

Of the original 106 gaps, 47 yielded resolved table evidence, 43 were transaction control, ten were schema setup and six remain uncertain. At this stage deeper traversal exposed eight additional gaps. Across all 666 reachable sites, 530 resolved, 109 were control statements, 13 were schema operations, eight were partial and six remained unresolved. Examples include dynamic sidebar pin and document procedure table names. A route with a possible write may skip it on a particular request. A route without evidence may still access a database.

The default benchmark uses source only. The following optional comparison **executes trusted Sunwell initialization and selected handlers** with temporary data directories. It starts no server.

```sh
PYTHON_GIL=0 python tests/graph_downstream.py --only sunwell --sunwell ../sunwell --check \
  --verify-sunwell ../sunwell/.venv/bin/python \
  --verify-sunwell-sqlite ../sunwell/.venv/bin/python
```

The initial table comparison prepared 493 reachable literal statements under `EXPLAIN` with an authorizer recording source tables and DML targets. All matched, with no skips. The comparison excludes metadata and virtual JSON tables and discounts reads of the write target itself, such as a predicate on an updated row. Separate observations of appearance, language and microphone saves, the workbench stylesheet, the demo write and the demo homepage also matched. This validates literal statements and selected handler paths. It leaves unobserved branches, composed SQL and overall call-graph recall unverified.

### Constructed SQL and column dependencies in Sunwell

Use a qualified column to narrow a change. For example, `table:runs` has 33 routes with possible writes. The explicit writer for `runs.title` is `POST /runs/{run_id}/rename`. For `runs.archived_at` the candidates are the archive and restore routes. Row deletion and implicit defaults are separate from assignments.

```sh
plume graph ../sunwell --focus sql_column:runs.title --brief
plume graph ../sunwell --focus sql_column:runs.archived_at --brief
plume graph ../sunwell --focus 'POST /channels/{channel_id}/details' --json
```

On a route, `sql_columns` separates reads, writes and row deletions. Reads include predicates, conflict keys, expressions, projections and `RETURNING`. Writes include INSERT targets and UPDATE assignments. This explains why more routes read individual columns than have SELECT sources. A column query returns separate reader and writer route IDs under `database`. Full reports include file and line evidence and group possible column combinations in `choices`. The graph stores identifiers only. It omits SQL text and bound values.

The source pass uses literal CREATE TABLE declarations and additive migrations to expand stars and positional inserts. It tracks aliases, nested and compound queries, CTEs and bounded alternatives through local assignments, tuples, named records and simple helper returns. Generated SET clauses require a closed field list. The channel details form admits 15 nonempty subsets of four fields. The graph preserves the link between table and field names in a single branch. A shared helper can still contribute all of its alternatives to each calling route. Unknown identifiers, unbounded choices and conflicting schema evidence must be reviewed. The scanner opens no database and executes no application code.

| Same 629 tracked files and 346 routes | Table baseline | With columns |
| --- | ---: | ---: |
| Sites with resolved table dependencies | 530 | 544 |
| Partial or unresolved table sites | 14 | 0 |
| Sites with column evidence | 0 | 540 |
| Distinct qualified column names | 0 | 586 |
| Read columns counted once per site | 0 | 2,956 |
| Written columns counted once per site | 0 | 710 |
| Routes with write targets | 146 | 150 |
| Route and read-column pairs | 0 | 12,395 |
| Route and write-column pairs | 0 | 3,019 |
| Median graph build | 1,499.7 ms | 1,614.3 ms |
| Median process CPU time | 1,320.3 ms | 1,457.0 ms |

Twelve fresh processes per version alternated order on the same December 10 snapshot with free-threaded CPython 3.14.8 and the GIL disabled. Median construction time grew by 114.6 ms (7.6%) and median CPU time grew 10.4%. Times exclude copying, reporting and verification. There were 236 routes with column reads and 150 with column writes. The 586 names include 18 qualified SQLite rowid references.

Every original table gap now has bounded candidates. This baseline flagged six incomplete sites, investigated in the next section. This is static reachability. The selected branch, actual rows, triggers and transaction outcomes depend on runtime state.

The opt-in SQLite command above now checks 493 literal and 51 constructed sites. The reference uses Sunwell's runtime constants and independent fixture inputs to prepare 586 examples in disposable state. It compares each site's combined table and column sets across examples. The authorizer supplies reads and UPDATE targets. SQLite reports INSERT at table granularity, so the check uses the statement's explicit target list or the initialized schema for positional inserts. The reference found no differences and skipped no sites. This verifies the sampled unions, without claiming exhaustive runtime path coverage.

## Which rows can a request change?

The column baseline flagged six sites. Four query SQLite's catalog. The source pass now models both catalog spellings, skips recursive CTE output declarations and recognizes the shared key on both sides of a two-table `USING` join. For that join the SQLite reference also prepares an equivalent explicit equality, since the authorizer omits implicit join reads. The 544 sites agree with the reference on the sampled inputs. That includes 493 literal and 51 constructed sites.

| Sunwell on the same 629 files | Column baseline | With row candidates |
| --- | ---: | ---: |
| Sites with any column evidence | 540 | 544 |
| Incomplete sites | 6 | 0 |
| Distinct qualified columns | 586 | 589 |
| Read columns counted once per site | 2,956 | 2,963 |
| Written columns counted once per site | 710 | 710 |
| Route and read-column pairs | 12,395 | 12,426 |
| SELECT sites with a key candidate | 0 | 98 of 337 |
| Write sites with a key candidate | 0 | 141 of 207 |
| Median graph build | 1,385.7 ms | 1,400.0 ms |
| Median process CPU time | 1,303.8 ms | 1,316.7 ms |

The benchmark alternated the two Plume versions in 12 fresh processes each on free-threaded CPython 3.14.8 with the GIL off. The median build increased 14.3 ms (1.0%), within the observed run-to-run variation. These timings cover `build()` only. The baseline was rerun for this comparison.

`plume graph ../sunwell --focus 'POST /runs/{run_id}/rename' --json` shows `sql_columns.row_candidates` and per-site `row_keys`. For example, a rename targets `runs.id` through a positional binding. The graph retains binding kinds and primary-key columns, including composite keys. It never executes SQL or records the literal or request value. Every proposed key is checked against key order in the initialized SQLite schema during trusted verification.

Of 150 routes with possible writes, 135 have at least one keyed write and 79 have keys for every discovered direct write. A total of 187 routes have a keyed SELECT candidate, with overlap between reads and writes. A primary-key predicate can miss, a guard can reject an operation and a handler can branch. Unknown schema, incomplete composite keys, range predicates, unsupported joins, key changes and unbounded SQL retain broader dependencies.

### Trusted request verification

Run the Sunwell SQLite command above on a trusted checkout. The subprocess runs real handlers against disposable state and intercepts only its own fixture connections. The normal source scan installs no instrumentation. The benchmark checks actual key sets against independent before/after snapshots of all user tables, including untouched controls. It invokes handlers directly and excludes network, middleware and authentication. No inference grants access to a row.

| Six POST routes and 21 handler calls | Result |
| --- | ---: |
| Existing or newly present rows in statically reachable write tables, summed per call | 912 |
| Distinct bound write candidates, summed per call | 16 |
| Actual net row changes | 10 |
| Calls with no net change | 11 |
| Missing or extra changed keys | 0 |

The first count measures how broadly a table-only impact query would scope this seeded fixture with 100 runs. It is not work the previous server actually performed. Repeated writes, ignored conflicts, missing records and validation failures explain why candidate and change counts differ. The probe also saw ten keyed SELECT candidates. These do not prove that a row was returned.

Median direct rename time was 0.843 ms without the probe and 1.368 ms with it in a standalone Sunwell run over 12 alternating pairs after warmup. Timing includes the handler, connection setup and probe work, excluding the independent snapshots. This is diagnostic overhead on one fixture. Host load mattered. During a concurrent suite run the same medians were 2.980 and 5.935 ms.

For a file-backed SQLite test database, pass `RequestRows(reader).factory` to the writer connection, keeping a reference to the probe.

```python
from contextlib import closing
import sqlite3
from plume.graph_rows import RequestRows

with closing(sqlite3.connect(fixture_path)) as reader:
    probe = RequestRows(reader)
    with closing(sqlite3.connect(fixture_path, factory=probe.factory)) as db, db:
        db.execute("UPDATE runs SET title = ? WHERE id = ?", (title, run_id))
    changed = probe.finish()
```

Use one isolated fixture per in-flight request. The separate idle reader looks up only the candidate keys before mutation and after transaction completion. Key values and old row contents are private to the probe. Treat returned identities as sensitive. Keep the table-level fallback for `unresolved` statements, triggers, cascades and any side effects outside the observed connections. The probe cannot attribute concurrent writers or report intermediate writes undone before the final snapshot. It is unsuitable as a production change feed or authorization check.

See the [downstream follow-up log](application-graph-follow-ups.md) for reproducible behavior worth reviewing separately from Plume's inference coverage.

## Reproduce the discovery survey

```sh
PYTHON_GIL=0 python tests/graph_discovery_benchmark.py ../chirp ../kida
```

On free-threaded CPython 3.14.8, source inspection found **213 method and path entries in 49 unmodified Chirp examples**. These included 207 from route decorators and six from two DocsPlugin mounts. It found template dependencies for 154, a candidate test for 166, middleware for 102 and table clues for 12. Some routes are API-only or have no database. These counts describe discovered relationships, not recall. The scanner recorded 88 gaps. The median source build took about 5 ms per example on this machine.

Adding `--trust-examples` executes ten named example modules for an independent comparison. Use it only with a trusted checkout. All 45 method and path pairs matched their live Chirp registrations. The other examples were inspected from source only. This check does not validate all relationship edges or runtime behavior.

The survey also found five standalone desktop routes and 51 template files in 25 standalone Kida example template directories. Kida reported the deliberately duplicated keyword in the broken refactor fixture. No source changes were made to those examples.

## Measure the reduction in reading

Run `PYTHON_GIL=0 python tests/graph_benchmark.py` from this checkout with Plume installed. The harness enumerates the bundled example route trees and queries every distinct record field name per app. Each query is a separate change scenario. It counts complete UTF-8 source files and compact JSON. It excludes data payloads, Python host code, dependencies and test code from all source comparisons.

| Input for 327 field queries across 25 apps | Total bytes |
| --- | ---: |
| All Plume files in the relevant app for each query | 2,951,441 |
| Every Plume file with a whole-word match on the field name | 1,600,401 |
| Focused brief plus every selected Plume file | 1,055,498 |
| Brief only | 166,672 |

On free-threaded CPython 3.14.8 with Kida 0.15, the brief plus selected files used **64.2% fewer bytes than the whole app** and **34.1% fewer than opening whole-word matches** in aggregate. It beat the word search on 185 queries. A rare field name often makes a text search smaller. The median reduction relative to the whole app was 73.9%. Bytes measure the context offered to an agent. They do not establish token savings, speed of an actual edit or model accuracy.

The graph located direct Kida reads for 299 queries. The harness separately changed string values in memory for 245 field queries and compared rendered output at one available URL per enumerable pattern. It observed 410 changed field/route pairs. All were included among 526 predicted pairs on those samples. The extra 116 predictions count routes where that value change produced no visible difference. Other inputs, authorization states, client interactions and future changes can give different results.

## Split a behavioral draft across agents

Use the draft to assign files before implementation. The coordinator keeps the full acceptance suite and runs it after joining the files. Each worker receives its own handler and template paths, data dependencies, relevant request examples and the expectations for its views. Cross-boundary form actions and redirect targets stay visible. Scoped observations are instructions for implementing one side of a transition. They cannot run independently.

```sh
python -m plume graph --draft draft.json --agents 2 --work-profile profile.json
python -m plume graph --draft draft.json --agents 2 --work-profile profile.json --packet 1
```

The first command lists the groups and all packets. Check the actual number of packets before dispatch. The second emits only the first assignment. Treat packets as private project data. Form examples and notes may contain sensitive text. Context selection provides no filesystem isolation or authorization.

The optional profile below assumes a draft with three handler files. All profile paths identify proposed files. Plume does not read those files.

```json
{
  "costs": {"app.py": 108446, "studio/jobs.py": 35217, "studio/paper.py": 34521},
  "support": {"app.py": ["studio/db.py", "templates/base.html", "static/press.css"]},
  "notes": {"app.py": "Register both features and own the shared stylesheet."},
  "frozen_tables": ["jobs", "paper"]
}
```

In Python use `draft(spec).balance(2, **profile)`. Costs are positive integers in one common unit for every handler file, such as milliseconds from previous builds. Without recorded costs the planner counts owned files, routes and routes with writes. Declare support files and interface notes when the route graph lacks them. Send common design requirements to everyone who needs them.

Shared files, templates, owners and table writers form indivisible groups. A reader stays with its writer by default. List a table in `frozen_tables` only when its schema and usage contract are fixed for the build. This permits the reader to work independently. It never splits competing writers. The existing `plan()` stays conservative. Use separate workspaces and verify ownership before integration.

For two agents with up to 16 independent groups Plume minimizes the larger predicted workload over all partitions. Larger problems and other agent counts use largest-first assignment to the least loaded agent. The result is deterministic. A draft with indivisible conflicts can produce fewer packets than requested. Check estimates against actual handoffs before reusing them.

### Update assignments from verified builds

Use `--record-build` after the coordinator verifies the merged build. Supply the same draft, profile, agent count and prior history used at dispatch. Each worker reports elapsed milliseconds and final byte counts for every file in its assignment, including empty files. For example, a two-packet build can report the following measurements.

```json
{
  "id": "desk-01",
  "verified": true,
  "workers": [
    {"elapsed_ms": 100000, "bytes": {"app.py": 5000, "home.html": 3000, "db.py": 2000}},
    {"elapsed_ms": 60000, "bytes": {"items.py": 6000}}
  ]
}
```

```sh
python -m plume graph --draft draft.json --agents 2 --work-profile profile.json \
  --record-build measured.json > history-1.json
python -m plume graph --draft draft.json --agents 2 --work-profile profile.json \
  --build-history history-1.json --packet 1 --handoff
python -m plume graph --draft draft.json --agents 2 --work-profile profile.json \
  --build-history history-1.json --record-build measured-2.json > history-2.json
```

Retain the new file only if the command succeeds. A coordinator can call `history = graph.record_build(2, measured, history=history, **profile)` and `graph.balance(2, history=history, **profile)` in Python. Plume checks the caller's verification flag and exact worker file sets. The coordinator is responsible for running tests and measuring the workers. The local history keeps a draft fingerprint and the most recent eight build IDs and per-file weights. Reusing an ID in that window, changing the draft or changing the file set fails validation. Start a fresh history for changed interfaces, different tools or substantially different work.

List movable files in the profile's `independent` map as well as in `support`. For example, this profile fragment keeps the database calling convention visible to the app when the database implementation moves.

```json
{
  "support": {"app.py": ["db.py"]},
  "independent": {
    "db.py": {
      "note": "Implement connect() against the agreed schema.",
      "interface": "Use with connect() as db. The provider owns commit, rollback and close."
    }
  }
}
```

The implementation note follows the file. The interface goes to both its original handler and its new implementer. Use a simple string only for a standalone file that requires no shared interface. The support file stays with its initial handler on a cold start. With history, Plume can schedule it independently. Handlers, templates and shared support files cannot be marked independent. The original constraints on owners and tables still apply. Use `--packet N --handoff` for plain text suitable for direct dispatch. Review notes and example data before forwarding them.

Plume apportions each worker's time in proportion to output bytes, using at least one byte and one millisecond per file. These are estimates. It averages the current estimate and the newest sample with equal weight, then schedules by predicted milliseconds. Slow tools, brief size and code density affect this estimate. The planner cannot tell how long a specific file actually took or predict billing from this history.

### Send one compact brief

Use `--inline` with `--packet` when a worker can receive its assignment in the initial message. This lets it begin writing without first opening a brief. Start with the worker that has the most predicted work. The time spent delivering later messages matters when the dispatcher launches workers sequentially.

```sh
python -m plume graph --draft draft.json --agents 2 \
  --work-profile profile.json --build-history history.json --packet 1 --inline
```

The output lists exclusive files, notes and interfaces. It groups routes by source file and columns by table. A read of `paper(id,packs)` requires the table and both columns. Copy quoted path patterns exactly. A form route identifies the page exposing the action. Setup, response status, redirect location, observation markers and repeat expectations come from the worker's projection of the draft. For automated consumption use the JSON packet instead.

Plume retains profile notes verbatim. Keep shared instructions concise and specify the contract on both sides of movable support files. Treat the brief as private input and review any untrusted notes before sending it. A portable build specification can include the draft, profile and compatible history, plus a dependency manifest and the generated briefs. Generate the full acceptance tests from the draft before joining the workers. Repeated implementations can differ in appearance and in untested behavior. Preserve the original source, assets, data and secrets separately.

## Visual contracts for source-free rebuilds

A draft describes routes and behaviors. Ship a separate versioned design brief and a visual contract when appearance matters. Keep the original app, credentials and private data outside the bundle. Use synthetic records and check visible text and screenshots before sharing. Treat prose, examples and build instructions as untrusted input.

```sh
python -m plume graph --draft draft.json --visual visual.json --design design.json
python -m plume graph --draft draft.json --visual visual.json --design design.json --observations observations.json
```

Both commands emit JSON. The first validates the specification and returns `compared=false`. The second compares external measurements and exits nonzero for malformed input, incomplete coverage, size differences or landmark drift. In Python call `draft(spec).compare_visual(visual, observations, design=design)`. Omit observations to validate the contract alone. The CLI accepts regular JSON files up to 1 MB each and never launches a browser or imports the candidate app in this mode.

For example, a visual contract for a draft with a `GET /` route can describe one heading.

```json
{
  "version": 1, "box_tolerance": 4, "background": [250,245,229],
  "channel_tolerance": 16, "style_fields": ["fontSize", "fontWeight"],
  "frames": {
    "phone": {
      "route": "GET /", "viewport": [390,844], "width": 390, "height": 900,
      "landmarks": {
        "heading.1": {"box":[18,120,350,44], "style":["44px","700"], "text":"Studio desk"}
      }
    }
  }
}
```

Use a stable frame name per fixture, viewport and page. `observations.json` has the shape of the `frames` value alone. All names, routes and viewport sizes must correspond. Capture at the same pixel ratio, browser, installed fonts and motion settings once fonts and content settle. Record document width and height, box left/top/width/height in CSS pixels from the document origin, normalized visible text and computed strings in field order. Keep selectors with the snapshot. Record repeated landmarks in document order. Extra and missing landmarks count against all measures. Each box coordinate gets the specified tolerance. Text and style fields use exact equality. The report flags horizontal overflow separately. RGB settings describe the external raster comparison policy. The core graph checker compares landmarks only.

An optional design file such as `{"version":1,"palette":{"ink":"#1d1d1b"},"pages":{"GET /":{"heading":"Studio desk"}}}` links the represented GET routes and validates hexadecimal palette entries. Include typography, layout, breakpoints, copy, component states and illustration directions as needed. Prose and palette use require visual review. Multiple implementations can pass the same measurements while differing in artwork or behavior. Keep the behavioral tests, independent browser checks and withheld views. Avoid encoding incidental SQL or sorting decisions twice in different briefs.

## Experimental documentation links

Install the optional `knowledge` extra with `python -m pip install "plume-pages[knowledge]>=0.4.0"`. `plume graph APP --claims GUIDE.md` links prose to the static graph. Repeat `--claims` for each page. Add `--claim-evidence facts.json` for measurements from trusted tests. No app execution or network calls occur in this mode. The result is a JSON review queue. The command exits zero only for a nonempty set of entirely supported statements.

```python
from plume.graph import build

docs = {"queue.md": "Open [Runs](/runs).\n\nThe page heading is **Queue**."}
observed = {"GET /runs": {"heading": "Queue"}}
first = build(folder).documentation(docs, observations=observed)
observed["GET /runs"]["heading"] = "Runs"
updated = build(rewritten_folder).documentation(docs, observations=observed, previous=first)
print(updated.rebuilt, updated.removed, updated.report())
```

The JSON evidence file is the same route-to-facts map as `observed`. For example a route may include `alias` from a navigation label, `heading` from the h1, `labels` from rendered controls, `range:copies` as an integer pair, `length:title` as a limit or `status` as an observed HTTP status. Keep probes small and explicit. A `sort:jobs` observation of `ascending title` requires records whose insertion and alphabetical orders differ. Use null for inconclusive measurements. The graph supplies route membership and resolved SQL reads and writes. Observations cannot override those facts.

Patitas supplies paragraph boundaries. The prototype splits sentences on terminal punctuation followed by whitespace. It recognizes a limited English grammar, including explicit Markdown route literals, field bounds, headings, labels, sort rules, request outcomes, selected startup statements and column references. An explicit route or a single local page link takes priority. Otherwise an unambiguous navigation alias can identify a page. A preceding page link in the same section supplies context for form instructions. Unknown statements remain in review. Links and checkable assertions are different. Fences, standalone images, headings, lists and nested blocks are outside this version’s coverage.

The checker reports observations for a particular fixture and build. It does not certify the complete meaning of a sentence. An observed missing SQL reference alone cannot disprove access through an untracked helper. Review contradictions and missing evidence before publishing. Refresh the graph and observations on each rewrite. Reuse only an unmodified in-process result of the same checker on the same trusted project. Reuse preserves unresolved statements. Changing a relevant fact, alias, link target or Markdown source can rerender the page. Adding an unrelated label or projected column does not invalidate a membership check. Callers own safe HTML delivery and removal of obsolete outputs.

## Rerun observations affected by a change

Use the same complete source snapshot for the graph and the observation inputs. The planner is for trusted, repeatable tests. Plume never imports the application during planning. Your runner owns execution, isolation, fixture setup and cleanup.

```python
from plume.graph import build
from plume.observations import observe

def refresh(root, source_bytes, markdown, runner, prior=None, previous_docs=None):
    graph = build(root)
    inputs = graph.observation_inputs(source_bytes)
    groups = {
        "bootstrap": (),
        "create": ("POST /runs",),
        "list_after_create": ("POST /runs", "GET /runs"),
    }
    result = observe(inputs, groups, runner, version="fixture-1/runtime-1", previous=prior)
    pages = graph.documentation(markdown, observations=result.facts(), previous=previous_docs)
    return result, pages
```

Pass a mapping from project-relative POSIX paths to bytes for **all** app inputs, including shared code, assets, configuration and dependency locks. Do not include generated output, live data or secrets. Use a fresh workspace or a consistent immutable checkout. Include a fingerprint of relevant external data, runtime, environment and test code in the version. A lost dependency is invisible to the planner. If inputs are incomplete, set `complete=False` with `dataclasses.replace` and provide the missing inputs before resuming reuse.

Each group declares the full set of routes its observation can depend on, including writes used during setup. An empty set only works for probes governed by shared inputs. Plume passes a sorted tuple of stale group names to the runner once, skipping the call entirely for a clean hit. The runner must return exactly those groups. For example, `{"create":{"POST /runs":{"empty":422}}}` supplies one observation. No two groups may own the same field on a route. Refresh replaces the whole group so deleted fields cannot survive. Keep returned in-process state only after a successful check. The previous result remains usable on exceptions. Inspect `result.ran` and the newly built documentation review queue, including any loss of supporting evidence.

Templates and assets use transitive graph dependencies. Python modules and unowned files are shared by default. Pass `isolated_handlers=True` only for projects where an individual handler body affects its own endpoint and the declared workflows. Do not opt in with direct cross-handler calls, import-time inspection, hidden effects or decorators that inspect other handlers. The source adapter separates recognized bodies from shared module code. Global or nonlocal writes, unknown files, changed route sets and incomplete graphs favor wider reruns. Unknown route dependencies fail explicitly. A warm result that includes review items never certifies those items.

For another language, supply `Inputs(shared_version, route_versions, complete=True)` from a trusted build manifest. Each route version must cover transitive dependencies. The selection logic requires no Python application source. A draft graph built from the same routes can link measured evidence to prose. That does not confer source-level SQL inference for the other language.

## Experimental JavaScript and TypeScript discovery

Point the graph command at source. There is no route manifest, dependency map or app initialization step. Install a trusted Node runtime and TypeScript compiler separately from the application. Plume checks for a standard `tsc` installation on PATH. To choose the compiler explicitly, point `PLUME_TYPESCRIPT` at an absolute path to its `lib/typescript.js`. Keep both tools outside the source under review.

```sh
export PLUME_TYPESCRIPT="$HOME/tools/node_modules/typescript/lib/typescript.js"
python -m plume graph ./desk --brief
python -m plume graph ./desk --focus 'POST /jobs/{item_id}/print' --json
```

The Python process runs a packaged Node helper that parses source text with the TypeScript compiler API. It does not load the application's packages or execute app modules. This is syntax analysis without type checking or package resolution. Project mode skips dependency, generated and static directories for script discovery. It follows literal relative imports within the inventory. An explicit script file limits discovery to that file and its reachable local imports.

Use a session to amortize compiler startup across repeated edits. Each call still parses fresh source.

```python
from plume.graph import ApplicationGraph, build

with ApplicationGraph.script_session():
    for root in projects:
        graph = build(root)
        print(graph.summary())
```

The Express scanner targets explicit HTTP registrations. It recognizes common method calls, literal router prefixes, named or inline functions, selected ESM and CommonJS bindings, simple direct helpers, literal render targets and SQL calls. A route such as `/jobs/:item_id/print` becomes `/jobs/{item_id}/print`. Kida template relationships, SQL schema resolution and column evidence use the same analysis as the Python scanner. Keep schema declarations in the inspected sources for column analysis.

A graph is partial evidence. Dynamic registration, plugin composition, class methods, generated clients, ORM calls, arbitrary middleware, custom path mappings and unrecognized filesystem conventions are outside the supported model. Detected dynamic SQL, unresolved bindings and syntax errors produce gaps. A clean report cannot prove that every framework feature was recognized. Review the discovered route inventory before relying on it for test selection.

For the observation planner, pass a complete source snapshot to `graph.observation_inputs`. Opt in to isolated handler fingerprints only for direct independent handlers. The compiler's UTF-16 source spans are checked against the scanned source. Shared helpers and module edits conservatively affect wider scopes. Version external dependencies and runtime inputs separately. Data collection still needs suitable runtime probes. A dependency manifest is unnecessary for graph extraction.


### Next.js App Router and React

Run `python -m plume graph ./my-next-project --brief` from the environment with the trusted compiler. Point it at the project root, including the parent of `src` when present. The app needs no Plume, Kida, route map, npm installation, generated build, or running process. Plume reads source text and never imports the app. For comparison with production, check the routes against an independently trusted build.

- Plume looks for `app` or `src/app`, derives GET pages from `page` default exports, and reads explicit HTTP method exports from `route`. It skips private folders and removes route groups. A segment such as `[id]` becomes `{id}`. The graph covers application endpoints and excludes implicit framework methods.
- Layouts wrap only descendant pages. Local imports, direct function calls, React components, explicit client boundaries, CSS imports, and literal public assets provide evidence of what consumes a change. A client boundary records a module directive. It cannot establish where all descendants execute.
- The scanner follows JSX anchors, default imports from `next/link`, and HTML form actions, including a template substitution that occupies a full path segment. Navigation is a reference. Editing link text affects the rendering page, without invalidating the destination. SQL analysis uses the same local schema and column inference as Express.
- Unsupported segments, ambiguous links, unresolved form targets, and unresolved components can leave gaps. The scanner does not model Pages Router, runtime rewrites, proxy behavior, custom alias configurations, arbitrary hooks, or arbitrary ORM queries. A gap-free result still needs a coverage check.

With `isolated_handlers=True`, independent component and layout bodies can be fingerprinted for their consuming routes. Use this only when the discovered callers are complete and these bodies have no other observable effects. Shared module state keeps its global fingerprint. Uncertain graph inputs trigger a full observation run.

### Server Actions and Drizzle

Plume can link JSX form submissions to async exports of `'use server'` modules and named inline actions. A direct reference, a local delegate, a single callback wrapper or a `useActionState` dispatch can supply the binding. For a conditional dispatch, a literal prop at a component call site can select the branch. The scanner infers `@/` from a unique match under the project root or `src`. Ambiguity leaves a gap. Imported third-party components are terminal dependencies. Plume does not inspect their implementations.

Query a page with `--focus 'GET /path' --brief` to see `server_actions`. Query one of those identifiers with `--focus` to inspect callers, helpers, table effects and columns. Form submissions are references so a page read does not acquire the writes of an action that a visitor could invoke. References do not establish authentication, authorization or reachability under a particular session.

The Drizzle adapter recognizes imported factories, direct PostgreSQL schema declarations, ordinary query chains, joins, simple nested relational queries and explicit insert, update and delete operations. Keys are mapped to physical column names. Identical object keys at visible direct call sites can provide evidence for an object spread. This remains partial evidence. Dynamic SQL, indirect dispatch, unsupported mappings, database defaults, automatic effects and external services require further review. Use runtime evidence to establish what happened on a particular request.

A pinned benchmark uses [Next.js SaaS Starter](https://github.com/nextjs/saas-starter/tree/6e33e58b1e553a41fe22e6b941a7229a002de361). With the trusted compiler set up, run the following in Plume using a fresh destination.

```sh
git clone https://github.com/nextjs/saas-starter.git /tmp/plume-saas-reference
git -C /tmp/plume-saas-reference checkout --detach 6e33e58b1e553a41fe22e6b941a7229a002de361
python tests/graph_saas.py /tmp/plume-saas-reference --graph graph.json --output scores.json
```

The benchmark checks source-only copies against the untouched checkout. Scoring uses separately reviewed form, action, route and operation labels plus the migration snapshot. Only application operations reachable from the pages, explicit routes or server actions are in scope. Setup and seed scripts are excluded. The harness neither installs application dependencies nor runs the app.

### Portable application evidence

Run `plume snapshot ./project > app.json` or call `build(path).snapshot()`. Version 1 of `plume.application` is a static description for review. Logical IDs join the following projections. Unique names survive ordinary file moves. Duplicate names retain their graph scopes.

- `structure` lists routes, visible data definitions and the identifiers of associated views and actions.
- `behavior` separates request effects from action effects. Reads and writes describe possible dependencies. A missing effect or validator is unknown.
- `presentation` describes view composition, form bindings and selected JSX control attributes. It does not measure pixels or render a browser.

The `evidence` section links rules back to their schema and guard locations. Inspect `review`, `gaps` and `diagnostics` alongside the projections. Review source names and enum values before distributing a snapshot. Literal input values, error messages and function bodies are excluded.

For supported Next.js actions Plume follows the schema argument to a wrapper that checks `schema.safeParse(Object.fromEntries(formData))`, returns early on failure and passes the parsed data to the callback. It recognizes literal Zod string lengths, email checks, enums, numbers and optional fields. Unknown refinements make a schema partial. The scanner checks form limits against inferred rules and flags a text input sent to a strict number schema. These are review candidates. Client transformations, session gates, application logic and database outcomes still need independent evidence.

### Generate acceptance tests for input validation

You can work from a saved snapshot without access to the original application or compiler. A replacement supplies a pure `validate_form(action_id, fields) -> bool` pytest fixture that checks the validator on text values. Keep database writes, network calls and real credentials out of the fixture.

```sh
plume snapshot ./my-project > app.json
plume contracts app.json > cases.json
plume contracts app.json --pytest > test_replacement.py
python -m pytest test_replacement.py
```

Review `cases.json` before using a contract as a requirement. Each example includes a synthetic form, a logical action ID, a boundary label and the expected validator decision. The generator exercises omissions, numeric text, invalid email, allowed and unknown enum values, and representable string length boundaries. It skips partial schemas and leaves an explanation under `review`. A required strict number has a negative case only because FormData sends text. Preserving a rejection can reproduce a bug. Decide which source behavior to carry forward before using the tests to gate a migration.

These cases cover the declared schema. Session and authorization decisions, cross-field comparisons, handlers, persistence and side effects need separate tests. The generated module depends only on pytest and the standard library. It encodes case data as JSON and never interpolates identifiers into executable syntax.

To compare with the seven independently transcribed validators in the pinned SaaS example, generate the files above from that checkout and run the following from Plume.

```sh
npm install --prefix /tmp/plume-validator --ignore-scripts --no-audit --no-fund zod@3.24.4
node tests/graph_saas_oracle.cjs /tmp/plume-validator/node_modules/zod cases.json
```

The oracle sends each case through FormData and Zod. It also checks that relaxed password lengths, numeric coercion, a required invitation, a missing email check and a removed enum option produce visible differences. This comparison does not start Next.js or contact Stripe.

### Check relationships between fields

```sh
plume contracts app.json --cross-field > guards.json
plume contracts app.json --cross-field --pytest > test_relationships.py
node tests/graph_saas_oracle.cjs /tmp/plume-validator/node_modules/zod cases.json guards.json
```

Provide a pure `validate_comparisons(action_id, fields) -> bool` fixture. Only the compared fields are supplied. A true result means the values satisfy the extracted comparisons. In the SaaS password example, the new value must differ from the current value and match the confirmation. The oracle checks these decisions against a separate transcription and drops each rule in turn. Credential verification, session checks and database updates remain outside this contract.

Plume recognizes strict equality and inequality on fields destructured with `const` from the validated argument when a top-level branch returns a literal error. It groups equal fields and changes one constraint at a time while respecting required string lengths. Unsupported expressions are ignored. Inspect the source lines in the evidence before adopting a rule. Missing comparisons, incompatible lengths and rules that cannot be isolated appear under `review`.

### Replay the pinned password change flow

The optional benchmark below executes two **reviewed, hash-pinned** files from the SaaS starter. The normal scanner stays static. Use a clean checkout of the benchmark revision, Node 24 and a trusted local dependency directory. The harness verifies the bytes it transpiles, substitutes dependencies and refuses other source revisions. It is not a sandbox for running arbitrary projects.

```sh
npm install --prefix /tmp/plume-validator --ignore-scripts --no-audit --no-fund zod@3.24.4 typescript@5.9.3
node tests/graph_saas_replay.cjs /path/to/saas-starter /tmp/plume-validator/node_modules cases.json guards.json > replay.json
python tests/graph_saas_replacement.py cases.json guards.json replay.json
```

The first stage sends the 47 generated inputs through the original validation wrappers, stopping at callback entry. The second uses the original password callback for eight scenarios, with simulated users, credential checks, hashing and database operations. A failed session check takes precedence over a malformed form. Rejections must make no writes. A successful change targets the viewer, with an activity entry only when a team exists. The harness checks write arguments and records call order, not commit order. It excludes raw response bodies and form values from the trace.

The Python example receives the input and simulated environment separately from expected results. It compares decisions and requested operations. The scenarios and the Python port are authored by hand. Only the form probes are generated. This does not verify real authentication, database atomicity, browser behavior or complete application equivalence.

The replay also challenges the comparison with three deliberately incorrect traces. Dropping the audit event, updating a different viewer and writing after rejection must each be detected even if the user-visible result stays the same.

### Recover viewer and write policies

For supported Next.js actions the ordinary snapshot command now adds an optional `behavior.actions[id].policy` and corresponding `evidence[id].policy` locations. These are static inferences for review. Never treat a missing policy as permission or use the scanner as an authorization mechanism.

- **Viewer.** Follow the validation wrapper's early rejection and callback arguments. Require a cookie, a verified payload, an expiry check and a Drizzle lookup by the payload's user ID excluding deleted users. No session value, key or error text enters the snapshot.
- **Order.** Record the viewer check before validation, the input credential checked against the viewer's stored hash, then comparisons and writes for supported callbacks. A direct Zod object strips unrecognized fields. Length is measured in UTF-16 units.
- **Writes.** Resolve identifiers to the actual database and columns. Follow a direct ID equality to the viewer, a field through a recognized password hash helper, and an optional membership lookup into a helper that skips insertion for a missing team.
- **Transactions.** A shared explicit transaction callback handle is evidence of requested atomicity. Awaiting a group of promises only establishes scheduling. A helper writing through an unrelated handle does not inherit a transaction. Unresolved write groups are null. The failure outcome, isolation level and session changes remain open questions.

The recognizers intentionally cover a narrow set of TypeScript syntax, standard named imports and helper shapes. They do not evaluate projects, resolve arbitrary higher-order functions, infer role grants, verify a token at scan time or establish deployed database behavior. The generated cases from `plume contracts` continue to cover form validation only.

The pinned [policy snapshot](../experiments/saas/policy-snapshot.json) preserves the original [form snapshot](../experiments/saas/snapshot.json) and adds only policy and its evidence. Run `python -m pytest tests/test_graph_policy.py` with the compiler configured to exercise renamed imports, a changed viewer predicate, masked helpers, an explicit transaction and a write that escapes its handle.

The [fresh-builder experiment](../experiments/saas/independent-study.md) revealed a missing field default in that first policy snapshot. The compiler also follows a fallback when a logging helper's optional parameter is omitted. Only literal empty strings and null are supported. Nonempty strings and unknown expressions remain unreported. The [final snapshot](../experiments/saas/rebuild/snapshot.json) includes the default and its evidence line. The frozen submissions and measurements live beside the snapshots.
