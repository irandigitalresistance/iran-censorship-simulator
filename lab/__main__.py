import argparse
import os
import signal
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Local filtering research lab")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("controller")
    node = sub.add_parser("node")
    node.add_argument("name")
    ssh = sub.add_parser("ssh", help="Open a local OpenSSH session to a running lab node")
    ssh.add_argument("--port", type=int, default=os.environ.get("LAB_PORT", "8090"))
    ssh.add_argument("--list", action="store_true", help="Show running nodes")
    ssh.add_argument("--config", action="store_true", help="Prepare and print an SSH config for all nodes")
    ssh.add_argument("node", nargs="?")
    ssh.add_argument("remote_command", nargs=argparse.REMAINDER)
    verify = sub.add_parser("verify")
    verify.add_argument("name")
    evidence = sub.add_parser("evidence")
    evidence.add_argument("manifest")
    evidence.add_argument("--root", default="var/lab")
    evidence.add_argument("--capture")
    evidence.add_argument("--rea-report")
    feedback = sub.add_parser("feedback", help="Record and save a feedback ZIP from the running local lab")
    feedback.add_argument("--port", type=int, default=os.environ.get("LAB_PORT", "8090"), help="Dashboard loopback port")
    feedback.add_argument("--output", type=Path, help="Save to this new ZIP file")
    launcher = sub.add_parser("providers", help="Run the local provider launcher")
    review = sub.add_parser("review", help="Review volunteer reports and authorized captures privately")
    sub.add_parser("launcher-key", help=argparse.SUPPRESS)
    # Keep host-only dependencies out of the small data-plane containers.
    selected = sys.argv[1:2]
    compare = sub.add_parser("compare", help="Preview and manage isolated lab comparisons")
    extension = sub.add_parser("extensions", help="Check reviewed research extensions")
    extension.add_argument("action", choices=("check","list","run","simulate"))
    extension.add_argument("name", nargs="?")
    extension.add_argument("--states", nargs="+", choices=("unknown","yes","no"), default=[])
    extension.add_argument("--image",default=os.environ.get("LAB_IMAGE","filtering-lab:local"))
    if selected == ["compare"]:
        from . import compare_cli
        compare_cli.configure(compare)
    elif selected == ["providers"]:
        from . import host
        host.configure(launcher)
    elif selected == ["review"]:
        from . import review_cli
        review_cli.configure(review)
    args = parser.parse_args()
    if args.command == "compare":
        raise SystemExit(compare_cli.main(args))
    if args.command == "extensions":
        from . import extensions
        try:
            raise SystemExit(extensions.command(args))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.command == "controller":
        from . import controller
        controller.run()
    elif args.command == "ssh":
        from . import ssh_cli
        raise SystemExit(ssh_cli.run(args))
    elif args.command == "providers":
        raise SystemExit(host.main(args))
    elif args.command == "review":
        raise SystemExit(review_cli.main(args))
    elif args.command == "launcher-key":
        from .common import ROOT
        print((ROOT / ".launcher-key").read_text().strip())
    elif args.command == "node":
        from .agent import Agent
        agent = Agent(args.name)
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: setattr(agent, "alive", False))
        agent.start()
    elif args.command == "verify":
        from .verify import run
        run(args.name)
    elif args.command == "feedback":
        from .diagnostics import run
        if not 1 <= args.port <= 65535:
            feedback.error("choose a port from 1 to 65535")
        raise SystemExit(run(args.port, args.output))
    else:
        from .evidence import import_manifest
        print(import_manifest(args.manifest, args.root, capture=args.capture, report=args.rea_report))


if __name__ == "__main__":
    main()
