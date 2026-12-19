# Plume documentation: architecture and rewrite plan

**Status:** initial implementation in this PR: product navigation and hubs, the Field notes walkthrough, and the Research landing page. The wider rewrite and reference audit below are follow-up work, not a release commitment.

## The story the docs should tell

Start with one checked page. Keep shared components in their own files as the project grows. Before staging a change, see which source owns it and which rendered routes it affects.

Plume is the best demonstration so far of what the stack can do together. It is not the foundation on which every project runs. Plume supplies page, route, ownership and review machinery. Kida renders layouts. Chirp hosts Python actions, services and access checks when an app needs them. Furatena publishes the searchable guide and portable Markdown. In **Pressroom**, Patitas also parses Markdown so an experimental checker can associate selected statements with app evidence. That experimental link is not the normal documentation build. Do not imply all projects share a single intermediate representation or require one another at runtime.

**Audience order:** a Python developer evaluating Plume; a developer or coding agent changing a Plume project; a team choosing a host or a deployment; then contributors and researchers. Lead with the first three. A maintainer looking for an internal design rationale should not have to read beginner copy, and a newcomer should not have to read a design RFC.

## Reader navigation: organize around Plume itself

A Plume page declares data, layout and behavior. Pages form a site by sharing layouts and components and getting URLs. Plume can show what an edit affects before it goes back into that site. The result runs as HTML in the browser or reaches a host, and then ships as build output.

| Product node | What readers expect to find together |
| --- | --- |
| **Pages** | Render and check your first file. Understand typed inputs and layouts. Look up the format, data sources, validation errors and render commands. |
| **Sites and routes** | Turn pages into a site with URLs and shared components. Understand route samples, nested layouts and shared data. Use the migration walkthrough, route reference and link journey checks here. |
| **Reviewing changes** | Replay the one-route vs. shared edit; assemble, review and stage a draft. Find the explanation of affected routes, approval and contract limits beside the walkthrough and CLI report reference. |
| **Running pages** | Choose between browser-only behavior and a hosted app. Under **In the browser**, find interactions, retained state and motion. Under **With a host**, find handlers, forms, Python loaders, islands that need a host, and live updates. Put runtime guarantees and integration reference alongside their examples. |
| **Publishing and delivery** | Build static output, trace stylesheet owners and compare builds. Put output rules, supported settings and measurement limits next to the publish recipe and delivery reports. |

Each topic hub starts with the product idea in plain language, then shows a working example and links to the relevant tasks and exact contracts. Tutorials, concepts, recipes and reference are editorial labels, not destinations in the primary navigation. The CLI index and format index can remain searchable shortcuts; place each flag, diagnostic or section next to its owning topic and link back to the one canonical explanation. A cross-cutting topic gets a clear home and links from its other entry points rather than duplicate prose. For example, link to route-local styles from Sites, but explain measurement and conservative asset ownership in Publishing.

**Getting started** is a shortcut into Pages and Reviewing changes, not a category the rest of the docs have to fit. **Research** stays a small secondary destination outside the product tree. Link to Pressroom from Reviewing changes as related evidence, not as an available workflow. A glossary or command index can be a utility link without turning the whole docs into a reference shelf.

Keep the project homepage, gallery and Motion Studio as working exhibits. Link examples to their product node and the guide back to the exact example and view. The first hero action should say **Replay two edits** and focus or scroll to the existing demo. **Offline workshop** is reserved for the CLI exercise.

### The architectural explanation to write

Use one small Field notes diagram with three layers and a legend for observations versus predictions:

1. **Read and render:** `.plume` files, typed data, shared layouts/components and concrete route inputs → parse/check → Kida render → HTML. Static output can run browser enhancements, but cannot process a server action.
2. **Review and stage:** trusted project snapshot → editable projection with source markers → validate edited projection and render before/after on known inputs → report owners and affected views → stage a separate candidate only with approved owners and views. Contract/declaration changes belong in source. Shared assets may conservatively mark all views. This is not a claim about every possible input, visual parity or browser behavior.
3. **Run and verify:** a Chirp host runs authorized handlers/loaders and owns persistence, sessions, access and live services. Use host and browser tests for actual behavior. Asset ownership reports and bounded link journeys answer narrower questions. Keep a dotted line to Pressroom: linking prose to app evidence is a separate prototype, not a step in normal review.

```mermaid
flowchart LR
    S["Page files, shared components, and known route inputs"] --> C["Plume parses and checks"]
    C --> K["Kida renders HTML"]
    K --> A["Static build"]
    K --> H["Chirp host when server behavior is needed"]
    S --> D["Assemble editable draft"]
    D --> R["Review compares rendered routes"]
    R --> O["Owners and affected views"]
    O --> W["Approved candidate in a new directory"]
    H -. "runtime observations" .-> P["Pressroom research prototype"]
    S -. "graph evidence" .-> P
    M["Markdown parsed by Patitas"] -. "selected claims" .-> P
```

