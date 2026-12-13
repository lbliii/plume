# Plume 0.2 proposal · Explain and reduce delivery cost

Design for review · 13 December 2026 · CLI, compiler and report formats proposed

**Start with an analyzer and a reversible build option for repeated public assets.** Keep the editor's one-file view and the project's modular sources intact. Every build decision must have an owner, a reason and a way to reproduce it. Gilded is the first benchmark.

## What the reader and author get

A guide can share typography, navigation and search with the homepage without carrying every illustration in the initial stylesheet. Switching to Engraved still works. An author can ask why a file ships, see the full path from URL to declaration, and compare output before accepting a compiler change.

The first release answers three questions.

1. What does this page require, what can the browser load later, and what does the build merely publish?
2. What is repeated, how much does it cost after compression, and what does a proposed change add?
3. Which routes, states and host behaviors have evidence for the change? Which remain unverified?

## Evidence from Gilded

All 15 native documents reference the same theme stylesheet. The three Inter weight declarations use identical WOFF2 bytes. Each of the day and night gold and interval SVGs occurs twice. The prototype adapter in `tests/fixtures/gilded/convert.py` currently embeds these resources as data URLs. The browser needs the declarations and distinct variants. It can reuse a single copy of each payload.

| In-memory experiment | CSS bytes | CSS gzip | Separate bodies | CSS plus all extracted bodies, encoded |
| --- | ---: | ---: | ---: | ---: |
| Current output | 734,762 | 270,849 | 0 | 270,849 |
| Share the Inter font | 541,871 | 124,752 | 1 | 173,008 |
| Share Inter and four SVGs | 62,655 | 26,371 | 5 | 107,545 |

These are exact fixture sizes under a fixed model. Text and SVG use gzip level 6 per file, WOFF2 uses its original bytes. The final column counts every new body once, including assets a particular route may never request. The difference of 163,304 bytes (60.3%) is a bundle comparison. Browser requests, cache policies, latency, CPU and actual server encoding determine real page performance. Never multiply this reduction by the number of routes. The baseline stylesheet can be cached too.

The original CSS contains 368,614 bytes of repeated encoded payload beyond the first copy of each asset. That figure describes raw duplication. The final raw size also changes when base64 becomes binary or SVG text and when URLs are added. Keep these quantities separate in the report.

A second finding is a byte-identical 10,224-byte search template in every document. Removing it in isolation brings the sum of individually gzipped HTML bodies from 99,801 to 51,433 bytes. Any replacement has its own payload and first-search cost. Keep the current behavior until keyboard search, offline delivery, freshness and access boundaries have an explicit replacement.

### Browser experiment and open risk

A local Chromium run intercepted requests in memory, served the original decoded bytes and disabled caching. The font candidate replaced only the repeated Inter data URLs. The second candidate also replaced the four repeated SVG resources. Each decoded file kept its original bytes. The model charges every observed request for its encoded body. It measures neither wire timing nor first paint.

| Desktop, dark Gilded | Current page | Share font | Share font and artwork |
| --- | ---: | ---: | ---: |
| Home | 337,006 B · 8 requests | 239,165 B · 9 requests | 168,397 B · 12 requests |
| Installation | 282,237 B · 5 requests | 184,396 B · 6 requests | 91,316 B · 7 requests |

Artwork has a different request cost on each route. Model cold and repeat journeys separately. The font candidate has the smallest incremental request cost.

**Visual review remains open.** The study covered every Gilded route at 1440 × 960 and 390 × 844 in both themes, plus Home, Publishing and Installation in Valley and Engraved. It compared settled viewport screenshots with reduced motion. In each differing capture, exactly two desktop guide pixels on row 128 changed by at most one level per 8-bit channel. Repeated unchanged Gilded controls were stable. The affected captures varied between runs, so the cause is unresolved. Record this explicitly, inspect paint and font readiness, and agree on any tolerance before release. Avoid silently suppressing the differences. Real transfer tests, accessibility, interactions and other engines are still pending.

The accompanying local study includes a reproducible measurement script, evidence JSON, control traces and a proposed HTML report. Its fixture-specific substitutions exercise the idea without shipping compiler changes.

### What already exists

* Plume already resolves component references in `page.analyze` and `ComponentCatalog`. Route rendering emits selected markup. An unused definition can cost analysis or compilation time without contributing a single byte of client JavaScript.
* `RouteTree.urls`, the route chain, `describe` and `journeys` provide structural and rendered evidence. A route with no inbound link can still be a legitimate deep link.
* `Site.load`, `Site.build` and `PlumeRoutes.register` use the public file manifest. Today the loader expects UTF-8. Serving generated binary fonts needs a distinct byte-safe path.
* `assemble`, `fold` and `review` own editable inputs. A generated hash, cache entry or optimized file must never become an editable source owner.

