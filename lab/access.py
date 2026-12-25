"""Read the curated historical record. No network access or live lab state."""

import calendar
import csv
import json
import re
from datetime import date
from functools import lru_cache
from urllib.parse import urlsplit

from .common import PROJECT

ROOT = PROJECT.parent / "evidence" / "access-methods"
CONDITIONS = {
    "dns": "DNS interference",
    "curfew": "Mobile curfew",
    "shutdown": "International shutdown",
    "recovery": "Partial recovery",
    "before": "Before disruption",
    "after": "After curfew",
    "selective": "Selective restrictions",
    "transport": "Transport disruption",
    "messaging": "Messaging restrictions",
    "protests": "Protest restrictions",
    "performance": "Transfer performance",
    "comparison": "Comparison period",
    "unknown": "Policy unknown",
}
# Period context describes the sample date, never the cause of an individual failure.
PERIODS = {
    "2017-01-01": "selective",
    "2022-09-16": "before protests",
    "2022-09-24": "curfew dns protests",
    "2022-10-05": "transport protests",
    "2023-02-01": "comparison",
    "2024-10-09": "comparison unknown",
    "2025-02-14": "comparison unknown",
    "2025-06-10": "before",
    "2025-06-18": "shutdown",
    "2025-06-19": "shutdown",
    "2025-06-21": "recovery",
    "2025-06-25": "recovery",
    "2026-01-07": "before transport",
    "2026-01-12": "shutdown",
    "2026-01-29": "recovery",
    "2026-02-20": "comparison",
    "2026-03-20": "shutdown",
    "2026-05-27": "recovery",
    "2026-11-10": "selective",
}
WINDOWS = {
    "Before typical curfew hours": "before dns protests",
    "First hour of typical curfew": "curfew dns protests",
    "Middle six hours of typical curfew": "curfew dns protests",
    "Last hour of typical curfew": "curfew dns protests",
    "After typical curfew hours": "after dns protests",
    "Before reported international traffic collapse": "before",
    "Onset of traffic collapse": "shutdown",
    "Late day under severe restrictions": "shutdown",
    "Uneven partial recovery": "recovery",
}
LINK = re.compile(r"\[([^\]]+)\]\((https://[^)\s]+)\)")


def records(filename):
    with (ROOT / filename).open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream)


def cells(line):
    return [cell.strip() for cell in line.strip("|").split("|")]


def catalog(root=ROOT):
    """IDs and aliases survive renames. Published evidence remains separate from simulations."""
    methods = {}
    for path in (root / "methods").glob("*/method.json"):
        row = json.loads(path.read_text(encoding="utf-8"))
        key = path.parent.name
        if not re.fullmatch(r"[1-9][0-9]{0,8}", key) or row.get("id") != key or key in methods:
            raise ValueError(f"Bad method ID in {path.name}")
        required = ("name", "family", "concept", "limits", "grade", "scope", "note")
        if not all(isinstance(row.get(k), str) and row[k].strip() for k in required):
            raise ValueError(f"Missing field in method {key}")
        for field in ("aliases", "diagram"):
            if not isinstance(row.get(field), list) or not all(isinstance(v, str) for v in row[field]):
                raise ValueError(f"Invalid {field} in method {key}")
        for field in ("sources", "references"):
            if not isinstance(row.get(field), list) or (field == "references" and not row[field]):
                raise ValueError(f"Missing {field} in method {key}")
            for label, url in row[field]:
                parts = urlsplit(url)
                if not label or parts.scheme != "https" or not parts.hostname or parts.username:
                    raise ValueError(f"Invalid source in method {key}")
        methods[key] = row | {"results": [], "projects": []}
    return dict(sorted(methods.items(), key=lambda pair: int(pair[0])))


