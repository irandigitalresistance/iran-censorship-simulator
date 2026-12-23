"""Local Docker launcher for provider changes requested by the dashboard."""

import argparse
import contextlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from . import compose, topology as t
from .common import PROJECT
from .expansion import REQUEST_ID, load_layout

PROJECT_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}", re.ASCII)


def docker(*arguments, capture=False, check=True, env=None, timeout=60):
    return subprocess.run(["docker", *arguments], check=check, text=True, capture_output=capture,
                          env=env, timeout=timeout)


@contextlib.contextmanager
def launcher_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if not handle.tell():
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ValueError("A local launcher is already handling this project.") from exc
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("A local launcher is already handling this project.") from exc
        yield


def ensure_local_docker():
    endpoint = os.environ.get("DOCKER_HOST")
    if os.environ.get("DOCKER_CONTEXT") or not endpoint:
        endpoint = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}",
                          capture=True).stdout.strip()
    if not endpoint.startswith(("unix://", "npipe://")):
        raise ValueError("Select a local Docker context for the simulator.")


def find_controller(port):
    ids = docker("ps", "--filter", "label=com.docker.compose.service=controller",
                 "--format", "{{.ID}}", capture=True).stdout.split()
    if not ids:
        return None
    for item in json.loads(docker("inspect", *ids, capture=True).stdout):
        ports = item["NetworkSettings"]["Ports"].get("8080/tcp") or ()
        if not any(row["HostIp"] == "127.0.0.1" and row["HostPort"] == str(port) for row in ports):
            continue
        mounts = [row for row in item["Mounts"] if row["Destination"] in ("/data", compose.PRIVATE_DATA)
                  and row["Type"] == "bind"]
        labels = item["Config"]["Labels"]
        if len(mounts) != 1 or labels.get("com.docker.compose.project.working_dir") != str(PROJECT.parent):
            raise ValueError("The controller at that port does not belong to this checkout.")
        binding = mounts[0]["Source"]
        if sys.platform == "darwin" and binding.startswith("/host_mnt/"):
            binding = binding.removeprefix("/host_mnt")
        settings = dict(value.split("=", 1) for value in item["Config"]["Env"])
        return {"id": item["Id"], "name": labels["com.docker.compose.project"], "root": binding,
                "prefix": settings.get("LAB_PREFIX", "10.203"), "image": item["Config"]["Image"],
                "image_id": item["Image"], "quota": settings.get("LAB_RECORDING_MIB", "2048"),
                "rate": settings.get("LAB_RATE_KBIT", "500"),
                "review": settings.get("LAB_FEEDBACK_REVIEW", "0")}
    return None


def use_prefix(prefix):
    if not re.fullmatch(r"10\.(0|[1-9][0-9]{0,2})", prefix) or int(prefix.split(".")[1]) > 255:
        raise ValueError("Use a private 10.x prefix.")
    if prefix != t.PREFIX:
        # The host can attach to a project started with a different private prefix.
        # The container namespaces still get their prefix from the Compose file.
        import importlib
        os.environ["LAB_PREFIX"] = prefix
        importlib.reload(t)


