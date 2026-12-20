---
title: Follow a change through an application
description: Trace a status field to its template and event stream, then use a draft to plan work before the code exists.
weight: 92
---

A teammate wants to add a “paused” status to a run monitor. You find a JSON file with examples of existing statuses. Is that the only file you need to edit? What happens if the run pauses while someone already has the page open?

Plume builds an **application graph** to help answer questions like these. It connects things it finds in the source, such as a field, a block that reads it and a URL that renders that block. Following the connections gives you a smaller set of files to read and a list of questions the source alone couldn’t settle.

## Set up the examples

The graph command ships with Plume 0.4.0. Use Python 3.14 or later in a virtual environment. To follow along with the run monitor, start in the root of the [example repository](https://github.com/lbliii/plume).

```sh
python -m pip install "plume-pages>=0.4.0"
python -m plume graph examples/live/runs --focus Run.status --brief
```

The command reads the project as source. It doesn’t start a server or import the application. You don’t need a database or a Burrow subscription.

## Read the brief

Look at [the detail page](https://github.com/lbliii/plume/blob/master/examples/live/runs/runs/%7Brun_id%7D/page.plume) alongside the JSON. Read the report in this order.

| Field | What to check in the monitor |
| --- | --- |
| `files` | The route’s `page.plume` declares the field and `runs.json` supplies the initial data. |
| `reads` | The Kida block called `status` uses the value in the visible label and in a CSS class. |
| `routes` | A reader sees the status on `GET /runs/{run_id}`. |
| `live` | The topic `runs/{run_id}/status` replaces the contents of `run-status`. |
| `gaps` | The scan couldn’t establish the host binding or its access policy. |

There’s a second subscription on this page for terminal output. It appends lines to a log and never reads the status field. You can leave that code alone while you investigate the paused label.

Look again at the declaration. The field accepts a string, so “paused” already fits. The next questions are about the application. Does the publisher send the new value? Does the text stay legible with the class `status-paused`? Try opening a paused run directly, then [deliver a status change](/docs/live/#start-with-one-worker) to a tab that’s already open. Those two checks exercise different paths.

## When a name means two things

In the store, more than one page declares a field named `Product.price`. Compare the route lists from these two queries.

```sh
python -m plume graph examples/routes/store --focus Product.price --brief
python -m plume graph examples/routes/store --focus 'field:page.plume#Product.price' --brief
```

The qualified name picks the declaration in the index. Use `--json` in place of `--brief` to inspect the individual connections and their evidence.

A report can have `ok` set to true and still contain gaps. It can also contain `findings`, such as a form that appears to submit to the wrong HTTP method. Start at the reported source line and check what the running host actually registers. The [command guide](/docs/cli/#trace-a-field-change) explains when inspecting a host executes Python.

## Plan a change before the code exists

You can describe the dependencies you expect in a new app. In the [notes draft](https://github.com/lbliii/plume/blob/master/docs/design/notes-draft.json), one route saves a title, a second lists titles and a third displays an About page.

```sh
python -m plume graph --draft docs/design/notes-draft.json --agents 2
```

Look at `groups` in the output. The writer and reader of `notes.title` stay together. The About page can proceed independently. This command produces assignments for two people or agents. To inspect what the first one needs, repeat the command with `--packet 1`.

There’s a reason to keep the note routes together. A form can return a successful redirect and still lose the note. The draft includes an example that submits “The alder grove” and then looks for it on the list page.

```sh
python -m plume graph --draft docs/design/notes-draft.json --emit-tests test_acceptance.py
```

Open the generated file. You’ll see the expected HTTP status, redirect and follow-up observation before anyone implements the routes. Supply a test client for the finished application to exercise the behavior. The [contract guide](https://github.com/lbliii/plume/blob/master/docs/design/application-graph.md#generate-acceptance-tests-before-implementation) describes the fixture.

## Check the finished work

Run `python -m plume graph ./new-app --compare docs/design/notes-draft.json --brief` with the path to your implementation. A missing route is a concrete discrepancy. An unresolved relationship means you still need evidence. Even a perfect structural match leaves the question of whether “The alder grove” survives the redirect. That’s why the draft includes a test.

For a larger example, see [what two independent agents recovered from the same application snapshot](/docs/replay/#could-the-whole-starter-travel). The [engineering reference](https://github.com/lbliii/plume/blob/master/docs/design/application-graph.md) covers discovery in Chirp, Kida, JavaScript and TypeScript.
