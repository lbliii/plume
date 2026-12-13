# Delivery analysis in Plume 0.2

Run the analyzer on a trusted local route folder. It prints a report to stdout. It renders enumerable routes without starting a browser, importing application handlers or writing a build.

```sh
plume analyze app
plume analyze app --html > delivery.html
plume analyze app --json > before.json
plume analyze app --route /docs/installation --why _components/shell_links.plume
plume analyze app --compare before.json --budget budgets.toml --json
```

The standalone HTML report opens offline. Select a route to see its sources and direct resource references. Expand a finding for its digest, positions and reason. In the CLI, use a concrete URL with `--route` and a project-relative source path or published URL with `--why`. These focus the explanation. Budgets and totals always cover the complete build.

## Reading the numbers

* `build_bytes` counts every public file and rendered HTML body once. `html_bytes` counts just the HTML.
* `build_encoded` and `html_encoded` compress each text body with gzip level 6. Fonts retain their original WOFF2 bytes. `max_html_encoded` is the largest individual encoded HTML body. `style_encoded` counts declared stylesheets and generated fonts once each.
* `duplicate_bytes` counts raw repetitions beyond the first occurrence. Never sum raw duplication to predict savings. Plume recompresses the rewritten files and counts generated resources and changed markup.
* The browser can skip files, cache them or make more requests. These estimates exclude response headers, real server compression, execution time and first paint.

An example `budgets.toml` for the full Gilded fixture follows. Choose limits for your own site.

```toml
[totals]
max_html_encoded = 8000

[candidate]
style_encoded = 180000
build_encoded = 640000
```

Exceeding a limit sets `ok` to false and exits with status 1. The report includes the overage in `diagnostics`. Invalid arguments or inputs also fail. A comparison calculates current minus previous baseline totals and requires the same schema, toolchain and profile. Use the same compression environment for reproducibility.

The version 1 JSON includes a source digest, toolchain, route rows, nodes, typed edges, decisions, current totals and a candidate resource inventory with URLs, sizes, media types and SHA-256 digests. Coverage distinguishes static analysis from browser evidence. The graph tracks source owners conservatively at file granularity. A conditional component can appear even when a particular input hides it. Scripts are opaque. A navigation link is separate from a direct resource reference. The manifest can publish files that have no observed static reference. None of these cases authorize deletion. Keep reports local since route names, file paths and content fingerprints can be sensitive.

## Trying the optimization

```sh
plume build app dist-opt --optimize
plume serve app --optimize
```

Use a fresh output directory outside the source tree. Serve the result at the site root. For a programmatic Chirp host use `route_app("app", optimize=True)`. Plain builds and previews retain the original URLs. The editable projection and page grammar are unchanged.

The first optimization is limited to migrated document sites and repeated literal base64 WOFF2 URLs in top-level font-face source declarations within a declared public stylesheet. Plume uses tinycss2 to identify positions and checks literal spans and the WOFF2 envelope. It never decompresses or transcodes fonts. This is not a font validator. It preserves each weight, range and fallback. It replaces only eligible data URLs, writes the binary once by digest, hashes the updated CSS and links the document head to that CSS. The planner rejects a losing sheet and checks the resulting build total. Chirp sets immutable caching on generated files. Static hosts need their own headers.

Use this option only for public, trusted assets that can be served separately. Check that the host allows same-origin fonts, serves WOFF2 correctly and retains old asset generations while old HTML is cacheable. Confirm any external consumers of the original style URL, dynamically constructed paths, integrity requirements, offline packaging and content policy before rollout. The planner catches literal references and some policy markers. It cannot infer external contracts. Rebuild without the flag to roll back. No SVG is newly exposed, script rewritten, search index extracted or selector removed.

## Gilded benchmark

The real converted app has 15 pages. With the original theme and artwork, the static build went from 2,146,797 to 2,003,047 raw bytes. With the accounting above, styles including the font went from 270,849 to 173,008 bytes. Across the output, the change was 727,929 to 630,865 encoded bytes. The difference includes 777 extra encoded bytes of HTML for the longer URLs. Three Inter declarations still exist and share one 48,256-byte file.

In local Chromium with cache disabled, the optimized version requested one extra font on each sampled route. A settled viewport comparison covered both themes on desktop and mobile, plus selected Valley and Engraved views. Two pixels in the light desktop Check guide differed by one color level. Visual equivalence, cold-load timing and other browser engines remain open release checks.

The repository test converts the actual Gilded markup with synthetic public assets and a synthetic WOFF2 envelope. The real font and artwork are local benchmark inputs. The [design proposal](design/delivery-optimization.md) includes later work on reviewed artwork and shared search.