## Proposed experience

```sh
plume analyze app --html > analysis.html
plume analyze app --json > analysis.json
plume analyze app --route /docs/installation --why /_site/theme.css
plume build app dist-opt --optimize
plume analyze app --compare analysis.json --budget budgets.toml --json
```

These are proposed interfaces. Existing builds keep their output and behavior. Analysis reads trusted local sources, renders enumerable fixtures using the normal sandbox and imports no host handlers. Normal analysis makes no network calls, launches no browser and writes only to stdout. Browser traces are a separate, explicit test input with source and toolchain fingerprints. No trace means “unmeasured.”

Start the report on an expensive route. Show current and candidate bytes, the request delta, then the owner chain and the decision. Allow filtering by route, finish, theme and viewport when traces exist. Show a collected scenario only if its fingerprint matches. Keep every disabled or unavailable control explained. Never show a green release decision on a size estimate alone.

Example explanation for a guide

```text
/docs/installation
  _layout.plume + docs/installation/page.plume
  .plume-site.json → styles[0] → /_site/theme.css
    @font-face Inter → 400, 600, 700
    identical decoded bytes across three declarations
    candidate → one generated WOFF2 URL, three declarations preserved
    proof needed → font loading, fallback and text layout in both hosts
```

## Compiler design

```text
Unmodified source snapshot
  → validate and enumerate → route, component and asset graph
  → classify evidence      → explainable build plan
  → emit in staging        → immutable output manifest
                              ↙                     ↘
                    RouteTree.build              Chirp snapshot
                              ↘                     ↙
                         parity and budget checks
```

**One build plan for both hosts.** A pure planner takes a checked source snapshot, target profile and policy. It returns input hashes, generated bodies and ordered references. The static writer and the Chirp asset registry consume the same plan. Preserve the current plain path when optimization is absent. The first opt-in build targets public root-mounted document apps. Preserve the portable export and ordinary interactive apps unchanged.

**Graph.** Nodes identify routes, layout slots, definitions, declarations, public files, CSS rules and decoded resources. Edges record typed relationships, owner-relative source spans and evidence. Preserve individual occurrences even when several edges share a content digest. Seed all declared URLs, explicit public entry points, route families, host hooks, form targets, live regions and kept elements. Follow nested component calls, data bindings and resource references to a fixed point. Handle cycles deterministically. Never infer that two equal-looking components share a semantic identity.

| Evidence | Meaning | Allowed action |
| --- | --- | --- |
| Declared | Parser, manifest or host contract requires the node | Preserve it and follow dependencies |
| Observed | A state rendered it or requested it | Preserve it and name the scenario |
| Conditional | Other inputs, themes or interactions can require it | Keep the complete reachable set |
| Opaque | An unknown selector, dynamic expression or host can address it | Keep the owner and explain the barrier |
| Proven unreachable | Closed dependency set has no path from any root | Report initially. Later omit only eligible generated output |

“Unobserved” is never sufficient evidence for deletion. Identical bytes permit sharing if the resource contracts also agree. These are different decisions from dead-code removal and lazy loading.

**Versioned report.** Use a stable JSON envelope with `version`, `ok`, `source_digest`, `toolchain`, `profile`, `routes`, `nodes`, `edges`, `decisions`, `totals`, `coverage` and `diagnostics`. Each decision has a stable reason code, owner, evidence paths, baseline and candidate resource IDs, action, byte delta and missing proofs. Use relative paths, stable ordering and deterministic compression settings. Reports omit bound data values, rendered HTML, secrets, absolute source paths and inline payloads. Escape all report labels. Keep the full graph local by default.

**Accounting.** Distinguish emitted bytes, encoded body bytes, unique resource bytes in a named journey, and observed browser transfer. Charge shared files once per unique URL and representation within a modeled cache lifetime. Preserve repeated actual requests in a cold trace. A CSS reference indicates a possible dependency. Count requests only when observed. Present headers, compression, cache and service worker assumptions next to totals. Avoid invented per-rule compression savings. Recompress the complete candidate.

## First transformation

