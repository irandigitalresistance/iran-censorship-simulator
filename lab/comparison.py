"""Plan bounded comparisons and account for all trials, including retries."""

import hashlib
import json
import uuid
from collections import defaultdict
from functools import lru_cache

from . import extensions, scenarios
from . import topology as t
from .common import PROJECT

DEFAULT_TRIALS = 5


@lru_cache(maxsize=1)
def adapter():
    info = extensions.reviewed_adapter()
    if info["api"] != 1 or info["kind"] != "adapter" or set(info["methods"]) != set(t.TUNNELS):
        raise ValueError("The reviewed adapter and lab topology disagree.")
    return info


@lru_cache(maxsize=1)
def catalog_revision():
    root = PROJECT.parent / "evidence" / "access-methods"
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in (".json", ".csv", ".md"):
            digest.update(str(path.relative_to(root)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def identity():
    context = dict(catalog=catalog_revision(), engine=adapter(), topology=t.topology())
    return hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()


def partition(paths, conditions, repetitions, parallel, per_batch):
    """Keep condition numbers stable even when the per-run stage budget is small."""
    for start in range(0, len(paths), parallel):
        group = paths[start : start + parallel]
        for offset in range(0, len(conditions), scenarios.MAX_STEPS):
            subset = conditions[offset : offset + scenarios.MAX_STEPS]
            for first in range(1, repetitions + 1, per_batch):
                yield dict(
                    paths=group,
                    conditions=subset,
                    offset=offset,
                    first=first,
                    count=min(per_batch, repetitions - first + 1),
                )


def schedule(config, estimate, free):
    spec = config.get("tunnel")
    seconds = scenarios.duration(config.get("seconds", 5))
    if (
        set(config) - {"tunnel", "seconds", "auto", "steady"}
        or config.get("steady")
        or not config.get("auto", True)
        or not isinstance(spec, dict)
        or set(spec) - {"client", "condition", "trials", "paths", "parallel", "batch"}
    ):
        raise ValueError("Use only supported comparison options.")
    selection = {k: spec.get(k) for k in ("client", "condition")}
    conditions = scenarios.tunnel_conditions(selection)
    paths = spec.get("paths", list(t.TUNNELS))
    if (
        not isinstance(paths, list)
        or not paths
        or any(not isinstance(p, str) or p not in t.TUNNELS for p in paths)
        or len(set(paths)) != len(paths)
    ):
        raise ValueError("Select distinct, installed lab paths.")
    trials = spec.get("trials", DEFAULT_TRIALS)
    if type(trials) is not int or not 1 <= trials <= 1000:
        raise ValueError("Choose 1 to 1000 repetitions per cell.")
    limit = adapter()["limits"]["concurrent_paths"]
    parallel = spec.get("parallel", min(limit, len(paths)))
    if type(parallel) is not int or not 1 <= parallel <= min(limit, len(paths)):
        raise ValueError(f"Choose a group of up to {min(limit, len(paths))} installed paths.")
    batch = spec.get("batch", min(trials, 10))
    if type(batch) is not int or not 1 <= batch <= 20:
        raise ValueError("A batch can include 1 to 20 repetitions per cell.")

    def size(n, steps):
        return estimate([{"seconds": max(seconds, 3 * n + 1)}] * (steps + 2))

    if "batch" not in spec:
        while batch > 1 and size(batch, min(len(conditions), scenarios.MAX_STEPS)) > free:
            batch -= 1
    definition = dict(
        tunnel=selection | dict(paths=paths, trials=trials, parallel=parallel, batch=batch), seconds=seconds
    )
    jobs = list(partition(paths, list(conditions), trials, parallel, batch))
    needed = [size(j["count"], len(j["conditions"])) for j in jobs]
    stages = sum(2 + len(j["conditions"]) for j in jobs)
    return dict(
        definition=definition,
        batches=len(jobs),
        stages=stages,
        planned=sum((len(j["paths"]) + 1) * (len(j["conditions"]) + 2) * j["count"] for j in jobs),
        experiments=len(paths) * len(conditions) * trials,
        min_seconds=seconds * stages,
        estimated_seconds=sum(max(seconds, 3 * j["count"] + 1) * (len(j["conditions"]) + 2) for j in jobs),
        estimated_bytes=sum(needed),
        next_bytes=needed[0],
        free_bytes=free,
        capacity=t.capacity(t.ACTIVE),
        groups=[paths[n : n + parallel] for n in range(0, len(paths), parallel)],
    )


def batches(definition):
    s = definition["tunnel"]
    selection = {k: s[k] for k in ("client", "condition")}
    return list(
        partition(
            s["paths"], list(scenarios.tunnel_conditions(selection)), s["trials"], s["parallel"], s["batch"]
        )
    )


def valid(row):
    return row.get("revision") == row.get("end_revision") and row.get("revision") is not None


def key(row):
    return row["step_id"], row["path"], row.get("repetition", 1)


def prepare(info, index=0, previous=(), comparison_id=None):
    spec = info["definition"]
    job = batches(spec)[index]
    sel = {k: spec["tunnel"][k] for k in ("client", "condition")}
    plan = scenarios.make_plan({"seconds": spec["seconds"], "tunnel": sel}, subset=job["conditions"])
    for n, stage in enumerate(plan["steps"], job["offset"] + 1):
        stage["id"] = f"step-{n}"
    cid = comparison_id or uuid.uuid4().hex[:16]
    skip = [list(cell) for cell in sorted(set(previous)) if cell[0].startswith("step-")]
    plan["tunnel"] = sel | dict(
        paths=job["paths"],
        trials=job["count"],
        first=job["first"],
        skip=skip,
        comparison_id=cid,
        batch_index=index,
    )
    plan["comparison"] = dict(
        format="comparison-v1",
        id=cid,
        index=index,
        count=info["batches"],
        definition=spec,
        signature=identity(),
        catalog=catalog_revision(),
        engine=adapter(),
    )
    return plan


def expected(plan, step=None):
    spec = plan["tunnel"]
    skipped = set(map(tuple, spec.get("skip", [])))
    start = spec.get("first", 1)
    return {
        (stage["id"], p, n)
        for stage in plan["plan"]
        if step is None or stage["id"] == step
        for p in ["direct", *spec.get("paths", t.TUNNELS)]
        for n in range(start, start + spec.get("trials", 1))
    } - skipped


def summarize(plan, events):
    required = expected(plan)
    accepted = {}
    invalid = set()
    by_path = defaultdict(list)
    for row in events:
        k = key(row)
        if k not in required:
            continue
        if not valid(row):
            invalid.add(k)
        else:
            accepted.setdefault(k, row)
    counts = defaultdict(lambda: dict(passed=0, failed=0, excluded=0, missing=0))
    warnings = []
    for step, path, n in sorted(required):
        k = step, path, n
        row = accepted.get(k)
        cell = counts[(step, path)]
        if row is None:
            cell["excluded" if k in invalid else "missing"] += 1
        else:
            success = row.get("outcome") == "ok"
            cell["passed" if success else "failed"] += 1
            if success and "elapsed_ms" in row:
                by_path[path].append(row["elapsed_ms"])
            if not success and step in ("baseline", "recovery"):
                warnings.append(f"{path} failed a {step} control")
    cells = []
    for (step, path), c in counts.items():
        total = c["passed"] + c["failed"]
        outcome = (
            "unmeasured"
            if not total
            else "failed"
            if not c["passed"]
            else "passed"
            if not c["failed"]
            else "mixed"
        )
        cells.append(
            dict(step_id=step, path=path, **c, outcome=outcome, rate=c["passed"] / total if total else None)
        )
    total = len(accepted)
    return dict(
        planned=len(required),
        valid=total,
        passed=sum(c["passed"] for c in cells),
        excluded=len(invalid - accepted.keys()),
        missing=len(required - accepted.keys() - invalid),
        cells=cells,
        warnings=sorted(set(warnings)),
        latency=[
            dict(path=p, count=len(a), mean_ms=round(sum(a) / len(a), 2)) for p, a in sorted(by_path.items())
        ],
    )


def series_summary(store, run):
    """Count experimental cells once across all attempts. Controls stay in each recording."""
    group = run["config"]["comparison"]
    order = group["definition"]["tunnel"]
    jobs = batches(group["definition"])
    history = store.comparison_history(group["id"])
    by_batch = defaultdict(list)
    for record in reversed(history):
        by_batch[record["index"]].append(record)
    counts = defaultdict(lambda: dict(passed=0, failed=0, missing=0, excluded=0))
    warnings = []
    for i, job in enumerate(jobs):
        # Bound deduplication to one batch instead of every recorded request.
        accepted = {}
        invalid = set()
        for record in by_batch[i]:
            for row in store.trial_events(record["id"], "tunnel"):
                if not row.get("step_id", "").startswith("step-") or row["path"] == "direct":
                    continue
                cell = key(row)
                if valid(row):
                    accepted.setdefault(cell, row["outcome"])
                else:
                    invalid.add(cell)
        for j, condition in enumerate(job["conditions"], job["offset"] + 1):
            for path in job["paths"]:
                bucket = counts[condition, path]
                for n in range(job["first"], job["first"] + job["count"]):
                    k = (f"step-{j}", path, n)
                    if k in accepted:
                        bucket["passed" if accepted[k] == "ok" else "failed"] += 1
                    else:
                        bucket["excluded" if k in invalid else "missing"] += 1
        if by_batch[i] and not any(r["status"] == "complete" for r in by_batch[i]):
            warnings.append(i + 1)
    totals = {
        field: sum(item[field] for item in counts.values())
        for field in ("passed", "failed", "missing", "excluded")
    }
    return dict(
        id=group["id"],
        engine=group["engine"],
        trials=order["trials"],
        batches=group["count"],
        finished=len({r["index"] for r in history if r["status"] == "complete"}),
        planned=sum(totals.values()),
        **totals,
        incomplete_batches=warnings,
        cells=[
            dict(condition=condition, path=path, **values) for (condition, path), values in counts.items()
        ],
    )
