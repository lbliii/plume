# Why Plume exists

Make a mature application as easy to change as its first sketch. Keep every edit reviewable.

A developer or coding agent can see a complete interface in one prototype. Months later the same text can come from a JSON collection, the same button can appear on fifteen routes, and a stylesheet can reach pages that never use it. Editing the right source requires knowing where a change will land.

Plume starts with one checked file per page. As the site grows, the ability to see which source files and rendered routes an edit changes is the reason to keep using it. Plume gives Python teams two ways to work on one application. Keep typed data, reusable components and routes as the maintained project. Assemble a single document when the task spans that structure. Then ask what changed before staging the result.

## Product commitments

- **Show the evidence.** Name the source files and rendered routes affected by each edit. Keep browser behavior separate from markup comparisons.
- **Keep a way back.** Preserve source boundaries. Refuse ambiguous or stale edits. Stage into a fresh directory and let the team inspect its diff.
- **Explain delivery.** Trace an asset to its consumers. Keep ambiguous usage shared. Measure a build before making performance claims.
- **Work with the host.** Use Kida for templates and Chirp for server behavior. Keep permissions, private state and business logic in the application.

## What counts as progress

For each representative application, measure unchanged round trips, the correctness of affected route lists, blocked ambiguous edits, bytes shipped and interaction regressions. Use browser checks across screen sizes. Run future ownership evaluations on independent applications as well as Gilded, which informed the design.

The 0.2 preview targets Plume sources and finite route sets. Arbitrary framework conversion, production readiness from screenshots and automatic removal of arbitrary JavaScript are outside that promise.
