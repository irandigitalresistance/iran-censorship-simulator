"""Run REA's documented offline packet tool in a disconnected analysis image."""

import argparse
import json
import selectors
import subprocess
import tempfile
import time
from pathlib import Path

FIELDS = [
    "frame.number", "frame.time_relative", "ip.proto", "dns.flags.response", "dns.flags.rcode",
    "tcp.flags", "tls.handshake.type", "http.response.code",
]


def call_rea(source, packet_limit, view):
    if "," in str(source):
        raise ValueError("Select a local capture path without a comma.")
    display_filter = "dns or tls.handshake or http.response"
    fields = FIELDS
    if view == "loss":
        display_filter = "tcp.analysis.retransmission or tcp.analysis.fast_retransmission"
        fields = ["frame.number", "frame.time_relative", "tcp.analysis.retransmission",
                  "tcp.analysis.fast_retransmission"]
    elif view == "mechanisms":
        display_filter = (
            "dns or tls.handshake or tls.alert_message or tcp.flags.reset == 1 or http.response or "
            "(udp and (udp.port == 443 or udp.port == 8443 or udp.port == 9446))"
        )
        fields = [*FIELDS, "tcp.flags.reset", "tls.alert_message.desc", "udp.srcport", "udp.dstport",
                  "http.location"]
    command = [
        "docker", "run", "--interactive", "--rm", "--network", "none", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--memory", "512m", "--cpus", "1",
        "--mount", f"type=bind,source={source},target=/input/recording,readonly",
        "filtering-rea:6.7.0", "--mcp",
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as process:
        def send(method, params, message_id=None):
            msg = {"jsonrpc": "2.0", "method": method, "params": params}
            if message_id is not None:
                msg["id"] = message_id
            process.stdin.write((json.dumps(msg) + "\n").encode())

        def receive(message_id, seconds):
            deadline = time.monotonic() + seconds
            buffer = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline and selector.select(deadline - time.monotonic()):
                    chunk = process.stdout.read(64 * 1024)
                    if not chunk:
                        break
                    buffer.extend(chunk)
                    if len(buffer) > 12 * 1024 * 1024:
                        raise ValueError("REA output exceeded the local read limit.")
                    while b"\n" in buffer:
                        end = buffer.index(10)
                        value = json.loads(buffer[:end])
                        del buffer[:end + 1]
                        if value.get("id") == message_id:
                            if value.get("error"):
                                raise ValueError(value["error"].get("message", "REA error"))
                            return value["result"]
            raise TimeoutError("REA did not return the expected result.")

        try:
            send("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                "clientInfo": {"name": "filtering-lab-offline", "version": "1.0"}}, 1)
            receive(1, 12)
            send("notifications/initialized", {})
            send("tools/call", {"name": "inspect_packet_capture", "arguments": {
                "path": "/input/recording", "fields": fields,
                "display_filter": display_filter,
                "packet_limit": packet_limit, "match_limit": None,
            }}, 2)
            result = receive(2, 55)
            if result.get("isError"):
                raise ValueError("REA could not inspect this recording: " + str(result.get("content", ""))[:450])
            structured = result.get("structuredContent") or {}
            candidates = [structured, *structured.values()]
            candidates += [json.loads(item["text"]) for item in result.get("content", [])
                           if item.get("type") == "text" and item.get("text", "").lstrip().startswith("{")]
            for value in candidates:
                if isinstance(value, dict) and value.get("evidence_id"):
                    return value
            for value in candidates:
                if isinstance(value, dict):
                    for key in ("evidence", "result"):
                        entry = value.get(key, {})
                        if isinstance(entry, dict) and entry.get("evidence_id"):
                            return entry
            raise ValueError("REA returned a result without a retained evidence record.")
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("capture", type=Path)
    cli.add_argument("report", type=Path)
    cli.add_argument("--packet-limit", type=int, default=4500)
    cli.add_argument("--view", choices=("protocols", "loss", "mechanisms"), default="protocols")
    args = cli.parse_args()
    source = args.capture.resolve(strict=True)
    if not source.is_file() or not 1 <= args.packet_limit <= 15000:
        cli.error("Provide a capture file and a packet limit between 1 and 15000.")
    if source.stat().st_size > 32 * 1024 * 1024:
        cli.error("Select an input file no larger than 32 MiB.")
    evidence = call_rea(source, args.packet_limit, args.view)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=args.report.parent, suffix=".tmp", delete=False) as stream:
        pending = Path(stream.name)
        json.dump(evidence, stream)
        stream.write("\n")
    pending.replace(args.report)
    print(evidence["evidence_id"], args.report)


if __name__ == "__main__":
    main()
