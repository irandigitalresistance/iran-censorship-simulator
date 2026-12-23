"""Read the curated historical record. No network access or live lab state."""
import calendar
import csv
import re
from datetime import date
from functools import lru_cache

from .common import PROJECT

ROOT = PROJECT.parent / "evidence" / "access-methods"
FAMILIES = ("dns", "transport", "proxies", "tunnels", "relay-networks", "delivery")
CONDITIONS = {
    "dns": "DNS interference", "curfew": "Mobile curfew", "shutdown": "International shutdown",
    "recovery": "Partial recovery", "before": "Before disruption", "after": "After curfew",
    "selective": "Selective restrictions", "transport": "Transport disruption",
    "messaging": "Messaging restrictions", "protests": "Protest restrictions",
    "performance": "Transfer performance", "comparison": "Comparison period", "unknown": "Policy unknown",
}
# Period context describes the sample date, never the cause of an individual failure.
PERIODS = {
    "2017-01-01": "selective", "2022-09-16": "before protests", "2022-09-24": "curfew dns protests",
    "2022-10-05": "transport protests", "2023-02-01": "comparison", "2024-10-09": "comparison unknown",
    "2025-02-14": "comparison unknown", "2025-06-10": "before", "2025-06-18": "shutdown",
    "2025-06-19": "shutdown", "2025-06-21": "recovery", "2025-06-25": "recovery",
    "2026-01-07": "before transport", "2026-01-12": "shutdown", "2026-01-29": "recovery",
    "2026-02-20": "comparison", "2026-03-20": "shutdown", "2026-05-27": "recovery",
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


def catalog():
    """Join the six concept tables to the numbered Iran review by exact name."""
    concepts = {}
    for family in FAMILIES:
        lines = (ROOT / (family + ".md")).read_text(encoding="utf-8").splitlines()
        for line in lines:
            if line.startswith("| ") and not line.startswith(("| Existing method", "| ---")):
                name, concept, limits, _ = cells(line)
                concepts[name] = (lines[0].removeprefix("# "), concept, limits)
    methods = {}
    for line in (ROOT / "iran-results.md").read_text(encoding="utf-8").splitlines():
        if re.match(r"^\| \d+ \| ", line):
            key, name, grade, scope, note, links = cells(line)
            family, concept, limits = concepts.pop(name)
            methods[key] = dict(id=key, name=name, family=family, concept=concept, limits=limits,
                                grade=grade.strip("*"), scope=scope, note=note,
                                sources=LINK.findall(links), results=[])
    if concepts or list(methods) != [str(i) for i in range(1, 55)]:
        raise ValueError("Access method tables do not agree.")
    return methods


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
        windows.setdefault(key, []).append(dict(
            time=row["start_utc_inclusive"] + "–" + row["end_utc_exclusive"],
            context=context, conditions=WINDOWS[context].split(), **counts(row)))
    for row in records("iran-provider-results.csv"):
        key, start, asn = row["method_id"], row["period_start_utc"], row["asn"]
        method = methods[key]
        if method["name"] != row["method"]:
            raise ValueError("Access sample belongs to a different method.")
        providers[asn] = dict(name=row["network_label"], country=row["registration_cc"])
        parts = windows.pop((key, start, asn), [])
        result = counts(row)
        if parts and any(sum(part[k] for part in parts) != result[k] for k in ("yes", "total")):
            raise ValueError("Event windows do not match the daily evidence.")
        method["criterion"] = row["positive_criterion"]
        method["test"] = row["ooni_test"]
        method["results"].append(dict(
            start=start, end=row["period_end_utc"], providers=[asn], evidence="Measured",
            conditions=PERIODS.get(start, "unknown").split(), context=row["period_context"],
            variant="" if row["variant"] == "Unspecified" else row["variant"],
            windows=parts, **result))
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
        links = [method["sources"][int(key) - 1] if key.isdigit() else sources[key]
                 for key in row["sources"].split()]
        method["results"].append(dict(
            start=interval(start), end=interval(end, True), period=start if start == end else start + " – " + end,
            providers=networks, evidence=row["evidence"], conditions=tags, outcome=row["outcome"],
            note=row["observation"], sources=links or method["sources"]))

    # Transport estimates are national and cannot fill a provider's missing test.
    notes = (ROOT / "iran-samples.md").read_text(encoding="utf-8")
    for line in notes.split("## Bridge usage estimates\n", 1)[1].splitlines():
        if line.startswith("| 20"):
            day, *values = cells(line)
            for key, value in zip(("40", "41", "42", "43"), values):
                methods[key]["results"].append(dict(
                    start=day, end=day, providers=["national"], conditions=PERIODS[day].split(),
                    evidence="Telemetry", outcome="indirect", sources=[sources["tor"]],
                    note=f"Tor Metrics estimated {value} daily clients for this transport. "
                         "The estimate has no test denominator or confirmation of a completed page."))


@lru_cache(maxsize=1)
def research():
    methods = catalog()
    providers = {key: {"name": name} for key, name in (
        ("national", "National data"), ("unknown", "Unspecified provider"),
        ("local", "Local or offline"), ("starlink", "Starlink"))}
    samples = (ROOT / "iran-samples.md").read_text(encoding="utf-8")
    links = dict(LINK.findall(samples))

    def source(name):
        return (name, links[name])

    sources = {"ooni": source("OONI public archive"), "tor": source("Tor Metrics Iran series"),
               "dns": methods["1"]["sources"][0], "web": source("2017 Web Connectivity aggregate")}
    add_samples(methods, providers)
    add_observations(methods, providers, sources)
    for method in methods.values():
        if not method["results"]:
            if method["grade"] != "Unverified":
                raise ValueError("Missing access method observation.")
            method["results"].append(dict(start="", end="", providers=["local" if method["id"] == "53" else "unknown"],
                                          evidence="Unverified", outcome="unverified", conditions=["unknown"],
                                          note=method["note"], sources=method["sources"]))
        method["results"].sort(key=lambda row: row["start"], reverse=True)
    return dict(methods=list(methods.values()), providers=providers, conditions=CONDITIONS, sources=sources)
