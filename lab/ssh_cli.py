"""Key-only OpenSSH sessions over a local Docker exec stream."""
import concurrent.futures
from pathlib import Path
import re
import subprocess
import sys

from .common import PROJECT
from .host import PROJECT_NAME, docker, ensure_local_docker, find_controller, launcher_lock

PREPARE = """
set -eu
cd /run/lab-ssh
umask 077
if ! test -s host; then
    ssh-keygen -q -t ed25519 -N '' -C lab -f host
fi
cat >authorized_keys.new
chmod 644 authorized_keys.new
mv authorized_keys.new authorized_keys
cat host.pub
"""


def services(port):
    ensure_local_docker()
    controller = find_controller(port)
    if not controller or not PROJECT_NAME.fullmatch(controller["name"]):
        raise ValueError(f"No running lab from this checkout at port {port}.")
    rows = docker("ps", "--filter", "label=com.docker.compose.project=" + controller["name"],
                  "--filter", "label=com.docker.compose.project.working_dir=" + str(PROJECT.parent),
                  "--format", '{{.Label "com.docker.compose.service"}} {{.ID}}',
                  capture=True).stdout.splitlines()
    nodes = {}
    for row in rows:
        match = re.fullmatch(r"([a-z][a-z0-9-]+) ([0-9a-f]{12,64})", row)
        if not match or match[1] in nodes:
            raise ValueError("Check Compose service names and remove duplicate instances.")
        nodes[match[1]] = match[2]
    return controller["name"], nodes


def prepare(node, container, public):
    result = subprocess.run(["docker", "exec", "-i", container, "/bin/sh", "-ec", PREPARE],
                            input=public, text=True, capture_output=True, check=True, timeout=15)
    host = result.stdout.strip()
    if not re.fullmatch(r"ssh-ed25519 [0-9A-Za-z+/=]+ lab", host):
        raise ValueError(f"Unexpected SSH host key for {node}.")
    return f"{node} {host}\n"


def ssh_path(path):
    # Keep personal home paths out of generated OpenSSH files.
    if path.is_relative_to(Path.home()):
        path = Path("~") / path.relative_to(Path.home())
    return path.as_posix().replace("%", "%%").replace('"', '\\"')


def configure(project, nodes, selector):
    directory = PROJECT.parent / "var" / "ssh" / project
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(0o700)
    key = directory / "identity"
    known = directory / f"{selector}.hosts"
    config = directory / f"{selector}.conf"
    with launcher_lock(directory / "prepare.lock"):
        if not key.exists():
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "lab",
                            "-f", str(key)], check=True)
        public = key.with_suffix(".pub").read_text()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [pool.submit(prepare, node, container, public) for node, container in nodes.items()]
            known.write_text("".join(job.result() for job in jobs))
        config.write_text("".join(
            f"Host {node}\n"
            f"  ProxyCommand docker exec -i {container} /usr/sbin/sshd -i -e -f /app/lab/sshd_config\n"
            for node, container in nodes.items()
        ) + f"""Host *
  ProxyCommand false
  User lab
  IdentityFile "{ssh_path(key)}"
  IdentitiesOnly yes
  IdentityAgent none
  UserKnownHostsFile "{ssh_path(known)}"
  GlobalKnownHostsFile /dev/null
  StrictHostKeyChecking yes
  BatchMode yes
""")
    return config


def run(args):
    try:
        if sum((args.list, args.config, bool(args.node))) != 1:
            raise ValueError("Choose a node, --list or --config.")
        project, nodes = services(args.port)
        if args.list:
            print("\n".join(sorted(nodes)))
            return 0
        if args.config:
            print(configure(project, nodes, "all"))
            return 0
        if args.node not in nodes:
            raise ValueError("Choose a running lab node from --list.")
        config = configure(project, {args.node: nodes[args.node]}, args.node)
        return subprocess.call(["ssh", "-F", str(config), args.node, *args.remote_command])
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"SSH unavailable. Check local Docker, the lab image and OpenSSH.\n{exc}", file=sys.stderr)
        return 1
