"""Look for declared engine dependencies in Go panel search results. Metadata only."""

import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

from review_index import BASE

PATTERNS = ("github.com/xtls/xray-core", "github.com/v2fly/v2ray-core", "github.com/sagernet/sing-box")


def inspect(project):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", project, re.ASCII):
        raise ValueError("Invalid project name")
    report = {"project": project, "assessment": "unavailable"}
    try:
        # Remote refs only. No local credentials, submodules, build or checkout.
        proc = subprocess.run(
            [
                "git",
                "-c",
                "credential.helper=",
                "ls-remote",
                "https://github.com/" + project + ".git",
                "HEAD",
            ],
            env={
                "PATH": os.environ["PATH"],
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0",
            },
            timeout=15,
            capture_output=True,
        )
        if proc.returncode or not re.fullmatch(rb"[0-9a-f]{40}\s+HEAD\s*", proc.stdout):
            return report
        report["revision"] = rev = proc.stdout.split()[0].decode()
        url = f"https://raw.githubusercontent.com/{project}/{rev}/go.mod"
        meta = subprocess.run(
            ["curl", "-q", "--max-filesize", "262144", "--max-time", "12", "-fsS", url], capture_output=True
        )
        if meta.returncode:
            report["assessment"] = "root manifest unavailable"
            return report
        text = meta.stdout.decode(errors="replace")
        report.update(sha256=sha256(meta.stdout).hexdigest(), dependencies=[])
        for line in text.splitlines():
            match = re.fullmatch(r"\s*(?:require\s+)?([\w./-]+)\s+(v[\w.+-]+)\s*(// indirect)?\s*", line)
            if match and any(match[1].lower() == k or match[1].lower().startswith(k + "/") for k in PATTERNS):
                report["dependencies"].append(
                    dict(module=match[1], version=match[2], indirect=bool(match[3]))
                )
        report["assessment"] = "declared dependency" if report["dependencies"] else "no matching declaration"
        return report
    except subprocess.TimeoutExpired:
        return report
    finally:
        time.sleep(1)


if __name__ == "__main__":
    root = BASE / "evidence/review"
    queries = json.loads((root / "searches.json").read_text())["queries"]
    leads = json.loads((root / "leads.json").read_text())
    selected = {
        r["title"]
        for r in leads
        if r.get("language") == "Go"
        and any(re.search("xray|panel|3x-ui", queries[i]["query"], re.I) for i in r["searches"])
    }
    selected.update(
        r["project"]
        for r in json.loads((BASE / "evidence/access-methods/projects.json").read_text())
        if r["role"] == "Management panel" and r["language"] == "Go"
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(inspect, sorted(selected)))
    (root / "modules.json").write_text(json.dumps(results, indent=2) + "\n")
    print(len(results), sum(r["assessment"] == "declared dependency" for r in results))
