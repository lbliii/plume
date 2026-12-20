# What does a page cost to deliver?

A stylesheet can account for a large part of a small page. Before you
split it, find out which pages link it and how many bytes a browser
actually requests. Those answers can differ, especially on a return visit.

Start with the two-page journal in a Plume checkout. The first report
opens offline. The second gives you a baseline for a later comparison.

```sh
plume analyze site/fieldnotes --html > delivery.html
plume analyze site/fieldnotes --json > before.json
plume analyze site/fieldnotes --route /field --why _components/elevation.plume
```

In `delivery.html`, select `/field`. Follow a link from the route to the
component that draws the chart. Expand a finding to see the position,
digest and reason behind it. In the CLI, `--why` accepts a project-relative
source path or a published URL.

These commands render enumerable routes without opening a browser,
importing application handlers or writing a build. `--route` focuses
the explanation. Totals and budgets still cover the whole build.

## Reading the numbers

* `build_bytes` counts every public file and rendered HTML body once. `html_bytes` counts just the HTML.
* `build_encoded` and `html_encoded` compress each text body with gzip level 6. Fonts retain their original WOFF2 bytes. `max_html_encoded` is the largest individual encoded HTML body. `style_encoded` counts declared stylesheets and extracted fonts and images once each.
* `duplicate_bytes` counts raw repetitions beyond the first occurrence. Never sum raw duplication to predict savings. Plume recompresses the rewritten files and counts generated resources and changed markup.
* The browser can skip files, cache them or make more requests. These estimates exclude response headers, real server compression, execution time and first paint.

## Put a limit on a build

Here and below, `app` is your local public document site. Capture
`plume analyze app --json > baseline.json` before the edit and run
`plume analyze app --compare baseline.json --budget budgets.toml --json`
afterward. These example limits come from the full Gilded fixture.
Pick limits that make sense for your pages.

```toml
[totals]
max_html_encoded = 8000

[candidate]
style_encoded = 180000
build_encoded = 640000
```

Look at `diagnostics` for the overage. Exceeding a limit sets `ok` to
false and returns status 1. A comparison subtracts the previous totals
from the current ones. Keep the schema, toolchain, profile and compression
environment the same.

The version 1 JSON includes the source digest, toolchain, route rows,
graph nodes and edges, decisions and totals. The candidate inventory lists
URLs, sizes, media types and SHA-256 digests. Treat reports as private
when paths or fingerprints disclose information about your application.

A source link means the route can reach a file. A conditional component
can appear even when this render hides it. A navigation link differs from
a direct resource request. A manifest can also publish a file that only
a script uses. Check consumers before removing any asset.

## Trying the optimization

```sh
plume build app dist-opt --optimize
plume serve app --optimize
```

Use a fresh output directory outside the source tree. Serve the result at the site root. For a programmatic Chirp host use `route_app("app", optimize=True)`. Plain builds and previews retain the original URLs. The editable projection and page grammar are unchanged.

Default asset sharing is limited to migrated document sites and repeated literal base64 WOFF2 URLs in top-level font-face source declarations within a declared public stylesheet. Plume uses tinycss2 to identify positions and checks literal spans and the WOFF2 envelope. It never decompresses or transcodes fonts. This is not a font validator. It preserves each weight, range and fallback. It replaces only eligible data URLs, writes the binary once by digest, hashes the updated CSS and links the document head to that CSS. The planner rejects a losing sheet and checks the resulting build total. Chirp sets immutable caching on generated files. Static hosts need their own headers.

Use this option only for public, trusted assets that can be served separately. Check that the host allows same-origin fonts, serves WOFF2 correctly and retains old asset generations while old HTML is cacheable. Confirm any external consumers of the original style URL, dynamically constructed paths, integrity requirements, offline packaging and content policy before rollout. The planner catches literal references and some policy markers. It cannot infer external contracts. Rebuild without the flag to roll back.

## Public delivery policy

Migrated apps with fixed, public routes can opt into more than font sharing. Configure the optional `delivery` object in `.plume-site.json`. Only use these settings when the host can publish the generated resources to everyone, including direct links. The document policy is incompatible with live subscriptions, post handlers and parameterized routes.

```json
{
  "delivery": {
    "reviewed_svg": [],
    "public_search": true,
    "owners": {
      "reader.css": ["_components/views_guides.plume"],
      "reader.js": ["_components/views_guides.plume"]
    },
    "prefetch": ["/docs/quickstart", "/product/publishing"]
  }
}
```

All keys are optional. Use [component ownership inference](ownership.md) to propose the owners map from existing assets. Run `plume analyze app` to preview the policy. Build and serve with `--optimize` to apply it. The unoptimized site keeps every source module in its original order.

