"""Write original lab frames to ordered PCAP files and index representative observations."""

import hashlib
import re
import socket
import struct
import time
from collections import Counter
from contextlib import closing

from . import dnswire, topology as t
from .fixtures import connect_id

CHUNK_BYTES = 8 * 1024 * 1024
MAGIC = {
    b"\xd4\xc3\xb2\xa1": ("<", 1_000_000), b"\xa1\xb2\xc3\xd4": (">", 1_000_000),
    b"\x4d\x3c\xb2\xa1": ("<", 1_000_000_000), b"\xa1\xb2\x3c\x4d": (">", 1_000_000_000),
}
METHOD = re.compile(rb"^(GET|HEAD|POST) (/[^ ]{1,100}) HTTP/1\.[01]\r\n")
HOST = re.compile(rb"\r\nHost: ([a-z.]{1,40})\r\n", re.I)
LAB_NAMES = set(t.SITE_NAMES.values())


def visible_server_name(data):
    """Decode a complete ClientHello's local name when it fits in one packet."""
    try:
        limit = 5 + int.from_bytes(data[3:5], "big")
        if limit > len(data) or data[5] != 1:
            return ""
        data = data[:limit]
        pos = 43
        pos += 1 + data[pos]
        pos += 2 + int.from_bytes(data[pos:pos + 2], "big")
        pos += 1 + data[pos]
        end = pos + 2 + int.from_bytes(data[pos:pos + 2], "big")
        pos += 2
        if end > limit:
            return ""
        while pos + 4 <= end:
            kind, size = struct.unpack_from("!HH", data, pos)
            pos += 4
            if pos + size > end:
                return ""
            if kind == 0 and size >= 5 and data[pos + 2] == 0:
                length = int.from_bytes(data[pos + 3:pos + 5], "big")
                name = data[pos + 5:pos + 5 + length].decode("ascii")
                return name if length <= size - 5 and name in LAB_NAMES else ""
            pos += size
    except (IndexError, UnicodeError, struct.error):
        return ""
    return ""


