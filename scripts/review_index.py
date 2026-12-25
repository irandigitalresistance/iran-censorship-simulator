"""Reconcile bibliographic leads. No automatic claims about compatibility or use."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
TITLE = re.compile(
    r"censor|pluggable transport|refraction network|domain fronting|decoy routing|snowflake|tor bridge|circumvent|blocking.resistan",
    re.I,
)


def index(root, out):
    out.mkdir(parents=True, exist_ok=True)
    logs, leads = [], {}
    projects = json.loads((BASE / "evidence/access-methods/projects.json").read_text())
    pinned = {name.lower() for item in projects for name in [item["project"], *item["aliases"]]}
    for f in sorted(root.glob("*.json")):
        data = json.loads(f.read_text())
        offset = len(logs)
        logs.extend(data["log"])
        for row in data["records"]:
            url = row["url"]
            key = url.lower()
            repo = key.startswith("https://github.com/")
            title = row["title"]
            if repo:
                result = "pinned" if title.lower() in pinned else "repository lead"
            else:
                result = "paper lead" if TITLE.search(title) else "outside title screen"
            record = leads.setdefault(
                key, dict(url=url, title=title, year=row["year"], status=result, searches=[])
            )
            record["searches"].extend(offset + i for i in row["queries"])
            if repo:
                record.update({k: row[k] for k in ("archived", "license", "language", "fork")})
    data = sorted(leads.values(), key=lambda r: r["url"].lower())
    report = dict(
        counts=dict(Counter(r["status"] for r in data)),
        unique=len(data),
        results=sum(r.get("returned", 0) for r in logs),
        queries=logs,
    )
    for name, obj in [("searches", report), ("leads", data)]:
        (out / (name + ".json")).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(report["counts"], report["results"], report["unique"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("var/review"))
    parser.add_argument("--out", type=Path, default=Path("var/review-index"))
    options = parser.parse_args()
    index(options.root, options.out)