Teach the three checks explicitly: **`plume check`** validates supported input/structure; **`plume review`** compares the known rendered cases; **browser or host tests** prove the named behavior under exercised conditions. Use a failing typed value, an unapproved shared edit, and an invalid form request as three different worked examples.

## Where the truth lives

| Surface | Owns | Does not own |
| --- | --- | --- |
| `site/content/docs/` | Canonical reader-facing explanation. Furatena generates HTML, search, catalog and portable Markdown from it. | Independent hand-maintained versions of generated output |
| `SPEC.md`, parser/model and behavioral tests | Format contract, implementation and compatibility evidence | Walkthroughs or future proposals masquerading as stable features |
| Installed CLI help + interface tests | Flags, exit codes and current structured output | The reason to choose a workflow |
| Examples and fixtures | Runnable behavior, sample inputs and expected output | Unsupported production promises |
| `README.md` and package metadata | One-sentence positioning, install, one checked snippet, links | A second comprehensive manual |
| `docs/` in the repo | Maintainer material, architectural decisions and historical design notes | A rival public guide. Today `site/build.py` also copies this tree to offline `guides/`; audit and deliberately preserve needed exports before narrowing that copy. |
| Research pages + checked-in artifacts | Method, inputs, checks, results, limits, reproduction status | Shipped feature instructions or an automated blog |
| Lawrence’s portfolio | First-person design decisions, stack synthesis and what changed his mind | A duplicate of Plume’s reference or experiment report |

The current spec mixes normative format material with old milestone plans, “DRAFT” sections and later shipped additions. Inventory each section against parser/CLI behavior. Preserve stable section anchors; move historical proposals to dated maintainer notes and link to the current contract. Treat discrepancies as labeled decisions to resolve, not reasons to quietly rewrite supported behavior. Align package description only in the front-door cleanup: “Typed single-file pages for Python, with reviews that show which files and rendered routes an edit changes.” Do not change supported versions, required CI checks, publisher pins or the runtime to make a docs change convenient.

Start with the existing Furatena mount and combined Pages build. Use one editorial route/ownership inventory to prevent drift between navigation, sitemap/search checks and migration review; derive configuration from it only if hand maintenance becomes demonstrably costly. The current sidebar assumes a flat catalog. Test hierarchical Furatena navigation on the pinned publisher before promising a folder/URL move. Begin by grouping pages in hubs while preserving slugs.

## Baseline URL and content migration

Preserve the following public paths and working anchors. These product nodes are navigation labels and content ownership, not a URL-breaking folder rename.

| Existing page under `/plume/` | Rewrite destination or decision |
| --- | --- |
| Root, `how.html`, `gallery.html`, `motion.html` | Keep working exhibits and hash links. Point the “how” overview to Sites and routes and Reviewing changes; keep the Gilded worked example. |
| `docs.html#start`, `fieldnotes.zip` | Keep offline workshop and ZIP. Share fixtures/assertions with the online guide, not copied instructions where avoidable. |
| `docs/`, `docs/get-started/` | Product map and shortcut into Pages; canonical first render from the installed wheel. |
| `docs/routes/`, `docs/review/` | Sites and routes, and Reviewing changes respectively. Within Sites and routes, add prototype migration as a distinct task; keep `map/split/fold` separate from `migrate`. |
| `docs/interactions/`, `docs/motion/` | Running pages → In the browser, including reduced motion and interruption checks. |
| `docs/hosting/`, `docs/live/` | Running pages → With a host. Separate the single-worker recipe from multi-worker SQLite replay; label desktop and host prerequisites. |
| `docs/preview/` | Split loader and islands instructions when justified. Retain this URL and its old section anchors as a routing page, including the motion anchor. |
| `docs/delivery/` | Publishing and delivery: static build, owner inference and measurement. Explain what is conditional, what stays shared and why built bytes are not network measurements. |
| `docs/format/`, `docs/cli/` | Keep searchable entry points. Put format reference under Pages and link each command group back to its product node. Keep behavior and diagnostics tied to the installed CLI. |
| `docs/research/`, `docs/pressroom/` | Secondary Research index; keep the Pressroom URL canonical. Link to shipped edit review and graph experiments separately. |
| `develop/`, `guides/*.md` | Preserve existing export/discovery links. List which old downloads get a compatibility pointer, remain bundled, or are safe to remove only after link review. |

