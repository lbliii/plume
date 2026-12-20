# Why Plume exists

At first, changing the title of a journal is easy. Open the page, find
the words and type the new ones. A few months later the same words appear
in the browser tab, in a link at the top of every page and in an old entry
quoting the original title. Which ones did the editor mean?

[Field notes](first-edits.md) is small enough to see the problem. The
masthead and the home page both say “Ridge journal”. Changing the link
in the masthead affects two routes. The title of the home page is a
separate decision. A search for the old name finds the words. Rendering
the edit shows its reach.

Plume grew out of wanting both views of a project. When you maintain the
journal, it helps to have one place to change the masthead. When you edit
the copy, it helps to read everything together. You can assemble the
sources into one draft, edit it, then ask Plume to put the changes back
in the files that own them.

## What we ask of a change

Can the reviewer tell which files changed and which pages a reader will
see differently? Can they decline a change to the shared masthead and
keep the edit to the entry? Can they recover the original if they leave
the draft alone?

Those questions shape the tools. Review stops on a stale draft. It stages
accepted edits in a fresh directory. A delivery report keeps a stylesheet
shared when it can't establish who needs it. The host still decides which
visitor may read a private entry.

## How we tell whether it works

Compare the reported routes with the pages that actually changed. Check
that an untouched draft survives a round trip byte for byte. Open the
result in a browser and use it at different widths. For a delivery change,
measure what a new visitor downloads and what a returning visitor reuses.

Gilded helped us design these checks. Results on an application we used
to design a tool tell us less about its reach than results on an
[independent application](design/application-graph.md#downstream-regression-benchmarks).
