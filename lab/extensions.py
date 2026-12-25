"""Reviewed extension packages. Data import never evaluates Python or browser code."""

import hashlib
import json
import re
import subprocess
import uuid
from functools import lru_cache

from .common import PROJECT

ROOT = PROJECT.parent / "extensions"
ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
FILES = {
    "panel": "panel.html",
    "worker": "adapter.py",
    "adapter": "adapter.py",
    "simulator": "adapter.py",
    "model": None,
}


def package(directory):
    if directory.is_symlink() or (directory / "manifest.json").is_symlink():
        raise ValueError("Invalid extension directory")
    raw = (directory / "manifest.json").read_bytes()
    if len(raw) > 65536:
        raise ValueError("Oversized extension manifest")
    m = json.loads(raw)
    if not isinstance(m, dict) or not ID.fullmatch(directory.name) or m.get("id") != directory.name:
        raise ValueError("Invalid extension ID")
    kind = m.get("kind")
    if (
        m.get("api") != 1
        or kind not in FILES
        or not isinstance(m.get("version"), str)
        or not isinstance(m.get("limits"), dict)
        or not isinstance(m.get("permissions"), list)
    ):
        raise ValueError("Incompatible extension")
    filename = FILES[kind]
    code = b""
    if filename:
        asset = directory / filename
        if directory.is_symlink() or asset.is_symlink() or asset.stat().st_size > 131072:
            raise ValueError("Invalid extension asset")
        code = asset.read_bytes()
    if kind == "panel" and (
        m.get("input") != "delivery-v1"
        or m["permissions"] != ["aggregate-results"]
        or code.count(b"__AGGREGATE_JSON__") != 1
    ):
        raise ValueError("Panel requires a single aggregate input")
    if kind == "simulator":
        keys = m.get("methods")
        if (
            m.get("input") != "synthetic-series-v1"
            or m["permissions"]
            or not isinstance(keys, list)
            or not keys
            or any(not isinstance(key, str) or not key.isdecimal() for key in keys)
        ):
            raise ValueError("Invalid simulation contract")
    if kind == "worker" and (m.get("input") != "delivery-v1" or m["permissions"]):
        raise ValueError("Workers require offline aggregate input")
    if kind == "model":
        if m["permissions"] or not isinstance(m.get("models"), dict):
            raise ValueError("Invalid model")
        for key, steps in m["models"].items():
            if (
                not key.isdecimal()
                or not isinstance(steps, list)
                or not 1 <= len(steps) <= 12
                or any(not isinstance(s, str) or not 1 <= len(s) <= 150 for s in steps)
            ):
                raise ValueError("Invalid evidence checks")
    return m, code, hashlib.sha256(raw + b"\0" + code).hexdigest()


def installed(root=ROOT):
    try:
        approved = json.loads((root / "enabled.json").read_text())
    except (OSError, ValueError):
        return
    if not isinstance(approved, dict):
        return
    for name, pin in approved.items():
        if ID.fullmatch(name):
            try:
                m, code, digest = package(root / name)
                if digest == pin:
                    yield m, code
            except (OSError, ValueError, TypeError):
                continue


@lru_cache(maxsize=1)
def reviewed_adapter():
    for m, code in installed():
        if m["id"] == "xray" and m["kind"] == "adapter":
            return m | dict(source_sha256=hashlib.sha256(code).hexdigest())
    raise ValueError("The fixed peer adapter is disabled or changed. Review it before running a comparison.")


def simulate(config):
    """Deterministic evidence replay. No socket, provider inference or native code."""
    from .access import research

    key = config.get("method")
    states = config.get("states")
    if set(config) != {"method", "states"} or not isinstance(key, str) or not isinstance(states, list):
        raise ValueError("Choose an installed model and observed states.")
    model = next((m for m, _ in installed() if m["kind"] == "model" and key in m["models"]), None)
    method = next((r for r in research()["methods"] if r["id"] == key), None)
    if not model or not method:
        raise ValueError("Unknown observation model.")
    steps = model["models"][key]
    if len(steps) != len(states) or any(t not in ("yes", "no", "") for t in states):
        raise ValueError("Supply one observation per step.")
    outcome = (
        "Required observation absent"
        if "no" in states
        else ("Insufficient evidence" if "" in states else "Consistent with the described behavior")
    )
    return dict(
        model=model["id"],
        version=model["version"],
        method=key,
        outcome=outcome,
        scope="Synthetic observations only",
        references=method["references"],
        events=[dict(observation=label, state=value or "unknown") for label, value in zip(steps, states)],
    )


