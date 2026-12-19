# Agent-selected views from existing contracts

**Status:** Design note. No new API or runtime behavior is proposed for shipping yet.

## The idea

Let an agent choose an existing view and supply its declared inputs. Let the app load and authorize the data, and let the existing template render it. The useful GraphQL idea is a discoverable, typed contract: the caller asks for what it needs and the host resolves it. We don't need GraphQL syntax, a separate recipe format, or a second renderer to try that.

The vertical stack matters because we already know more than the viewport: Plume knows the declared inputs and data shape, the host knows which reads are registered, and Kida knows how the result is presented. An agent shouldn't have to reconstruct that contract from screenshots or invent a layout from scratch.

## What already exists, and what's missing

| Layer | Reuse | Do not assume |
| --- | --- | --- |
| Plume | A [named loader](python-data-loaders.md) takes typed route or query inputs and returns a declared shape. Bad typed query values fail before the loader runs; returned data is checked at render. | Every loader is automatically discoverable or suitable for agents. |
| Chirp / host app | An ordinary read request runs in the user's context. The app owns authorization, storage, and the query itself. | A valid shape or registered name is permission to read. |
| Kida | The existing template can render a full page or a named results block. [Chirp's search example](https://github.com/lbliii/chirp/blob/d5c91f69c739cd8d0897b4f17f72d1fb6857c503/examples/standalone/query_search/app.py#L277-L309) illustrates reuse of one results view; its experimental HTTP method isn't needed here. | The agent needs to emit HTML, or a different viewport needs a different query. |

The smallest new piece is a selection step: map a user intent to one explicitly exposed view and validate its arguments. Start with one entry wired by the host. If discovery becomes useful, derive names, inputs, and output types from existing declarations and add a plain-language description. Don't maintain a parallel catalog of fields or expose every route or loader by default.

## First proof: Pressroom's pending print queue

> Show me the pending print queue, in title order.

The agent selects the queue view. The host reuses the overview's read logic: pending jobs only, ordered by title. Kida renders the existing queue markup, factored into a named block if needed. Use normal GET and the same data at phone and desktop widths. The agent never gets a database handle, guesses at a join, or calls the action that marks a job printed.

The [Pressroom write-up](../../site/content/docs/pressroom.md) gives us a test that can actually fail. Seed **Woven Light** before **Sunday Market flyers**, plus a printed job. At 390 px and desktop width, expect Sunday Market first, Woven Light second, and the printed row absent. Compare the rows to the normal overview, test the empty state, and verify resizing doesn't call the model again. If the experiment exposes an argument, also prove that a malformed value doesn't invoke the loader. If the host is serving scoped data, verify that a viewer can't get rows outside their permissions. This is a proposed test, not a result.

## Where it might go next

- **Same read, different presentation.** A narrow view can stack the same rows. Only add a presentation choice if the user is asking for something meaningfully different, such as a compact queue beside another panel. Viewport is a rendering constraint, not a permission or a data contract.
- **Second intent, separate read.** “Show me available paper” could select the existing stock view. “Which jobs are blocked by low stock?” is different: Pressroom's public evidence doesn't establish a job-to-paper shortage relationship. Add and test that read model before exposing it; don't let the agent infer the join.
- **Freshness without another agent turn.** If a later use case needs updates while open, look at [partial refreshes](partial-refresh-regions.md) and [live regions](live-data-subscriptions.md). A live update can refresh approved data in the same view without reinterpreting the original intent.
- **Changes stay explicit.** Reading a view does not authorize a write. Any later action should use the app's existing action contract and authorization. Turning a generated arrangement into maintainable source is a separate review workflow; never capture private live rows in the source or a static export.

Stop after the queue proof if the existing pieces do the job. Revisit field selection when two real consumers need different subsets of the same data. Revisit GraphQL or an A2UI adapter only when a real external client needs a separate data or rendering contract.