def packet_metadata(frame, link_type, interfaces):
    try:
        if link_type == 276:
            protocol, _, index = struct.unpack_from("!HHI", frame)
            interface = interfaces.get(str(index), str(index))
            direction = "egress" if frame[10] == 4 else "ingress"
            offset = 20
        elif link_type == 1:
            protocol, = struct.unpack_from("!H", frame, 12)
            interface, direction, offset = "data", "", 14
        else:
            return {"protocol": "other"}
        fields = {"interface": interface, "direction": direction}
        if protocol != 0x0800:
            return fields | {"protocol": "ARP" if protocol == 0x0806 else "other"}
        ihl = (frame[offset] & 15) * 4
        size = struct.unpack_from("!H", frame, offset + 2)[0]
        ip_proto = frame[offset + 9]
        src = socket.inet_ntoa(frame[offset + 12:offset + 16])
        dst = socket.inet_ntoa(frame[offset + 16:offset + 20])
        payload = frame[offset + ihl:offset + size]
        fields.update(src=src, dst=dst)
        if struct.unpack_from("!H", frame, offset + 6)[0] & 0x1FFF:
            return fields | {"protocol": "IPv4", "stage": "IP fragment"}
        if ip_proto == 1:
            return fields | {"protocol": "ICMP", "stage": f"ICMP type {payload[0]}"}
        if ip_proto not in (6, 17):
            return fields | {"protocol": "IPv4"}
        source_port, dest_port = struct.unpack_from("!HH", payload)
        client = t.BY_IP.get(src) or t.BY_IP.get(dst)
        relayed = (ip_proto == 6 and {src, dst} == {t.SITE_IPS["allowed"], t.SITE_IPS["restricted"]}
                   and 80 in (source_port, dest_port))
        if not client and not relayed:
            return fields | {"protocol": "TCP" if ip_proto == 6 else "UDP"}
        initiator = client.ip if client else t.SITE_IPS["allowed"]
        if initiator == src:
            flow = connect_id(src, source_port, dst, dest_port)
            remote = dst
        else:
            flow = connect_id(dst, dest_port, src, source_port)
            remote = src
        site = next((site for site, address in t.SITE_IPS.items() if address == remote), "")
        fields.update(flow=flow, site=site, source_port=source_port,
                      destination_port=dest_port, from_client=bool(client and client.ip == src))
        if client:
            fields["client"] = client.name
        else:
            fields["relayed"] = True
        transport = payload[8:] if ip_proto == 17 else payload[(payload[12] >> 4) * 4:]
        if 53 in (source_port, dest_port) and (ip_proto == 17 or len(transport) > 14):
            _, flags, _, name, _, _, _ = dnswire.question(transport if ip_proto == 17 else transport[2:])
            suffix = name.split(".")
            return fields | {"protocol": "DNS", "qname": name, "site": suffix[-2] if len(suffix) > 1 else "",
                             "transport": "UDP" if ip_proto == 17 else "TCP",
                             "stage": "DNS reply" if flags & 0x8000 else "DNS query", "rcode": flags & 15}
        if ip_proto == 17:
            port = dest_port if client.ip == src else source_port
            model = {t.UDP_PORT: "QUIC illustration", t.IPV6_MODEL_PORT: "IPv6 illustration"}.get(port)
            return fields | {"protocol": "UDP", "stage": "UDP request" if client.ip == src else "UDP reply",
                             "payload_bytes": len(transport), "model": model}
        sequence, = struct.unpack_from("!I", payload, 4)
        flags = payload[13]
        data = transport
        fields.update(protocol="TCP", sequence=sequence, payload_bytes=len(data))
        if flags & 2:
            return fields | {"stage": "SYN–ACK" if flags & 16 else "SYN"}
        if flags & 4:
            return fields | {"stage": "Reset"}
        if flags & 1:
            return fields | {"stage": "FIN"}
        if {443, t.DOT_PORT, t.TUNNELS["vless"][1], t.TUNNELS["trojan"][1]}.intersection(
                (source_port, dest_port)) and len(data) >= 6 and data[1] == 3:
            if data[0] == 22:
                stage = {1: "ClientHello", 2: "ServerHello"}.get(data[5], "TLS handshake record")
                name = visible_server_name(data) if stage == "ClientHello" else ""
                return fields | {"protocol": "TLS", "stage": stage, **({"field": name, "sni": name} if name else {})}
            if data[0] in (20, 21, 23):
                return fields | {"protocol": "TLS",
                                 "stage": "Encrypted record" if data[0] == 23 else "TLS control record"}
        if {80, 8081}.intersection((source_port, dest_port)):
            match = METHOD.match(data)
            if match:
                host = HOST.search(data)
                return fields | {"protocol": "HTTP", "stage": "HTTP request",
                                 "field": match[1].decode() + " " + (host[1].decode() if host else ""),
                                 "request": match[2].decode("ascii", "replace").rsplit("/", 1)[-1]}
            if data.startswith(b"HTTP/1.") and len(data) >= 12:
                return fields | {"protocol": "HTTP", "stage": "HTTP status",
                                 "field": data[9:12].decode("ascii", "replace")}
        return fields
    except (ValueError, IndexError, UnicodeError, struct.error, OSError):
        return {"protocol": "unparsed"}


def sample_stage(node, fields):
    stage = fields.get("stage")
    if not stage or not fields.get("flow"):
        return False
    if node == "domestic-dns":
        return stage in ("DNS query", "DNS reply")
    if node == "gateway":
        if stage in ("SYN", "UDP request"):
            return fields.get("interface") == "transit" or fields.get("direction") == "egress"
        if stage in ("HTTP request", "ClientHello"):
            return fields.get("direction") == "egress"
        return stage in ("Reset", "UDP reply", "HTTP status", "ServerHello") and fields.get("interface") == "transit"
    if node in t.CLIENTS:
        return stage in ("SYN", "UDP request", "UDP reply")
    return stage in ("HTTP request", "ClientHello", "UDP request", "UDP reply")