def projects(methods, root=ROOT):
    checks = {(r["project"], r["revision"]): r for r in json.loads((root / "source-checks.json").read_text())}
    items = json.loads((root / "projects.json").read_text())
    audit_path = root.parent / "review" / "modules.json"
    audits = (
        {(row["project"], row.get("revision")): row for row in json.loads(audit_path.read_text())}
        if audit_path.is_file()
        else {}
    )
    seen = set()
    for item in items:
        name, revision = item["project"], item["revision"]
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name)
            or not re.fullmatch("[0-9a-f]{40}", revision)
            or (name, revision) in seen
        ):
            raise ValueError("Invalid source revision")
        seen.add((name, revision))
        item["dependencies"] = audits.get((name, revision), {}).get("dependencies", [])
        item["check"] = checks.get((name, revision), {}).get("assessment", "unchecked")
        for key in item["methods"]:
            methods[key]["projects"].append(name)
    return items


def interval(value, last=False):
    """Expand coarse publication periods only for overlap filtering."""
    if not value:
        return ""
    if len(value) == 4:
        value += "-12" if last else "-01"
    if len(value) == 7:
        day = calendar.monthrange(*map(int, value.split("-")))[1] if last else 1
        value += f"-{day:02d}"
    return date.fromisoformat(value).isoformat()


def counts(row):
    yes, total = int(row["positive_records"]), int(row["total_records"])
    if not 0 <= yes <= total or total == 0:
        raise ValueError("Invalid access measurement count.")
    return dict(yes=yes, total=total, outcome="worked" if yes == total else "failed" if not yes else "mixed")


def add_samples(methods, providers):
    windows = {}
    for row in records("iran-event-windows.csv"):
        key = (row["method_id"], row["date_utc"], row["asn"])
        context = row["window_context"]
        windows.setdefault(key, []).append(
            dict(
                time=row["start_utc_inclusive"] + "–" + row["end_utc_exclusive"],
                context=context,
                conditions=WINDOWS[context].split(),
                **counts(row),
            )
        )
    for row in records("iran-provider-results.csv"):
        key, start, asn = row["method_id"], row["period_start_utc"], row["asn"]
        method = methods[key]
        if row["method"] not in [method["name"], *method["aliases"]]:
            raise ValueError("Access sample belongs to a different method.")
        providers[asn] = dict(name=row["network_label"], country=row["registration_cc"])
        parts = windows.pop((key, start, asn), [])
        result = counts(row)
        if parts and any(sum(part[k] for part in parts) != result[k] for k in ("yes", "total")):
            raise ValueError("Event windows do not match the daily evidence.")
        method["criterion"] = row["positive_criterion"]
        method["test"] = row["ooni_test"]
        method["results"].append(
            dict(
                start=start,
                end=row["period_end_utc"],
                providers=[asn],
                evidence="Measured",
                conditions=PERIODS.get(start, "unknown").split(),
                context=row["period_context"],
                variant="" if row["variant"] == "Unspecified" else row["variant"],
                windows=parts,
                **result,
            )
        )
    if windows:
        raise ValueError("Unmatched outage windows.")


def add_observations(methods, providers, sources):
    for row in records("iran-observations.csv"):
        method = methods[row["method_id"]]
        start, end = row["start"], row["end"] or row["start"]
        networks = row["providers"].split()
        tags = row["conditions"].split()
        if not set(networks) <= providers.keys() or not set(tags) <= CONDITIONS.keys():
            raise ValueError("Unknown observation provider or condition.")
        links = [
            method["sources"][int(key) - 1] if key.isdigit() else sources[key]
            for key in row["sources"].split()
        ]
        method["results"].append(
            dict(
                start=interval(start),
                end=interval(end, True),
                period=start if start == end else start + " – " + end,
                providers=networks,
                evidence=row["evidence"],
                conditions=tags,
                outcome=row["outcome"],
                note=row["observation"],
                sources=links or method["sources"],
            )
        )

    # Transport estimates are national and cannot fill a provider's missing test.
    notes = (ROOT / "iran-samples.md").read_text(encoding="utf-8")
    for line in notes.split("## Bridge usage estimates\n", 1)[1].splitlines():
        if line.startswith("| 20"):
            day, *values = cells(line)
            for key, value in zip(("40", "41", "42", "43"), values):
                methods[key]["results"].append(
                    dict(
                        start=day,
                        end=day,
                        providers=["national"],
                        conditions=PERIODS[day].split(),
                        evidence="Telemetry",
                        outcome="indirect",
                        sources=[sources["tor"]],
                        note=f"Tor Metrics estimated {value} daily clients for this transport. "
                        "The estimate has no test denominator or confirmation of a completed page.",
                    )
                )


