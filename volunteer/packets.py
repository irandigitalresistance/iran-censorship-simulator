"""Read an existing capture locally and export bounded session counts only."""

from pathlib import Path
import ipaddress
import math
import shutil
import subprocess
import sys

MAX_FRAMES = 4500
MAX_INPUT = 32 * 1024 * 1024
FIELDS = (
    "frame.time_epoch", "ip.src", "ip.dst", "ipv6.src", "ipv6.dst", "tcp.srcport", "tcp.dstport",
    "tcp.flags.reset", "tcp.analysis.retransmission", "tcp.analysis.fast_retransmission",
    "tls.handshake.type", "tls.alert_message.desc",
)


def installed_tshark():
    binary = shutil.which("tshark")
    if binary:
        return binary
    bundled = Path("/Applications/Wireshark.app/Contents/MacOS/tshark")
    if sys.platform == "darwin" and bundled.is_file():
        return str(bundled)
    raise ValueError("Install TShark to read a capture. The diagnostic report can still be saved.")


def canonical_address(value):
    try:
        address = ipaddress.ip_address(value.split("%")[0])
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def summarize(filename, flows):
    flows = [row for row in flows if row["finished"] and row["local"]]
    if not flows:
        raise ValueError("This diagnostic session has no recorded connections to match with a capture.")
    path = Path(filename).resolve()
    if not path.is_file() or path.stat().st_size > MAX_INPUT:
        raise ValueError("Choose a saved capture up to 32 MiB.")
    command = [installed_tshark(), "-n", "-r", str(path), "-c", str(MAX_FRAMES + 1), "-T", "fields",
               "-E", "occurrence=f"]
    for field in FIELDS:
        command.extend(("-e", field))
    try:
        result = subprocess.run(command, capture_output=True, timeout=8, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("TShark could not read the selected capture within the local limits.") from exc
    if len(result.stdout) > 8 * 1024 * 1024:
        raise ValueError("TShark returned too much data for a volunteer summary.")
    return counts(result.stdout.decode("utf-8", "replace").splitlines(), flows)


def counts(rows, flows):
    output = dict.fromkeys(("matched_packets", "flows", "tcp_resets", "tcp_retransmissions",
                            "tls_hellos", "tls_alerts"), 0)
    active = [(canonical_address(flow["local"]), canonical_address(flow["peer"]), str(flow["port"]), flow)
              for flow in flows]
    matched, matched_times = set(), []
    for row in rows[:MAX_FRAMES]:
        fields = row.split("\t")
        if len(fields) != len(FIELDS):
            continue
        stamp, ipv4_s, ipv4_d, ipv6_s, ipv6_d, sport, dport, rst, retrans, fast, hello, alert = fields
        try:
            when = float(stamp)
        except ValueError:
            continue
        if not math.isfinite(when):
            continue
        source, destination = canonical_address(ipv6_s or ipv4_s), canonical_address(ipv6_d or ipv4_d)
        if not source or not destination:
            continue
        for index, (local, peer, port, flow) in enumerate(active):
            if (flow["started"] - .10 <= when <= flow["finished"] + .10
                    and ((source, sport, destination, dport) == (local, port, peer, "443")
                         or (destination, dport, source, sport) == (local, port, peer, "443"))):
                matched.add(index)
                matched_times.append(when)
                output["matched_packets"] += 1
                output["tcp_resets"] += rst == "1"
                output["tcp_retransmissions"] += bool(retrans or fast)
                output["tls_hellos"] += hello == "1"
                output["tls_alerts"] += bool(alert)
                break
    if not matched:
        raise ValueError("The capture contains no identifiable packets from this diagnostic session.")
    output.update(frames_analyzed=min(len(rows), MAX_FRAMES), flows=len(matched),
                  span_ms=min(120_000, round(1000 * (max(matched_times) - min(matched_times)))),
                  partial=len(rows) > MAX_FRAMES or len(matched) < len(active))
    return output