class Launcher:
    def __init__(self, args):
        existing = find_controller(args.port)
        if existing and args.project and args.project != existing["name"]:
            raise ValueError("The port belongs to another Compose project.")
        if existing and args.data_dir and args.data_dir.resolve() != Path(existing["root"]).resolve():
            raise ValueError("The port belongs to a different data directory.")
        self.name = existing["name"] if existing else args.project or "filtering-lab"
        if not PROJECT_NAME.fullmatch(self.name):
            raise ValueError("Choose a valid local Compose project name.")
        self.port = args.port
        self.root = Path(existing["root"] if existing else args.data_dir or
                         os.environ.get("LAB_DATA_DIR", PROJECT.parent / "var" / "lab")).resolve()
        use_prefix(existing["prefix"] if existing else args.prefix or t.PREFIX)
        self.file = self.root / "provider-compose.yaml"
        self.env = {"COMPOSE_PARALLEL_LIMIT": "4"} | os.environ | {
            "LAB_PORT": str(args.port), "LAB_DATA_DIR": str(self.root)}
        self.controller = existing["id"] if existing else ""
        self.active_image = existing["image_id"] if existing else ""
        if existing:
            self.env.update(LAB_IMAGE=existing["image"], LAB_RECORDING_MIB=existing["quota"],
                            LAB_RATE_KBIT=existing["rate"], LAB_FEEDBACK_REVIEW=existing["review"])
        self.token = ""

    def compose(self, *args, **kwargs):
        return docker("compose", "--project-directory", str(PROJECT.parent), "--project-name", self.name,
                      "--file", str(self.file), *args, env=self.env, **kwargs)

    def write(self, roster):
        self.root.mkdir(parents=True, exist_ok=True)
        staging = self.file.with_suffix(".tmp")
        staging.write_text(compose.render(roster), encoding="utf-8")
        staging.replace(self.file)

    def start(self):
        if self.controller:
            self.restore_missing()
            return
        roster, _ = load_layout(self.root)
        self.write(roster)
        self.compose("build", "controller", timeout=600)
        self.compose("up", "--detach", "--no-build", "--pull", "never", timeout=180)
        existing = find_controller(self.port)
        if not existing:
            raise ValueError("The local controller did not publish its dashboard port.")
        self.controller, self.active_image = existing["id"], existing["image_id"]

    def restore_missing(self):
        roster, requests = load_layout(self.root)
        if any(row["status"] in ("provisioning", "staging") or row.get("cleanup_needed")
               for row in requests):
            return
        running = set(docker("ps", "--filter", f"label=com.docker.compose.project={self.name}",
                             "--format", '{{.Label "com.docker.compose.service"}}',
                             capture=True).stdout.split())
        missing = [node for node in roster.nodes if node not in running]
        if not missing:
            return
        status = self.status()
        if "topology_version" not in status or status["state"]["run"] or status.get("review_busy"):
            return
        self.pin_image()
        self.write(roster)
        self.up_nodes(missing)

    def connect(self):
        if not self.controller:
            raise ValueError("Start this lab first.")
        until = time.monotonic() + 15
        while time.monotonic() < until:
            result = docker("exec", self.controller, "python", "-m", "lab", "launcher-key",
                            capture=True, check=False, timeout=8)
            token = result.stdout.strip()
            if result.returncode == 0 and re.fullmatch(r"[a-f0-9]{64}", token):
                self.token = token
                return
            time.sleep(.35)
        raise ValueError("The running controller does not have a launcher key. Start the updated lab.")

    def api(self, operation, payload):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        try:
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"}
            connection.request("POST", f"/api/providers/{operation}", json.dumps(payload), headers)
            response = connection.getresponse()
            body = json.load(response)
            if response.status >= 300:
                raise ValueError(body.get("error", "The controller rejected the request."))
            return body
        finally:
            connection.close()

    def status(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=6)
        try:
            connection.request("GET", "/api/status")
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError("The local controller did not return its status.")
            return json.load(response)
        finally:
            connection.close()

    def container(self, name):
        ids = self.compose("ps", "--quiet", name, capture=True).stdout.split()
        if len(ids) != 1:
            raise ValueError(f"{name} did not start.")
        return ids[0]

    def pin_image(self):
        image_tag = f"filtering-lab-session:{self.name}-{self.active_image.split(':')[-1][:12]}"
        docker("image", "tag", self.active_image, image_tag)
        self.env["LAB_IMAGE"] = image_tag

    def up_nodes(self, services):
        self.compose("up", "--detach", "--no-recreate", "--no-deps", "--no-build",
                     "--pull", "never", *services, timeout=100)
        for service in services:
            image = docker("inspect", "--format", "{{.Image}}", self.container(service), capture=True).stdout.strip()
            if image != self.active_image:
                raise ValueError("The local image changed since startup. Rebuild the lab between experiments.")

    def provision(self, previous, candidate):
        self.pin_image()
        self.write(candidate)
        clients = sorted(candidate.clients.keys() - previous.clients.keys())
        routers = sorted(candidate.routers.keys() - previous.routers.keys())
        if clients or routers:
            self.up_nodes(routers + clients)
        for name in clients:
            client = candidate.clients[name]
            router = f"router-{client.provider}"
            if router in routers:
                continue
            container = self.container(router)
            bridge = f"{self.name}_{name}"
            seen = json.loads(docker("inspect", "--format", "{{json .NetworkSettings.Networks}}",
                                     container, capture=True).stdout)
            if bridge not in seen:
                docker("network", "connect", "--ip", client.gateway, "--gw-priority=-10",
                       "--driver-opt", f"com.docker.network.endpoint.ifname={client.interface}", bridge, container)
            elif seen[bridge]["IPAddress"] != client.gateway:
                raise ValueError("The new lab bridge has a conflicting router address.")

    def cleanup(self, previous, candidate):
        self.write(candidate)
        clients = sorted(candidate.clients.keys() - previous.clients.keys())
        routers = sorted(candidate.routers.keys() - previous.routers.keys())
        if clients or routers:
            self.compose("rm", "--stop", "--force", *clients, *routers, capture=True)
        for name in clients:
            networks = docker("network", "ls", "--filter", f"label=com.docker.compose.project={self.name}",
                              "--filter", f"label=com.docker.compose.network={name}",
                              "--format", "{{.ID}}", capture=True).stdout.split()
            if not networks:
                continue
            network, = networks
            router = f"router-{candidate.clients[name].provider}"
            if router in previous.routers:
                router_ids = self.compose("ps", "--all", "--quiet", router, capture=True).stdout.split()
                for container in router_ids:
                    attached = json.loads(docker("inspect", "--format", "{{json .NetworkSettings.Networks}}",
                                                 container, capture=True).stdout)
                    if attached and f"{self.name}_{name}" in attached:
                        docker("network", "disconnect", network, container, capture=True)
            docker("network", "rm", network, capture=True)
        self.write(previous)

    def process(self, response, *, heartbeat=False):
        request, committed = response["request"], t.Roster(response["roster"])
        if request is None or request["status"] == "queued":
            return False
        key = request["id"]
        candidate = t.Roster(request["candidate"]) if "candidate" in request else None
        if request["status"] == "provisioning":
            try:
                self.provision(committed, candidate)
            except (subprocess.SubprocessError, OSError, ValueError):
                self.api("failed", {"id": key, "reason": "docker"})
            else:
                self.api("provisioned", {"id": key})
        if candidate:
            until = time.monotonic() + 100
            while time.monotonic() < until:
                if heartbeat:
                    self.api("heartbeat", {})
                checked = self.api("poll", {"id": key})
                request = checked["request"]
                if request["status"] == "failed":
                    if request.get("cleanup_needed"):
                        self.cleanup(t.Roster(checked["roster"]), candidate)
                        self.api("cleaned", {"id": key})
                    break
                if request["status"] == "complete":
                    self.write(t.Roster(checked["roster"]))
                    break
                time.sleep(.35)
            else:
                raise ValueError("The addition is still being checked. Retry the same request to reconcile it.")
        print(f"Provider request {key} {request['status']}. {request.get('detail', '')}".strip(), flush=True)
        return request

    def serve(self, key=None):
        self.connect()
        if key:
            printed_wait = False
            while True:
                if request := self.process(self.api("poll", {"id": key})):
                    if request["status"] != "complete":
                        raise ValueError(request.get("detail", "This request was cancelled."))
                    return
                if not printed_wait:
                    print("Waiting for the current experiment to finish.", flush=True)
                    printed_wait = True
                time.sleep(.8)
        print(f"Provider controls active at http://127.0.0.1:{self.port}/#live", flush=True)
        while True:
            try:
                self.process(self.api("poll", {}), heartbeat=True)
            except (OSError, subprocess.SubprocessError, http.client.HTTPException):
                # If a response was lost, replaying the same request reconciles Docker state.
                time.sleep(1)
            time.sleep(.65)

    def stop(self):
        roster, requests = load_layout(self.root)
        if self.controller:
            status = self.status()
            if status["state"]["run"] or status.get("review_busy"):
                raise ValueError("Finish the active experiment before stopping the lab.")
        pending = next((row for row in reversed(requests) if row["status"] in ("provisioning", "staging")), None)
        self.write(t.Roster(pending["candidate"]) if pending else roster)
        self.compose("down")