Record before and after for each entry: URL, significant fragments, source file, content kind, status, replacement if any, Markdown URL, search visibility and example/verification owner. Snapshot the served build and its exported catalog first, including URLs linked from the README, gallery, PyPI and other stack projects. Pages is static; default to stable routes. If a move is unavoidable, test the exact old URL (including hash and Markdown clients where applicable), use a compatibility page where appropriate, and check that search indexes the canonical page rather than the compatibility page. Never rely on a server redirect that Pages cannot serve.

## Research and portfolio policy

Research earns a clearly labeled secondary destination, but not a peer of Pages and Sites in the main product tree or a publishing cadence. Give each study one canonical write-up with its question, sample/revision, method, what was checked, what was left unverified, and an artifact or an explicit reproducibility caveat. Label **Available now**, **Prototype** and **Proposed experiment** in plain words; not every study needs all three. Use Pressroom as the first entry:

- Available now: review named files and rendered routes for supported edits. Link to Field notes.
- Prototype: selected Markdown claims checked against graph/runtime evidence using hand-authored rules and probes. The three first rebuilds supported 32/34 checkable statements each; 29 other sentences remained open. Different phases of timing answer different questions. Do not present the docs-only gain as the full-pipeline gain.
- Proposed next study: choose probes from graph dependencies, compare against a complete fresh run, count missed stale claims and report setup effort and end-to-end time. Repeat on one project not built around the checker before generalizing.

For the portfolio, tell the decision story in first person: the prototype felt easy to see at once, the shared app felt hard to change safely, and the “right” screenshot turned out to be the wrong evidence. Link to Pressroom and the two-edit demo. Do not move the canonical experiment or syndicate the whole write-up. Project docs answer “Can I use or verify this?” The portfolio answers “How did I decide what to build and what evidence changed my mind?”

## Sequence of reviewable changes

1. **Inventory and protect the current routes.** Capture the deployed catalog, fixtures, significant anchors, report links, Markdown paths and current home/guide quirks. Add combined-build compatibility tests first. Agree on the product nodes and test where readers expect to find cross-cutting topics. No URL changes.
2. **Ship one vertical slice: Field notes.** Make the homepage’s first action the no-install demo. Create a path from Pages → first render → Reviewing changes → one-route edit → shared edit → blocked staging → approved staging. Put the explanation and flags beside the walkthrough where each question arises. Keep the install path distinct from the source checkout route. Update the README and mission to tell the same story briefly. Test the wheel and the exported site before expanding.
3. **Rewrite guides by runtime.** Complete static/local guides and migration/ownership first; then hosted forms, partial refresh, loaders, islands, desktop and live. Use existing samples before adding another. Every hosted guide says what the host owns and what its offline preview cannot prove.
4. **Put reference with its product topic; separate history.** Resolve format/spec drift; verify CLI and structured output against the supported wheel; move historical proposals without breaking external links. Sweep release labels, package description and the two home templates for mismatched promises.
5. **Finish navigation and launch.** Verify sidebar and mobile navigation, compare search/canonical Markdown inventories, and retain the exact verified Pages artifact. Publish only after the existing gates pass on the merge revision. After publishing, test the actual URLs; if compatibility breaks, revert the affected slice and republish a verified artifact.

The Research index can ship with the plan without waiting for the rest. Keep portfolio publication a separate decision. Do not merge the superseded positioning PR wholesale.

## Acceptance and ownership

- A new reader can replay the difference without installing anything, then explain why editing a masthead affects two routes. Ask a second reader where they would look for a forms handler, a route diff, a format rule and stylesheet delivery. Record their first click, then test whether the pages actually answer those questions. Use two uncoached readers and note the first wrong click or misleading sentence.
- The installed-wheel docs checks prove success, failure, source owner, affected routes and no write on refused approval. Extend [the existing guide tests](../tests/test_guide.py) instead of asserting on screenshots of command output.
- The combined gallery and guide pass [the existing browser paths](../site/check.py), [search/navigation/mobile checks](../site/check_guide.py), [the Pages verifier](../site/verify_pages.py) and preview audit. Add stable URL/anchor checks from the migration inventory; verify new pages in HTML, Markdown, catalog and search. Existing protected gates remain required.
- Every new example identifies its runtime (static, browser simulation, hosted or research), has a maintained fixture or a clear limitation, and names what a passing check actually proves.
- **Editorial owner:** approve the story, labels and old URL disposition. **Implementation reviewer:** confirm runtime/CLI and spec claims. **Publishing reviewer:** confirm the exact exported artifact, search and backward compatibility. These are review responsibilities, not new staffing requests.

**First decision:** approve the product mental model and the Field notes slice. The most valuable first implementation is one complete and testable reader journey, not new navigation pointing at old prose.