1. Resolve only manifest-approved public stylesheets. Parse CSS with a standards-aware tokenizer that preserves source ranges, quotation, order, cascade, URLs and descriptors. Audit parser compatibility with Python 3.14 free-threaded builds before adding a dependency. The benchmark's narrow byte matcher is fixture tooling only.
2. Begin with repeated, valid WOFF2 payloads. Group by decoded digest, validated media type and delivery policy. Preserve every `@font-face`, weight, style, range, order and fallback. Matching bytes never imply interchangeable CSS rules. Keep tiny icons inline.
3. Emit one immutable content-addressed asset per group. Replace only its URL tokens. Include each generated URL, MIME type, size and digest in the output manifest. Validate binary signatures and bounds. Preserve original source URLs for the unoptimized build. Check that all resource paths stay within the intended public output.
4. Add SVGs only after reviewing the delivery context. An image embedded in CSS can acquire a directly navigable URL. Require reviewed, self-contained artwork, local fragment references only, safe response headers and a compatible host policy. Keep opaque SVGs inline. An explicit approved asset source is preferable to guessing safety from a substring scan.
5. If a content policy, integrity declaration, base URL, deployment prefix, offline target or parser ambiguity prevents a safe rewrite, retain the original owner with a reason. Never silently weaken host policy. Reject malformed or stale plans before publishing anything.
6. Hash the rewritten stylesheet too. Publish content first, then the new manifest and documents. Keep the prior asset generation while old HTML is cacheable. An optimized build must use a fresh staging root. On failure retain the previous output and report the failed check.

## Delivery sequence

| Slice | Deliverable | Exit condition |
| --- | --- | --- |
| A · Inventory | `plume analyze`, provenance graph, JSON contract, HTML report, Gilded benchmark | Every published resource is accounted for, totals reconcile, unknowns are visible, repeat runs are deterministic |
| B · Exact sharing | Binary-safe output manifest, WOFF2 extraction and static plus Chirp parity | Same font metrics and appearances, no broken URLs, smaller combined bodies, no unacceptable cold-load regression |
| C · Artwork | Reviewed SVG delivery, offline fallback, cache invalidation and rollback | All three finishes, motion, theme switches, slow paths and direct navigation verified |
| D · Scoped delivery | Explicit component-owned CSS and behavior modules, shared search strategy | Cascade order, script initialization, search availability and interaction latency verified across supported flows |
| E · Further optimization | Compile-time pruning, opt-in public data projections, optional navigation hints | A closed-world proof for each omission, authorization parity and evidence of real user benefit |

**Default cut for 0.2** is A and B behind opt-in flags. C is a separate release decision. Do not introduce a new page grammar for the first cut. Keep arbitrary CSS purging, script rewriting, data projection and prefetch out of the initial compiler.

### Later design constraints

* **CSS** requires preserved source order, inheritance, custom properties, keyframes, fonts, media and container queries, focus, hover and script-created states. Start with explicit ownership. Keep a shared fallback for unscoped styles.
* **Behavior** requires declared module boundaries, initialization order and side-effect contracts. Global menu, keyboard, copy, form and live handlers stay wired. Loading on demand must handle the first interaction, slow networks and retries.
* **Data** needs declared public projections, audience and version partitioning, and byte-for-byte output checks. Never pool tenant, protected, personalized or preview data into a shared cache. A build optimizer cannot authorize disclosure.
* **Search** merits its own experiment comparing inline, fetched once and hybrid delivery. Measure first result, empty states, ranking and offline behavior. Avoid moving cost from page load to the first keystroke without measuring both.
* **Navigation hints** are a separate performance feature. Require explicit, public, safe read destinations and a byte budget. Never prefetch actions or sensitive routes.

## Acceptance and rollout

1. Add small synthetic fixtures for identical bytes with different font descriptors, duplicate and unique SVGs, Unicode escapes, comments, query strings, invalid payloads, relative URLs and opaque resources. Cover symlink and traversal rejection. Check deterministic naming and one-byte invalidation.
2. Compare the generated route, asset and fragment sets. Preserve page titles, accessible names, focus order, tab state, keyboard navigation, deep links, history, copy actions, search and appearance controls. Verify that unoptimized output, source snapshots and no-op round trips remain unchanged.
3. Run Gilded on static and Chirp hosts. Cover every URL at desktop and mobile widths in light and dark. Exercise Valley, Gilded and Engraved, extra-wide screens, reduced motion, scripted and unscripted loads, plus other supported browser engines. Capture settled geometry and screenshots and test intermediate motion separately.
4. Collect repeated, paired cold and warm measurements on slow and fast profiles. Track bytes, requests, font readiness, first useful render, layout shift, first search and theme-switch cost. Set route and journey budgets from measured variance before enabling CI failures. Fail any correctness regression regardless of size.
5. Ship analysis first. Compare opt-in builds in CI against a pinned toolchain and corpus. Require matching fingerprints, explicit approval for budget changes, and a reason for every retained unknown. Roll back by selecting the previous build manifest and keeping its referenced assets available.

**First engineering ticket** — create the read-only graph and deterministic resource ledger. Use the Gilded fixture to check the exact font and illustration groups above, plus the shared search template. Include a deliberately unreachable component with zero delivered bytes and a dark-only class that must survive. No optimized writer until these distinctions are testable.
