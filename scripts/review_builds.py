"""Check public revision and build metadata only. Never installs or launches projects."""

import argparse
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

FILES = {
    "Go": ["go.mod"],
    "Python": ["pyproject.toml", "requirements.txt", "setup.py"],
    "Rust": ["Cargo.toml"],
    "TypeScript": ["package.json"],
    "C": ["CMakeLists.txt", "configure.ac", "Makefile"],
    "C++": ["CMakeLists.txt", "configure.ac", "Makefile"],
    "Java": ["build.gradle", "build.xml"],
    "Kotlin": ["build.gradle.kts", "build.gradle"],
    "Dart": ["pubspec.yaml"],
    "Shell": ["Dockerfile"],
}
ROOT = Path(__file__).resolve().parents[1] / "evidence" / "access-methods"


def inspect(item):
    project, revision = item["project"], item["revision"]
    if not re.fullmatch(r"[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+", project) or not re.fullmatch(
        "[0-9a-f]{40}", revision
    ):
        raise ValueError("Malformed project revision")
    for filename in [*FILES.get(item["language"], []), "README.md"]:
        url = f"https://raw.githubusercontent.com/{project}/{revision}/{filename}"
        p = subprocess.run(
            ["curl", "-q", "--max-filesize", "524288", "--max-time", "12", "-fsS", url], capture_output=True
        )
        if p.returncode == 0 and p.stdout:
            return dict(
                project=project,
                revision=revision,
                file=filename,
                sha256=sha256(p.stdout).hexdigest(),
                assessment="documentation only" if filename == "README.md" else "build metadata",
            )
    return dict(project=project, revision=revision, assessment="unavailable")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(inspect, json.loads((ROOT / "projects.json").read_text())))
    args.out.write_text(json.dumps(results, indent=2) + "\n")