* **Artwork.** Approve exact SHA-256 digests of reviewed public illustrations in `reviewed_svg`. The analyzer shows the decoded digests. Review the original files before enabling separate URLs. A second check accepts a limited drawing vocabulary, local fragment references and no executable markup. Two identical embedded SVGs in a stylesheet can share a hashed image. Unapproved or unsupported art stays inline. Chirp sends a restrictive content policy for generated SVGs. Configure the static host to serve them with `image/svg+xml`, `X-Content-Type-Options: nosniff` and `Content-Security-Policy: default-src 'none'; sandbox`. Keep the original host's image policy in mind.
* **Shared search.** Set `public_search` only for a globally public, identical Gilded-style index across every route. It must be one literal `<template id="search-index">` containing XML-compatible spans with data-slug, data-group, data-label and data-detail attributes and optional text. The planner rejects inconsistent or unsupported rows. A hashed deferred script creates the spans with DOM text APIs before the existing deferred scripts consume them. The consumer still ranks results locally. If a host render changes the template, that render keeps its own index inline. Include this script in any offline package and allow same-origin scripts. Missing or blocked scripts can prevent search on a cold visit. Sites with audience-specific results, non-JS consumers or unreviewed runtime bindings must retain inline search.
* **Route splitting and omission.** Name already separate stylesheets and deferred scripts in `files` and `styles` or `scripts` as usual. Declare their exclusive component owners. Plume follows the layout, page and nested component references, including conditional calls. A route includes the module if it reaches any owner. Unreachable owners allow the optimizer to omit their declared assets, never the editable definitions. Unknown owner files fail. Other literal references keep a module shared. Keep cross-cutting behavior, implicit dependencies, cascade-sensitive rules and public entry points outside this contract. Automatic assignment begins at the declared file boundary. Plume does not guess arbitrary selectors or JavaScript side effects.
* **Navigation hints.** List only public, side-effect-free, local paths that may be fetched speculatively. A sustained pointer hover or focus for 180 ms can insert one prefetch hint per document. It skips slow or data-saving connections when those signals exist, hidden pages, downloads, different origins, query strings and fragments. The browser decides whether to honor a hint. Prefetch spends extra bytes and is an explicit latency tradeoff.

The optimizer checks combined encoded cost, including the longer HTML references. A policy with prefetch but no shared stylesheet or index may add bytes even when other optimizations are absent. Inspect the report and apply a budget.

## Browser measurements

Desktop runs also [check wide layouts](browser.md#check-a-homepage-on-wide-screens)
on each selected route in both builds. The check runs once per build after the
last timing sample. A layout failure returns a nonzero status and includes the
build, route and width in the report alongside the timings. Mobile runs keep
the phone viewport.

From a checkout, install the browser extra and Chromium. The examples
use a Gilded route. Substitute an existing path when testing your own
site. Sampling runs the site's scripts, so use a trusted project.

```sh
python -m pip install '.[browser]'
python -m playwright install chromium
plume analyze app --browser --route /docs/installation --samples 3
plume analyze app --browser --samples 3 --html > desktop.html
plume analyze app --browser --mobile --samples 3 --html > mobile.html
```

Plain analysis remains browser-free. The opt-in sampler serves the two rendered snapshots on temporary loopback ports. It allows local GET requests, blocks service workers and WebSockets, and stops if a page reports script or request errors. These checks are not a security sandbox. Each sample uses a new Chromium context, reduced motion, no browser cache and gzip level 6 for text. Desktop is 1440 × 960. The phone viewport is 390 × 844 and does not emulate phone hardware or radio latency.

The report records sample values and medians with alternating build order. Use 1–9 repetitions. `--route` narrows browser sampling while build totals remain global. Encoded body bytes come from navigation and resource timing entries. The request count is the number of these entries. The load event, first contentful paint, latest observed largest contentful paint and sum of layout shifts stop after font readiness, two animation frames and a short 150 ms interval. This is a bounded local comparison. It does not establish field performance, final Web Vitals or interaction latency.

## Reproduce Gilded

Set `GILDED` to the [original artwork and prototype folder](migration.md#reproduce-gilded). Use fresh output names.

```sh
python tests/fixtures/gilded/convert.py "$GILDED" app --delivery
plume analyze app --json > analysis.json
plume build app baseline
plume build app optimized --optimize
plume serve app --optimize
```

The optional Gilded adapter pins the reviewed navigation and CSS revisions before separating reader-only sections. New source revisions require renewed boundary review. The [fixture policy](../tests/fixtures/gilded/delivery.json) identifies the four reviewed artworks and three guide routes share the same component. Use the original trusted artwork directory for this benchmark. The repository also includes tests with synthetic assets and an unreachable component.

For the modular Gilded input, the encoded output measured 728,677 bytes before optimization and 523,882 after. Styles plus extracted assets fell from 271,205 to 107,953 bytes. HTML across the 15 pages went from 99,964 to 54,175 bytes. The complete total counts the separate search script, intent hint and all published files once. Unrelated public files such as the brand kit remain available.

Local cold-load Chromium results showed fewer bytes and additional requests. On the phone viewport, median first contentful paint across route medians moved from 40 to 36 ms while the sampled largest paint moved from 48 to 52 ms. Small differences need repeat measurements on representative devices and network conditions. The [design proposal](design/delivery-optimization.md) describes the remaining delivery work.
