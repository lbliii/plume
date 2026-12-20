---
title: Running pages
description: Choose where an interaction runs by asking what it needs to know and how long the result must last.
weight: 45
---

A reader opens the elevation profile. Another reader posts a correction to the recorded height. Both click a button, but only the correction has to reach someone else.

## In the browser

A static page already has enough information to show a hidden chart. A [local interaction](/docs/interactions/) changes a boolean and keeps the button and panel in sync. [Motion Studio](/docs/motion/) shows how to animate that change, including what happens when you close a panel halfway through opening it.

Try the profile button, then reload the page. Losing the open state is harmless here. Losing a submitted correction would be a different matter.

## With a host

| What the reader expects | What the host supplies |
| --- | --- |
| “Save this correction.” | A [form handler](/docs/hosting/#connect-a-form) checks permission, validates the submission and writes the result. |
| “Show me the latest reading when I open the page.” | A [Python loader](/docs/preview/#read-fresh-data) returns current data for that request. |
| “Update this page while I’m watching.” | A [live subscription](/docs/live/) delivers changes to an open browser. |

A small browser widget can also depend on a host to deliver its runtime. The [counter example](/docs/preview/#add-a-bounded-counter) shows why a successful static check doesn’t tell you whether the buttons work.

In the [gallery](https://lbliii.github.io/plume/gallery.html), read the preview label before you try a form. A local simulation lets you explore the interface without saving anything to a real service.
