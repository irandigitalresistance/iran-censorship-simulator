"""Assemble a Windows x64 preview from an official Python embed ZIP and Qt wheels."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from .build import PACKAGE, sha256
from .profile import load_profile


def unpack_python(archive, target):
    with zipfile.ZipFile(archive) as source:
        files = source.infolist()
        names = {entry.filename for entry in files}
        required = {"python.exe", "pythonw.exe", "python313.dll", "python313.zip", "python313._pth"}
        if not required <= names or len(names) != len(files):
            raise ValueError("Use the official x64 Python 3.13 embeddable ZIP.")
        if any(len(PurePosixPath(entry.filename).parts) != 1 or
               entry.is_dir() or "\\" in entry.filename or ":" in entry.filename or entry.filename in (".", "..")
               for entry in files):
            raise ValueError("Unexpected file path in the Python archive.")
        if sum(entry.file_size for entry in files) > 60 * 1024 * 1024:
            raise ValueError("The Python archive is larger than the expected distribution.")
        source.extractall(target)
    (target / "python313._pth").write_text("python313.zip\n.\npackages\n", encoding="ascii")


def assemble(archive, wheels, profile_path, destination):
    profile = load_profile(profile_path)
    destination.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="filtering-windows-") as temporary:
        work = Path(temporary)
        bundle = work / "Filtering Lab Diagnostics"
        runtime = bundle / "runtime"
        runtime.mkdir(parents=True)
        unpack_python(archive, runtime)
        packages = runtime / "packages"
        subprocess.run([
            sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-index",
            "--find-links", str(wheels), "--only-binary=:all:", "--platform", "win_amd64", "--python-version", "3.13",
            "--implementation", "cp", "--abi", "cp313", "--no-compile", "--target", str(packages),
            "PySide6-Essentials==6.12.1",
        ], check=True)
        collector = packages / "volunteer"
        collector.mkdir()
        for name in ("__init__.py", "__main__.py", "desktop.py", "engine.py", "profile.py", "report.py", "strings.py",
                     "networks.py", "networks.json", "packets.py"):
            shutil.copy2(PACKAGE / name, collector)
        shutil.copy2(profile_path, collector / "profile.json")
        scripts = {
            "Filtering Lab Diagnostics.cmd": '@echo off\r\nstart "" "%~dp0runtime\\pythonw.exe" -m volunteer.desktop\r\n',
            "filtering-diagnostics.cmd": '@echo off\r\n"%~dp0runtime\\python.exe" -m volunteer %*\r\n',
        }
        for name, script in scripts.items():
            (bundle / name).write_bytes(script.encode("ascii"))
        shutil.copy2(PACKAGE / "README.md", bundle / "Volunteer guide.md")
        target = Path(shutil.make_archive(str(destination / "filtering-diagnostics-windows-x64"),
                                          "zip", root_dir=work, base_dir=bundle.name))
    manifest = {"system": "Windows", "architecture": "x64", "runtime_tested": False, "profile": profile.id,
                "online_checks_configured": bool(profile.checks), "submission_email_configured": bool(profile.contact),
                "archives": {target.name: sha256(target)}, "embedded_python_sha256": sha256(archive)}
    (destination / "build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return target


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--python-zip", type=Path, required=True)
    cli.add_argument("--wheels", type=Path, required=True)
    cli.add_argument("--profile", type=Path, default=PACKAGE / "profile.json")
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    print(assemble(args.python_zip, args.wheels, args.profile, args.output))


if __name__ == "__main__":
    main()