@lru_cache(maxsize=1)
def studies():
    """Keep selected reading separate from the outcome tables and the automated screen."""
    data = json.loads((ROOT.parent / "review" / "studies.json").read_text())
    seen = set()
    for study in data:
        if not study["records"] or not study["methods"]:
            raise ValueError("A study needs catalog methods and indexed records.")
        for url in study["records"]:
            parts = urlsplit(url)
            if parts.scheme != "https" or not parts.hostname or parts.username or url in seen:
                raise ValueError("Invalid or repeated study record.")
            seen.add(url)
    return data


@lru_cache(maxsize=1)
def research():
    methods = catalog()
    providers = {
        key: {"name": name}
        for key, name in (
            ("national", "National data"),
            ("unknown", "Unspecified provider"),
            ("local", "Local or offline"),
            ("starlink", "Starlink"),
        )
    }
    samples = (ROOT / "iran-samples.md").read_text(encoding="utf-8")
    links = dict(LINK.findall(samples))

    def source(name):
        return (name, links[name])

    sources = {
        "ooni": source("OONI public archive"),
        "tor": source("Tor Metrics Iran series"),
        "dns": methods["1"]["sources"][0],
        "web": source("2017 Web Connectivity aggregate"),
    }
    add_samples(methods, providers)
    add_observations(methods, providers, sources)
    for study in studies():
        for key in study["methods"]:
            methods[key].setdefault("studies", []).append(study)
    for method in methods.values():
        method["results"].sort(key=lambda row: row["start"], reverse=True)
    return dict(
        methods=list(methods.values()),
        projects=projects(methods),
        providers=providers,
        conditions=CONDITIONS,
        sources=sources,
    )


@lru_cache(maxsize=1)
def _leads():
    base = ROOT.parent / "review"
    log = json.loads((base / "searches.json").read_text())
    records = json.loads((base / "leads.json").read_text())
    audits = json.loads((base / "modules.json").read_text())
    lookup = {r["project"].casefold(): r for r in audits}
    selections = {url: study for study in studies() for url in study["records"]}
    # Include seeds that topic searches missed, retaining the original search denominators.
    pinned = {item["project"].casefold(): item for item in research()["projects"]}
    hits = {r["title"].casefold() for r in records if r["url"].startswith("https://github.com/")}
    for name in sorted(pinned.keys() - hits):
        project = pinned[name]
        records.append(
            dict(
                title=project["project"],
                url="https://github.com/" + project["project"],
                year=None,
                status="pinned",
                searches=[],
                archived=project["archived"],
            )
        )
    records.sort(key=lambda r: r["status"] != "pinned")
    for r in records:
        if r["url"] in selections:
            r["study"] = selections[r["url"]]
        if r["url"].startswith("https://github.com/") and r["title"].casefold() in lookup:
            r["module_check"] = lookup[r["title"].casefold()]
    return log, records, audits


def source_index(args):
    log, records, audits = _leads()
    query = args.get("q", "").casefold().strip()
    if len(query) > 160:
        raise ValueError("Shorten the source query.")
    category = args.get("kind")
    start = max(0, int(args.get("offset", 0)))
    matches = []
    for r in records:
        audit = r.get("module_check", {})
        study = r.get("study")
        if category == "linked":
            if not study:
                continue
        elif category and category not in (r["status"], audit.get("assessment")):
            continue
        if query and not any(query in field.casefold() for field in
                             (r["title"], r["url"], study["title"] if study else "")):
            continue
        matches.append(r)
    return dict(
        items=matches[start : start + 12],
        total=len(matches),
        unique=len(records),
        search_hits=log["unique"],
        studies=len(studies()),
        counts=log["counts"],
        searches=log["queries"],
        audited=len(audits),
        dependencies=sum(bool(r.get("dependencies")) for r in audits),
    )