def configure(parser):
    parser.add_argument("action", choices=("start", "apply", "add", "stop"))
    parser.add_argument("request", nargs="?")
    parser.add_argument("--port", type=int, default=os.environ.get("LAB_PORT", "8090"))
    parser.add_argument("--project")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--prefix")
    parser.add_argument("--location", action="append", default=[], help="Region or province code for add")
    parser.add_argument("--replace", help="Replace a provider slot between recordings")
    parser.add_argument("--next", action="store_true", help="Apply before the next experiment")
    parser.add_argument("--skip", action="append", default=[], help="Exclude an active method from the new clients")
    parser.add_argument("--preview", action="store_true", help="Print requirements without queuing an addition")


def main(args):
    try:
        if not 1 <= args.port <= 65535:
            raise ValueError("Choose a port from 1 to 65535.")
        if args.action == "apply":
            if not args.request or not REQUEST_ID.fullmatch(args.request):
                raise ValueError("Provide the request ID shown in the dashboard.")
        elif args.action == "add":
            if not args.request:
                raise ValueError("Provide a catalog ID, such as rightel, and at least one location.")
        elif args.request:
            raise ValueError("A request ID is only used with apply.")
        ensure_local_docker()
        launcher = Launcher(args)
        with launcher_lock(launcher.root / ".launcher.lock"):
            if args.action == "stop":
                launcher.stop()
            else:
                if args.action == "start":
                    launcher.start()
                if args.action == "add":
                    launcher.connect()
                    selection = {"provider": args.request, "locations": args.location,
                                 "timing": "next" if args.next or args.replace else "now", "skip": args.skip}
                    if args.replace:
                        selection["replace"] = args.replace
                    plan = launcher.api("preview", selection)
                    print(json.dumps(plan, indent=2), flush=True)
                    if args.preview:
                        return 0
                    request = launcher.api("request", selection | {"version": plan["version"]})
                    launcher.serve(request["id"])
                else:
                    launcher.serve(args.request)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, subprocess.SubprocessError, http.client.HTTPException) as exc:
        print(f"Local provider launcher: {exc}", file=sys.stderr)
        return 1
    return 0
