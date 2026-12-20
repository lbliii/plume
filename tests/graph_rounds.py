"""Bounded parallel proposal generation for graph_evolve. No app sources in briefs."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
from time import monotonic, sleep

INSTRUCTIONS = """Optimize the named metric in Plume's static graph on free-threaded
CPython 3.14. Work only from this JSON, no tools, commands or file access.
Return one focused, substantial optimization as exact unique literal replacements
in the supplied source, applied in order. Include indentation and real newlines.
Preserve all inputs, observable ordering, errors, every graph fact, ownership
and alias relationships. Graphs may be mutated between calls. No persistent
caches, shortcuts for benchmarks, dependencies, external state, unsafe code,
changes to tests or weakening validation. Aim to remove work on ordinary apps.
Learn from history. Keep previous wins and try a different approach after misses.
If no safe idea remains return an empty edits array and explain why.
Profile includes the entire graph even though edits are limited to these files.
_reach(seeds, links) returns the set of seeds plus transitive neighbors.
Respond with JSON only: {"hypothesis": "...", "edits": [{"file":"...", "old":"...", "new":"..."}]}.
"""


def schema(**fields):
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


STRING = {"type": "string"}
RESPONSE = schema(
    hypothesis=STRING,
    edits={"type": "array", "items": schema(file=STRING, old=STRING, new=STRING)},
)


def dispatch(command, folder, task):
    folder.mkdir()
    prompt = json.dumps(task)
    if command[0] == "codex":
        (folder / "response.json").write_text(json.dumps(RESPONSE))
        argv = [
            command[1],
            "exec",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "--json",
            "--output-schema",
            "response.json",
            "--output-last-message",
            "answer.json",
            "-",
        ]
    else:
        argv = [command[1]]
    result = subprocess.run(
        argv, cwd=folder, input=prompt, text=True, capture_output=True, timeout=300
    )
    if result.returncode:
        raise RuntimeError(f"Agent failed in {folder.name}: {result.stderr[-500:]}")
    usage = {}
    if command[0] == "codex":
        for line in result.stdout.splitlines():
            event = json.loads(line)
            if event.get("type") == "turn.completed":
                usage = event.get("usage", {})
        raw = (folder / "answer.json").read_text()
    else:
        raw = result.stdout
    answer = json.loads(raw)
    if not isinstance(answer, dict) or not isinstance(answer.get("hypothesis"), str):
        raise ValueError("Missing hypothesis")
    return answer, usage


def materialize(folder, source, edits):
    if not isinstance(edits, list) or len(edits) > 24:
        raise ValueError("Invalid edit count")
    files = source.copy()
    for edit in edits:
        if not isinstance(edit, dict) or not all(
            isinstance(edit.get(k), str) for k in ("file", "old", "new")
        ):
            raise ValueError("Malformed edit")
        name = edit["file"]
        if name not in files:
            raise ValueError("Out-of-scope edit")
        old = edit["old"]
        if not old or files[name].count(old) != 1:
            raise ValueError(f"Expected exactly one match in {name}")
        files[name] = files[name].replace(old, edit["new"])
        if len(files[name].encode()) > 256_000:
            raise ValueError("Replacement too large")
    # Write into an evaluator-owned directory, separate from the agent's cwd.
    folder.mkdir()
    for name, value in files.items():
        if value != source[name]:
            (folder / name).write_text(value)
    if not any(folder.iterdir()):
        raise ValueError("No change")


def feedback(row):
    fields = ("round", "hypothesis", "decision")
    item = {k: row[k] for k in fields if k in row}
    if reason := row.get("reason"):
        # Never forward process diagnostics, paths or provider stderr.
        if "metrics" in row and not row.get("timing_passed"):
            item["reason"] = reason
        elif reason.startswith(("Expected exactly", "Repeated change", "No change")):
            item["reason"] = reason
        else:
            item["reason"] = "Did not qualify for correctness, scope or review"
    for metric in ("build", "snapshot"):
        scores = row.get("metrics", {}).get(metric + "/corpus")
        if scores:
            item[metric] = {k: scores[k] for k in ("gain_pct", "wins")}
    if "matched_metrics" in row:
        item["matched_snapshot"] = row["matched_metrics"]["corpus"]
    return item


class Campaign:
    @staticmethod
    def options(parser):
        parser.add_argument("--agent", help="codex or a trusted JSON executable")
        parser.add_argument(
            "--rounds", type=int, help="Round budget, 1 to 8 (default 5)"
        )
        parser.add_argument(
            "--trust-proposals",
            action="store_true",
            help="Run generated Python without review. Only in an isolated trusted environment.",
        )

    @classmethod
    def create(cls, args, parser, scopes):
        if not args.agent:
            if args.rounds is not None or args.trust_proposals:
                parser.error("Round options require --agent")
            return None
        if args.profile or args.candidate:
            parser.error("--agent cannot be mixed with --candidate or --profile")
        limit = 5 if args.rounds is None else args.rounds
        if not 1 <= limit <= 8:
            parser.error("Use 1 to 8 rounds")
        exe = shutil.which(args.agent)
        if not exe:
            parser.error("Agent executable not found")
        command = (args.agent, str(Path(exe).absolute()))
        return cls(args.output.resolve(), scopes, command, limit, args.trust_proposals)

    def __init__(self, output, scopes, command, limit, trust):
        self.output = output
        self.scopes = scopes
        self.command = command
        self.limit = limit
        self.trust = trust

    def review(self, record, change):
        path = self.output / (record["name"] + ".diff")
        path.write_text(change)
        if self.trust:
            return
        print(
            f"Review {path.name} then write {record['sha256']} or reject to {path.stem}.review",
            flush=True,
        )
        choice = path.with_suffix(".review")
        until = monotonic() + 900
        while monotonic() < until:
            if choice.exists():
                value = choice.read_text().strip()
                if value == "reject":
                    raise ValueError("Review declined")
                if value == record["sha256"]:
                    return
            sleep(1)
        raise RuntimeError("Review timed out")

    def task(self, n, target, profile, history, selected):
        prior = [feedback(r) for r in history if r["target"] == target]
        source = {
            f: (selected / "src/plume" / f).read_text() for f in self.scopes[target]
        }
        return dict(
            instructions=INSTRUCTIONS,
            round=n,
            target=target,
            source=source,
            history=prior,
            strategy=(
                "Start from the largest removable cost."
                if not prior
                else "Build on the winner using the updated profile."
                if prior[-1]["decision"] == "retain"
                else "Change approach. Avoid the rejected idea and its measured tradeoffs."
            ),
            profile=profile[target],
            walks=profile.get("walks", []) if target == "build" else [],
            requirement="5% median paired time saved and 5 wins in 6 trials. Protect both metrics.",
        )

    def run(self, report, current, compete):
        history = report["candidates"]
        profile = report["profile"]
        report["campaign"] = dict(
            agent=Path(self.command[0]).name,
            budget=self.limit,
            review=not self.trust,
            patience=2,
            rounds=[],
        )
        campaign = report["campaign"]
        flat = 0
        for n in range(1, self.limit + 1):
            first = len(history)
            print(f"Dispatch round {n}", flush=True)
            tasks = {
                t: self.task(n, t, profile, history, current()) for t in self.scopes
            }
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = {
                    t: pool.submit(
                        dispatch, self.command, self.output / f"agent-{n}-{t}", task
                    )
                    for t, task in tasks.items()
                }
            # Do not run inference concurrently with measured pairs.
            for target, job in jobs.items():
                name = f"round-{n}-{target}"
                row = dict(round=n, name=name, target=target, decision="reject")
                folder = self.output / name
                try:
                    answer, usage = job.result()
                    row.update(hypothesis=answer["hypothesis"][:600], usage=usage)
                    materialize(folder, tasks[target]["source"], answer.get("edits"))
                except (
                    ValueError,
                    RuntimeError,
                    OSError,
                    subprocess.TimeoutExpired,
                ) as e:
                    row["reason"] = str(e)[:500]
                    history.append(row)
                    print(name, row["reason"], flush=True)
                    continue
                compete(target, folder, row)
                if row["decision"] == "retain":
                    profile = row["profile"]

            rows = history[first:]
            wins = [r["target"] for r in rows if r["decision"] == "retain"]
            measured = sum("metrics" in r for r in rows)
            # Failed workers, duplicate patches, bad evidence and incomplete
            # verification are never evidence of a performance plateau.
            stalled = not wins and all(
                "metrics" in r and not r.get("timing_passed") for r in rows
            )
            flat = flat + 1 if stalled else 0
            campaign["rounds"].append(
                dict(round=n, retained=wins, measured=measured, flat=flat)
            )
            if flat == 2:
                campaign["stop"] = "plateau"
                return
            if all("hypothesis" not in r for r in rows):
                raise RuntimeError("No agents returned a usable response")
        campaign["stop"] = "budget"
