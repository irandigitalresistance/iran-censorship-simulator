"""Build distributable command-line and desktop bundles on the target OS."""

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .profile import load_profile

PACKAGE = Path(__file__).resolve().parent
PROJECT = PACKAGE.parent

ENTRY = {
    "cli": ("filtering-diagnostics", "volunteer.__main__"),
    "desktop": ("Filtering Lab Diagnostics", "volunteer.desktop"),
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build(app, profile, workspace, release):
    name, module = ENTRY[app]
    entry = workspace / f"{app}.py"
    entry.write_text(f"from {module} import main\nraise SystemExit(main())\n", encoding="utf-8")
    arguments = [
        sys.executable, "-m", "PyInstaller", "--onedir", "--name", name,
        "--paths", str(PROJECT), "--specpath", str(workspace),
        "--distpath", str(workspace / "dist"), "--workpath", str(workspace / "work"),
        "--add-data", f"{profile}:volunteer",
        "--add-data", f"{PACKAGE / 'networks.json'}:volunteer",
    ]
    if app == "desktop" and sys.platform in ("darwin", "win32"):
        arguments.append("--windowed")
    subprocess.run([*arguments, str(entry)], check=True, cwd=PROJECT)
    bundle = workspace / "dist" / name
    if app == "desktop" and sys.platform == "darwin":
        bundle = bundle.with_suffix(".app")
    if not bundle.is_dir():
        raise RuntimeError(f"Expected a bundle directory at {bundle.name}")
    # A tar archive retains POSIX executable modes and the Qt framework symlinks.
    # Windows bundles need a ZIP to open in File Explorer.
    extension = "zip" if sys.platform == "win32" else "gztar"
    destination = shutil.make_archive(
        str(release / bundle.name), extension, root_dir=bundle.parent, base_dir=bundle.name,
    )
    local_bundle = release / bundle.name
    shutil.copytree(bundle, local_bundle, symlinks=True)
    return Path(destination)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="A new output directory")
    parser.add_argument("--profile", type=Path, default=PACKAGE / "profile.json", help="An owner reviewed profile file")
    parser.add_argument("--app", choices=("both", *ENTRY), default="both")
    args = parser.parse_args(argv)
    profile = load_profile(args.profile)
    release = args.output.resolve()
    release.mkdir(parents=True, exist_ok=False)
    archives = {}
    with tempfile.TemporaryDirectory(prefix="filtering-volunteer-build-") as temp:
        workspace = Path(temp)
        bundled = workspace / "profile.json"
        shutil.copyfile(args.profile, bundled)
        for kind in ENTRY if args.app == "both" else (args.app,):
            archive = build(kind, bundled, workspace, release)
            archives[archive.name] = sha256(archive)
    manifest = {
        "system": platform.system(), "architecture": platform.machine(),
        "profile": profile.id, "online_checks_configured": bool(profile.checks),
        "submission_email_configured": bool(profile.contact), "archives": archives,
    }
    (release / "build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