def views():
    panels, models, examples, comparisons = [], {}, {}, {}
    for m, code in installed():
        if m["kind"] == "panel":
            panels.append(dict(id=m["id"], title=m.get("title", m["id"]), html=code.decode()))
        elif m["kind"] == "adapter" and m["id"] == "xray":
            from .topology import TUNNELS

            if set(m["methods"]) == set(TUNNELS):
                for path, key in m["methods"].items():
                    comparisons[key] = dict(path=path, engine=m["engine"], build=m["build"])
        elif m["kind"] == "model":
            # Use the same first matching approval as simulate().
            for key, steps in m["models"].items():
                models.setdefault(key, steps)
        elif m["kind"] == "simulator":
            for key in m["methods"]:
                sample = PROJECT.parent / "evidence" / "review" / f"model-{key}.json"
                try:
                    if sample.stat().st_size > 65536:
                        continue
                    data = json.loads(sample.read_text())
                    if data.get("digest") == package(ROOT / m["id"])[2] and data["method"] == key:
                        examples[key] = data
                except (OSError, ValueError, TypeError, KeyError, AttributeError):
                    continue
    return dict(panels=panels, models=models, examples=examples, comparisons=comparisons)


def series_input(manifest, data):
    if (
        not isinstance(data, dict)
        or data.get("method") not in manifest["methods"]
        or not isinstance(data.get("cases"), list)
        or not 1 <= len(data["cases"]) <= 100
    ):
        raise ValueError("Supply a supported method and 1 to 100 synthetic cases")
    cases = []
    for case in data["cases"]:
        if not isinstance(case, dict):
            raise ValueError("Invalid model case")
        available = case.get("available")
        delay = case.get("delay_ms")
        deadline = case.get("deadline_ms")
        if (
            not isinstance(available, list)
            or not isinstance(delay, list)
            or not 1 <= len(available) == len(delay) <= 20
            or any(type(flag) is not bool and flag is not None for flag in available)
            or any(type(v) is not int or v < 0 or v > 86400000 for v in [deadline, *delay])
        ):
            raise ValueError("Invalid synthetic observations")
        cases.append(dict(available=available, delay_ms=delay, deadline_ms=deadline))
    return dict(method=data["method"], cases=cases)


def command(args):
    import sys

    if args.action == "simulate":
        print(
            json.dumps(
                simulate({"method": args.name, "states": ["" if v == "unknown" else v for v in args.states]}),
                indent=2,
            )
        )
        return 0
    if args.action == "list":
        print(json.dumps([m for m, _ in installed()], indent=2))
        return 0
    if not ID.fullmatch(args.name or ""):
        raise ValueError("Specify a package ID")
    manifest, source, digest = package(ROOT / args.name)
    if args.action == "check":
        print(json.dumps(dict(manifest=manifest, digest=digest), indent=2))
        return 0
    if manifest["kind"] not in ("simulator", "worker") or (manifest, source) not in list(installed()):
        raise ValueError("Choose a reviewed offline worker")
    from .host import ensure_local_docker

    ensure_local_docker()
    data = json.loads(sys.stdin.buffer.read(1024 * 1024))
    if manifest["kind"] == "simulator":
        subset = series_input(manifest, data)
    else:
        if (
            not isinstance(data, dict)
            or not {"valid", "passed", "planned", "cells", "latency"} <= data.keys()
        ):
            raise ValueError("Expected comparison.json on standard input")
        subset = {key: data[key] for key in ("valid", "passed", "planned", "cells", "latency")}
    if not re.fullmatch(r"[a-z0-9][a-zA-Z0-9:_/.-]*", args.image):
        raise ValueError("Invalid local image")
    name = "lab-review-" + uuid.uuid4().hex
    # No host mounts or network. Only reviewed source and the selected summary cross stdin.
    try:
        proc = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--name",
                name,
                "--pull=never",
                "--network",
                "none",
                "--read-only",
                "--pids-limit",
                "16",
                "--memory",
                "64m",
                "--cpus",
                ".25",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--user",
                "65534:65534",
                "-i",
                "--entrypoint",
                "python",
                args.image,
                "-I",
                "-B",
                "-c",
                source.decode(),
            ],
            input=json.dumps(subset).encode(),
            timeout=20,
            check=True,
            stdout=subprocess.PIPE,
        )
    except subprocess.TimeoutExpired as exc:
        subprocess.run(["docker", "rm", "-f", name], check=False, timeout=10, capture_output=True)
        raise ValueError("Offline worker exceeded the time limit") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError("Offline worker failed") from exc
    result = json.loads(proc.stdout)
    if manifest["kind"] == "simulator":
        from .access import catalog

        method = catalog()[data["method"]]
        result = dict(
            scope="Synthetic model only",
            method=method["id"],
            references=method["references"],
            model=manifest["id"],
            version=manifest["version"],
            digest=digest,
            inputs=subset,
            results=result,
        )
    print(json.dumps(result, indent=2))
    return 0