class Recording:
    def __init__(self, store, run, node, interfaces, staging=""):
        self.store, self.run, self.node, self.interfaces = store, run, node, interfaces
        self.staging = staging
        self.directory = store.directory(run) / "captures"
        self.directory.mkdir(exist_ok=True)
        self.file = None
        self.number = 0
        self.digest = None
        self.link_type = 0
        self.counts = Counter()
        self.wire_bytes = Counter()
        self.samples = []
        self.sample_keys = set()
        self.first = 0
        self.last = 0
        self.frames = 0
        self.total_frames = 0
        self.size = 0
        self.budget = 0
        self.on_packet = None
        self.packet_label = None
        self.flushed_at = time.monotonic()

    def open(self, header):
        self.number += 1
        prefix = f"{self.node}-{self.staging}" if self.staging else self.node
        self.label = f"{prefix}-{self.number:04d}.pcap"
        self.file = (self.directory / self.label).open("xb")
        self.digest = hashlib.sha256()
        self.first = self.last = self.size = self.frames = 0
        self.write(header)

    def write(self, data):
        if self.budget < len(data):
            block = max(64 * 1024, len(data))
            self.store.reserve_capture(block)
            self.budget += block
        self.file.write(data)
        self.digest.update(data)
        self.size += len(data)
        self.budget -= len(data)

    def close_chunk(self):
        if self.file is None:
            return
        with closing(self.file):
            self.file.flush()
        self.file = None
        self.store.capture_file(self.run, {
            "name": self.label, "node": self.node, "bytes": self.size, "frames": self.frames,
            "first_ms": self.first, "last_ms": self.last, "sha256": self.digest.hexdigest(),
            "interfaces": self.interfaces, "link_type": self.link_type,
        })

    def flush(self):
        self.store.packet_batch(self.run, self.node, self.counts, self.wire_bytes, self.samples)
        self.counts.clear()
        self.wire_bytes.clear()
        self.samples.clear()
        self.flushed_at = time.monotonic()

    def record(self, stream):
        header = stream.read(24)
        if not header:
            raise ValueError("Recorder sent no PCAP header")
        if len(header) != 24 or header[:4] not in MAGIC:
            raise ValueError("Unsupported PCAP header")
        endian, divisor = MAGIC[header[:4]]
        self.link_type = struct.unpack_from(endian + "I", header, 20)[0] & 0xFFFF
        layout = struct.Struct(endian + "IIII")
        try:
            self.open(header)
            while raw := stream.read(16):
                if len(raw) != 16:
                    raise ValueError("Recorder stopped inside a frame header")
                sec, part, length, wire = layout.unpack(raw)
                if not 0 < length <= 262144 or wire < length:
                    raise ValueError("Invalid captured frame size")
                frame = stream.read(length)
                if length != len(frame):
                    raise ValueError("Recorder stopped mid-frame")
                if self.size + length + 16 > CHUNK_BYTES and self.frames:
                    self.close_chunk()
                    self.open(header)
                self.write(raw + frame)
                stamp = sec * 1000 + part * 1000 // divisor
                if not self.frames:
                    self.first = stamp
                self.last = stamp
                self.frames += 1
                self.total_frames += 1
                fields = packet_metadata(frame, self.link_type, self.interfaces)
                proto = fields["protocol"]
                self.counts[proto] += 1
                self.wire_bytes[proto] += wire
                flow, stage = fields.get("flow"), fields.get("stage")
                if sample_stage(self.node, fields):
                    key = (flow, stage, fields.get("interface"), fields.get("direction"),
                           fields.get("from_client"))
                    if key not in self.sample_keys:
                        self.sample_keys.add(key)
                        sample = fields | {
                            "time_ms": stamp, "node": self.node, "file": self.label,
                            "frame": self.frames, "wire_bytes": wire, "captured_bytes": length,
                        }
                        if self.packet_label:
                            sample.update(self.packet_label(sample))
                        self.samples.append(sample)
                        if self.on_packet and self.node == "gateway" and stage in ("SYN", "UDP request"):
                            decision = self.on_packet(sample)
                            if decision:
                                self.samples.append(decision)
                        if len(self.sample_keys) >= 20000:
                            self.sample_keys.clear()
                if self.total_frames % 192 == 0 or time.monotonic() - self.flushed_at >= .38:
                    self.flush()
        finally:
            self.close_chunk()
            self.flush()
            if self.budget:
                self.store.release_capture(self.budget)
                self.budget = 0
