# Whole-app snapshot

The [frozen export](snapshot.json) is the only application artifact given to the independent builders. It covers the pinned [Next.js SaaS starter](https://github.com/nextjs/saas-starter/tree/6e33e58b1e553a41fe22e6b941a7229a002de361). See [the upstream license](UPSTREAM-LICENSE).

Run these commands in a Plume checkout with the trust configuration described in [the earlier study](../saas/README.md). Point SOURCE at a clean checkout of that revision and set PLUME_TYPESCRIPT to the absolute path of TypeScript 5.9.3's lib/typescript.js outside that checkout.

```sh
python -m plume snapshot --portable "$SOURCE" > /tmp/starter.json
cmp /tmp/starter.json docs/experiments/starter/snapshot.json
```

This opt-in export adds structural model hints, behavior flow hints and presentation hints to the ordinary static snapshot. They come from a single compiler pass over source, without running application modules. An entry point and its statically resolved imports supply the file scope. Flow records include source locations, partial branch predicates, calls, filters, redirect paths, event names and selected database writes. Public labels, links and pricing fallbacks help reconstruct screens.

Review the export before sharing it. Short headings, field names, model names, paths, enum members and other identifiers can disclose private information. Omitted expressions and dynamic values are unknown. A source-order list does not establish runtime order, reachability, authorization, rollback or completeness. There is no JavaScript, SQL text, styling, migration script, live provider, populated database or original application implementation in the snapshot.
