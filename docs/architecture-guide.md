# How Plume works

The [Field notes example](first-edits.md) has two URLs, one masthead and
one elevation chart. A change to the masthead appears on both pages.
A change to the chart appears on one. Plume can explain that difference
from the source and check it by rendering the pages.

```text
page + layout + components + data
              │
       parse and validate
              │
      resolve route inputs
              │
         render in Kida
          ┌───┴──────────────┐
     compare outputs    deliver a page
     before and after    ├─ static files
                         └─ Chirp response
```

## Follow a change

1. **Read the file.** The [parser](../src/plume/parser.py) splits
   [field/page.plume](../site/fieldnotes/field/page.plume) into sections.
   It can reject a second `@data` before it knows anything about altitude.
   The [validator](../src/plume/validate.py) checks that `3240` fits the
   declared integer type. Kida compiles the markup. Plume maps diagnostics
   back to the page so the author can find the original line.
2. **Resolve the route.** The [route tree](../src/plume/routes.py)
   finds the page for `/field`, the layout above it and the shared
   component catalog. Each file declares the data it needs. The layout
   calls the masthead and places the entry in its content slot.
3. **Compare the two versions.** [Review](../src/plume/edit.py) checks
   that the draft still belongs to this source snapshot. It compares
   rendered output for enumerable URLs, including blocks a host can
   request on their own. Only the source of the masthead changes,
   even though two documents render differently.
4. **Deliver the result.** A static build writes both directory indexes.
   [Chirp](../src/plume/chirp_plugin.py) can also keep a shared layout
   on screen across navigation. A reader who already has a page open
   may see a different sequence of updates than a fresh visitor.

## What evidence do you need?

| Question | Evidence |
|---|---|
| Where is `altitude` read? | The [application graph](design/application-graph.md) traces declared dependencies, including code that a sample input may never reach. |
| Did this edit change the home page? | [Review](roundtrip.md) compares the rendered output for the inputs it could enumerate. |
| Can the home page skip the chart stylesheet? | [Ownership](ownership.md) looks for other consumers. [Delivery analysis](analysis.md) prices the proposed build. |
| Does the profile button hide the chart? | Click it in a browser. Check the chart and the button's accessible state. |
| Does a private update reach only the right person? | Exercise the host with different viewers, including a reconnect. A rendered page alone can't answer this. |

[The journal test](../tests/test_fieldnotes.py) follows both edits through
the optimized build. For a parser or diagnostic change, start with
[the format rules](../SPEC.md) and [CLI tests](../tests/test_check_cli.py).

## Publish the guide

Edit [the public Markdown](../site/content) and follow the
[website instructions](../site/README.md#furatena-documentation).
The website combines the Plume gallery with a Furatena guide. Check a
deep link from an earlier release, its downloadable Markdown and the
matching search result. The [verification workflow](../.github/workflows/verify.yml)
builds the artifact that Pages publishes.
