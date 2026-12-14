import argparse
import os
import signal
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Local filtering research lab")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("controller")
    node = sub.add_parser("node")
    node.add_argument("name")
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
    args = parser.parse_args()
    if args.command == "controller":
        from . import controller
        controller.run()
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
