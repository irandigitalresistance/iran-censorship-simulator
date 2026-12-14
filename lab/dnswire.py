"""Small DNS codec for the synthetic, authoritative lab names."""

import socket
import struct

HEADER = struct.Struct("!HHHHHH")
ADDRESS = struct.Struct("!HHIH")


def question(message):
    if len(message) < HEADER.size:
        raise ValueError("Short DNS header")
    identifier, flags, qd, answers, _, _ = HEADER.unpack_from(message)
    if qd != 1:
        raise ValueError("One lab question is required")
    labels = []
    pos = HEADER.size
    while pos < len(message):
        length = message[pos]
        pos += 1
        if length == 0:
            break
        if length > 63 or pos + length > len(message):
            raise ValueError("Invalid lab name")
        labels.append(message[pos:pos + length].decode("ascii").lower())
        pos += length
    qtype, qclass = struct.unpack_from("!HH", message, pos)
    return identifier, flags, answers, ".".join(labels), qtype, qclass, pos + 4


def query(name, identifier):
    labels = b"".join(bytes([len(label)]) + label.encode("ascii") for label in name.split("."))
    return HEADER.pack(identifier, 0x0100, 1, 0, 0, 0) + labels + b"\x00\x00\x01\x00\x01"


def answer(message, address, rcode=None):
    identifier, flags, _, _, kind, qclass, stop = question(message)
    exists = bool(address)
    code = (0 if exists else 3) if rcode is None else rcode
    has_address = exists and kind == 1 and qclass == 1 and code == 0
    response = HEADER.pack(identifier, 0x8400 | (flags & 0x0100) | code,
                           1, int(has_address), 0, 0) + message[HEADER.size:stop]
    if has_address:
        response += b"\xc0\x0c" + ADDRESS.pack(1, 1, 1, 4) + socket.inet_aton(address)
    return response


def response_address(message, expected_name, query_id):
    identifier, flags, count, name, _, _, end = question(message)
    if name != expected_name or identifier != query_id or not (flags & 0x8000):
        raise ValueError("Unexpected DNS response")
    code = flags & 15
    if code or not count:
        return "", "NXDOMAIN" if code == 3 else f"DNS rcode {code}"
    end += 2
    kind, qclass, _, size = ADDRESS.unpack_from(message, end)
    start = end + ADDRESS.size
    if kind != 1 or qclass != 1 or size != 4 or len(message) < start + size:
        raise ValueError("Invalid lab A record")
    return socket.inet_ntoa(message[start:start + size]), "NOERROR"
