"""Loopback client for reproducible lab comparisons."""

import hashlib
import http.client
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path


def configure(parser):
    parser.add_argument(
        "action", choices=("preview", "start", "list", "status", "stop", "resume", "export", "series")
    )
    parser.add_argument("run", nargs="?", help="Recording ID")
    parser.add_argument("--port", type=int, default=int(os.environ.get("LAB_PORT", "8090")))
    parser.add_argument("--client", default="client-a-north")
    parser.add_argument("--condition", default="all")
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--seconds", type=int, default=5)
    parser.add_argument("--paths", nargs="+", help="Ordered installed path IDs")
    parser.add_argument("--parallel", type=int, help="Number of paths per simultaneous group")
    parser.add_argument("--batch", type=int, help="Repetitions per batch")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--output", type=Path)


def validate_archive(path):
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise ValueError("Corrupt export")
            for name in ("comparison.json", "events.jsonl"):
                archive.getinfo(name)
            manifest = json.loads(archive.read("manifest.json"))
            for entry in manifest["captures"]:
                with archive.open("captures/" + entry["name"]) as handle:
                    digest = hashlib.sha256()
                    while block := handle.read(65536):
                        digest.update(block)
                    if digest.hexdigest() != entry["sha256"]:
                        raise ValueError("Capture checksum mismatch")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise ValueError("Incomplete recording archive") from exc


def request(port, path, body=None, output=None):
    if not 0 < port < 65536:
        raise ValueError("Invalid port")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        if body is None:
            conn.request("GET", "/api/" + path)
        else:
            conn.request("POST", "/api/" + path, json.dumps(body), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status >= 300:
            raise ValueError(json.load(response).get("error", "Request failed"))
        if output:
            if response.getheader("Content-Type") != "application/zip":
                raise ValueError("Expected a recording ZIP")
            file = output.open("xb")
            try:
                with file:
                    shutil.copyfileobj(response, file)
                validate_archive(output)
            except BaseException:
                output.unlink(missing_ok=True)
                raise
            return {"saved": output.name}
        return json.load(response)
    finally:
        conn.close()


def execute(args):
    action, key, port = args.action, args.run, args.port
    if key and not re.fullmatch("[a-f0-9]{16}", key):
        raise ValueError("Invalid recording ID")
    if action in ("start", "preview"):
        tunnel = {
            k: getattr(args, k)
            for k in ("client", "condition", "trials", "paths", "parallel", "batch")
            if getattr(args, k) is not None
        }
        return request(
            port,
            "runs" if action == "start" else "comparisons/preview",
            dict(seconds=args.seconds, tunnel=tunnel),
        )
    if action == "list":
        return request(port, f"comparisons?offset={args.offset}")
    if action == "status" and not key:
        return request(port, "status")
    if not key:
        raise ValueError("Supply the saved recording ID")
    if action == "series":
        return request(port, f"runs/{key}/series")
    if action == "resume":
        return request(port, "comparisons/resume", dict(run=key))
    if action == "stop":
        state = request(port, "status")["state"]
        if not state.get("tunnel") or state["run"] != key:
            raise ValueError("That comparison is not active")
        return request(port, "action", dict(action="stop", run=key, revision=state["revision"]))
    result = request(port, f"runs/{key}/comparison")
    if action == "export":
        if not args.output:
            raise ValueError("Provide --output for the recording ZIP")
        return request(port, f"runs/{key}/export", output=args.output)
    return result


def main(args):
    try:
        print(json.dumps(execute(args), indent=2))
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0
