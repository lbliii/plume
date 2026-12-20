# What we found in three applications

A repeated expression is visible in source. A blocked database writer is
something you can reproduce. Whether an archived chat can still receive a
message is a product decision. Each calls for a different follow-up.

The Sunwell observations below use the December 10 checkout and disposable
fixtures. For the current state, run `plume graph . --plan-findings --brief`
in a development checkout of the application with Plume installed. Use the
report to locate the code again before carrying an old conclusion forward.
See [how the review works](application-graph.md#automatic-application-review).

## Elbysodic • Repeated participant parsing

**Evidence.** The thread creation and thread detail pages define identical `_parse_participant_ids` bodies. Both sites appear in the same automatic finding. The intake page also calls `line.strip()` in both the options filter and result.

**Next check.** Compare blank values, duplicates, ordering and invalid IDs across both forms. Extract a shared parser only if the two contracts agree. Verify option order and blank-line removal when simplifying the intake transformation.

## Furatena • Duplicate home handlers

**Evidence.** The tenant and default home handlers in `src/furatena/catalog/docs_app.py` have identical bodies. Their route declarations differ. Only the default route has a resolved literal path in the current graph.

**Next check.** Exercise both mounts with public and restricted home documents, content negotiation and missing content before extracting a shared helper. Keep tenant resolution and request-time access checks intact.

## Sunwell • Read contention reproduced

The static `read-lock` finding now links constructor and caller locations to candidate GET routes. Only the observation read below was tested for this contention.

**Impact.** A request for a missing observation can wait behind a writer even when a plain SELECT can complete.

**Evidence.** `GET /observations/{resource_id}` enters `scoped_tracking` in `sunwell/mr_status.py`. Creating `ObservationStore` in `sunwell/observations.py` runs schema setup and `BEGIN IMMEDIATE` before looking up the resource. On an initialized fixture the handler returned 404 when idle. With another connection holding `BEGIN IMMEDIATE`, the control SELECT returned no row and the handler raised `SQLITE_BUSY`. The same handler returned 404 after release. The fixture sets the busy timeout to zero to expose lock acquisition. Production wait times and failure frequency remain unmeasured.

**Next check.** Move initialization and additive migrations to a safe database lifecycle boundary in a Sunwell change. Verify fresh databases, upgrades and concurrent startup. Repeat the contention case and require the same 404 with and without the other writer. Keep the existing credential and resource checks.

## Sunwell • Archived chat policy needs clarification

**Evidence.** On the same archived fixture, `POST /runs/{run_id}/rename` returned 200 and changed the title. Pinning returned 409 without a write. Compare `rename_chat` in `sunwell/app.py`, `RunLog.rename` and `set_context_compaction` in `sunwell/run_log.py`, and `_set_pin` in `sunwell/sidebar_pins.py`. Rename checks the identifier alone. Other mutations check archive state. This difference can be intentional.

**Next check.** Decide whether renaming an archived chat is supported. Cover active, archived, missing and restored states. If renaming is forbidden, guard the update atomically and keep the missing-record response distinct.

## Sunwell • Repeated writes worth profiling

**Evidence.** Repeating a normalized title, restoring an already active chat and submitting the current theme each reported one matched row. Independent snapshots found no net change. See `RunLog.rename`, `set_chat_archived` and `set_theme` in `sunwell/run_log.py`. A matched row alone does not establish disk writes or redundant notifications.

**Next check.** Measure repeated submissions, lock duration, journal activity and downstream refreshes. Preserve idempotent success and missing-record behavior. In particular, `rename` currently interprets zero matched rows as a missing chat, so a changed-value filter alone would break repeat submissions.

## Reproduce and maintain

Run from Plume against trusted local sources.

```sh
PYTHON_GIL=0 python tests/graph_downstream.py --only sunwell --sunwell ../sunwell --check \
  --verify-sunwell-sqlite ../sunwell/.venv/bin/python
```

Inspect `apps.sunwell.sqlite_verification.rows.follow_ups` for current outcomes. The verifier runs in a separate process with temporary application state. It records counts, route patterns and status codes. No request values, database contents or user identifiers belong in this log.

For future app scans, record the app, relevant handler and storage function, observed effect, comparison or control, unresolved assumptions, and a concrete verification step. Mark resolved findings with new evidence. Keep changes to downstream applications separate from changes to Plume.
