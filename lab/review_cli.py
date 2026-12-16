"""Private operator commands for reviewing volunteer files and local trials."""

import argparse
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys

from volunteer.report import MAX_ZIP_BYTES

from . import host
from .evidence import read_manifest


def configure(parser):
    parser.add_argument("--port", type=int, default=os.environ.get("LAB_PORT", "8090"))
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("status")
    commands.add_parser("captures")
    report = commands.add_parser("report")
    report.add_argument("id")
    ingest = commands.add_parser("import")
    ingest.add_argument("zip", type=Path)
    resolve = commands.add_parser("resolve")
    resolve.add_argument("report")
    resolve.add_argument("provider", help="Catalog ID, unresolved or exclude")
    link = commands.add_parser("link")
    link.add_argument("report", help="Secondary report from the same session")
    link.add_argument("primary", help="Primary report for this session")
    corroborate = commands.add_parser("corroborate")
    corroborate.add_argument("report")
    corroborate.add_argument("case", help="Public provider evidence case ID for the same service and period")
    corroborate.add_argument("--same-test", action="store_true", required=True,
                             help="Confirm that the publication independently measured the same service")
    capture = commands.add_parser("capture")
    capture.add_argument("manifest", type=Path)
    capture.add_argument("--capture", type=Path, required=True, help="Local authorized PCAP used for verification")
    capture.add_argument("--rea-report", type=Path, required=True, help="Local REA analysis used for verification")
    capture.add_argument("--report", help="Optional ID of the report from this session")
    decide = commands.add_parser("decide")
    decide.add_argument("job")
    decide.add_argument("decision", choices=("approve", "reject"))
    rollback = commands.add_parser("rollback")
    rollback.add_argument("preset")
    rollback.add_argument("version", type=int)


def call(port, token, action, body, content_type):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=14)
    try:
        connection.request("POST", f"/api/review/{action}", body,
                           {"Content-Type": content_type, "Authorization": "Bearer " + token})
        response = connection.getresponse()
        value = json.load(response)
        if response.status >= 300:
            raise ValueError(value.get("error", "The controller rejected the operation."))
        return value
    finally:
        connection.close()


def main(args):
    try:
        if not 1 <= args.port <= 65535:
            raise ValueError("Choose a port from 1 to 65535.")
        host.ensure_local_docker()
        controller = host.find_controller(args.port)
        if not controller:
            raise ValueError("Start the updated lab first.")
        token = host.docker("exec", controller["id"], "python", "-m", "lab", "launcher-key",
                            capture=True).stdout.strip()
        action = args.action
        content_type = "application/json"
        if action == "import":
            with args.zip.open("rb") as stream:
                body = stream.read(MAX_ZIP_BYTES + 1)
            if len(body) > MAX_ZIP_BYTES:
                raise ValueError("Choose a volunteer ZIP up to 64 KiB.")
            content_type = "application/zip"
        elif action == "capture":
            record = read_manifest(args.manifest, capture=args.capture, report=args.rea_report)
            body = json.dumps({"manifest": record, "report": args.report})
        else:
            body = json.dumps({key: value for key, value in vars(args).items()
                               if key not in ("port", "command", "action", "same_test")})
        value = call(args.port, token, action, body, content_type)
        print(json.dumps(value, indent=2, ensure_ascii=False))
    except (OSError, ValueError, subprocess.SubprocessError, http.client.HTTPException) as exc:
        print(f"Private review: {exc}", file=sys.stderr)
        return 1
    return 0
