"""Python loaders for the monitor sample: run data comes from the app, not from JSON.

plume serve, plume check and plume build load this file because it sits at the app root.
A real app (Sunwell) would pass its own database or run manager as services.
"""

from dataclasses import dataclass, field

from plume.diagnostics import PlumeNotFound
from plume.loaders import Loaders

loaders = Loaders()


@dataclass
class Run:
    id: str
    title: str
    status: str  # running | done | failed
    steps: int
    done: int


@dataclass
class RunStore:
    """Stands in for a database or a run manager. Values change while the app runs."""

    runs: dict[str, Run] = field(default_factory=dict)

    def seed(self) -> "RunStore":
        for r in (
            Run("index-docs", "Index the docs", "running", 12, 7),
            Run("nightly-tests", "Nightly tests", "done", 40, 40),
            Run("ship-build", "Ship the desktop build", "failed", 9, 4),
        ):
            self.runs[r.id] = r
        return self


services = RunStore().seed()


@loaders.get("runs")
def runs(ctx) -> list[Run]:
    return sorted(ctx.services.runs.values(), key=lambda r: r.id)


@loaders.get("run")
def run(run: str, ctx) -> Run:
    found = ctx.services.runs.get(run)
    if found is None:
        raise PlumeNotFound(f"no run {run!r}")
    return found


@loaders.get("summary")
async def summary(ctx) -> dict[str, int]:
    counts = {"running": 0, "done": 0, "failed": 0}
    for r in ctx.services.runs.values():
        counts[r.status] = counts.get(r.status, 0) + 1
    return counts


@loaders.keys("run")
def run_ids(ctx) -> list[str]:
    return sorted(ctx.services.runs)
