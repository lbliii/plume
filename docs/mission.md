# Why Plume exists

One checked file for each page. One edit, and every affected page, before anything is written back. Keep every edit reviewable.

A developer or coding agent can see a complete interface in one prototype. Months later the same text can come from a JSON collection, the same button can appear on fifteen routes, and a stylesheet can reach pages that never use it. Editing the right source requires knowing where a change will land.

Plume starts each page as one `.plume` file that declares its typed data, its Kida layout and its interactions. `plume check` reads that file and tells you exactly what is wrong, with a line number, before anything renders. As the app grows into shared components and routes, Plume gives Python teams two ways to work on it: keep typed data, reusable components and routes as the maintained project, or assemble a single document when the task spans that structure. After an edit to the page text, `plume review` names the file that owns it and the routes whose rendered pages change, then writes a separate candidate for you to compare with the original. Because each page declares what it reads and shows, those answers come from the app's own sources rather than from guessing. Forms, live updates, loaders, islands and Motion are declared in the same files and checked with them. Review covers edits to page text and markup; a change to a declaration is refused in review and made in the source file instead.

## Pillars

- **One declared, checked file for each page.** Data, layout and interactions live together, and the checker points at the line that is wrong.
- **Show the evidence.** Name the source files and rendered routes affected by each edit. Keep browser behavior separate from markup comparisons.
- **Keep a way back.** Preserve source boundaries. Refuse ambiguous or stale edits. Stage into a fresh directory and let the team inspect its diff.
- **Work with the host.** Forms, live updates, loaders, islands and Motion are declared in the page files. Kida renders the layouts, and Chirp runs handlers, stores data and checks authorization.

## Who it is for

Python developers and coding agents changing a Plume site or app that has grown past one page, especially when shared components make it hard to know where a change will land.

## What it deliberately is not

- A converter for arbitrary frameworks. The review workflow targets Plume sources and finite route sets.
- A visual editor, or a judge of browser behavior. Review compares rendered HTML and named blocks for known inputs.
- Proof of production readiness from screenshots.
- A replacement for Kida or Chirp. Plume uses Kida for templates and Chirp for server behavior, and keeps permissions, private state and business logic in the application.

## What counts as progress

For each representative application, measure unchanged round trips, the correctness of affected route lists, blocked ambiguous edits, bytes shipped and interaction regressions. Use browser checks across screen sizes. Run future ownership evaluations on independent applications as well as Gilded, which informed the design.

Automatic removal of arbitrary JavaScript is outside that promise. `plume owners` proposes owners for stylesheets and scripts and never proposes deletion.
