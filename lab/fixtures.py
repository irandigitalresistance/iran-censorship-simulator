"""The lab's captive resolver and three synthetic web fixtures."""

import http.server
import socket
import socketserver
import ssl
import struct
import threading
import time

from . import dnswire, topology as t
from .common import CONTROL
from .scenarios import matching

DNS_RULES = ("dns", "dns-wrong", "dns-silence", "dns-refused", "dns-redirect")
HTTP_RULES = ("http", "http-redirect", "http-path")


def match_source(state, source, site, *methods):
    client = t.BY_IP.get(source)
    return matching(state, client.name, *methods, site=site) if client else None


def connect_id(source, port, destination, destination_port):
    return f"{source}:{port}>{destination}:{destination_port}"


def read_exact(stream, size):
    result = stream.read(size)
    if len(result) != size:
        raise EOFError("Short read")
    return result


def dns_site(name):
    labels = name.split(".")
    return labels[-2] if len(labels) in (2, 3) and labels[-1] == "test" else ""


def normal_dns(data):
    name = dnswire.question(data)[3]
    return dnswire.answer(data, t.SITE_IPS.get(dns_site(name)))


def start_dns(agent):
    def respond(message, peer, transport):
        try:
            _, _, _, name, kind, _, _ = dnswire.question(message)
        except (ValueError, struct.error):
            return b""
        labels = name.split(".")
        site = dns_site(name)
        state = agent.state
        rule = match_source(state, peer[0], site, *DNS_RULES)
        if rule is None and transport == "TCP":
            rule = match_source(state, peer[0], site, "dns-tcp")
        rule_id = rule["id"] if rule else ""
        code, address, result = None, t.SITE_IPS.get(site), ""
        if rule_id == "dns":
            address, result = None, "NXDOMAIN"
        elif rule_id == "dns-wrong":
            address = t.SITE_IPS["allowed" if site == "restricted" else "restricted"]
            result = "Unexpected address"
        elif rule_id == "dns-refused":
            code, address, result = 5, None, "REFUSED"
        elif rule_id in ("dns-silence", "dns-tcp"):
            result = "No reply sent"
        elif rule_id == "dns-redirect":
            address, result = t.SITE_IPS["domestic"], "Redirected to the lab notice"
        if state.get("run") and peer[0] in t.BY_IP:
            agent.emit("decision" if rule else "dns", state=state, source=peer[0],
                       site=site, protocol="DNS", outcome="blocked" if rule else "answered" if address else "unknown",
                       rule_id=rule_id, method="local DNS answer" if rule else "",
                       detail=result or f"{name} via {transport}", answer=address if not result else result,
                       query_type=kind, qname=name,
                       request=labels[0] if len(labels) == 3 else "",
                       flow=connect_id(peer[0], peer[1], t.DNS, 53))
        return b"" if rule_id in ("dns-silence", "dns-tcp") else dnswire.answer(message, address, code)

    class UDP(socketserver.BaseRequestHandler):
        def handle(self):
            message, connection = self.request
            reply = respond(message, self.client_address, "UDP")
            if reply:
                connection.sendto(reply, self.client_address)

    class TCP(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(2)
            try:
                size = struct.unpack("!H", read_exact(self.rfile, 2))[0]
                if size > 4096:
                    return
                reply = respond(read_exact(self.rfile, size), self.client_address, "TCP")
                if reply:
                    self.wfile.write(struct.pack("!H", len(reply)) + reply)
            except (OSError, EOFError):
                return

    for server in (socketserver.UDPServer((t.DNS, 53), UDP),
                   socketserver.ThreadingTCPServer((t.DNS, 53), TCP)):
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()


def server_tls(label):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(CONTROL / f"{label}-cert.pem", CONTROL / f"{label}-key.pem")
    return tls


def start_web(agent, site):
    address = t.SITE_IPS[site]
    tls = server_tls("lab")
    alternate_tls = server_tls("alternate")

    def tls_verdict(state, source, port, destination_port, rule, detail):
        method = "TLS fixture close" if rule == "https" else {
            "tls-name": "TLS server name restriction", "tls-alert": "TLS alert",
            "tls-reset": "TLS connection reset", "tls-trust": "TLS certificate name",
            "tls-timeout": "TLS handshake timeout",
            "dns-dot": "DNS over TLS interruption",
        }[rule]
        agent.emit("decision", state=state, source=source, site=site, protocol="TLS",
                   rule_id=rule, outcome="blocked", method=method, detail=detail,
                   flow=connect_id(source, port, address, destination_port))

    def server_name(connection, name, _context):
        source, port = connection.getpeername()[:2]
        state = agent.state
        rule = match_source(state, source, site, "tls-name", "tls-alert")
        if rule and connection.getsockname()[1] == 443:
            if rule["id"] == "tls-name" and name != t.SITE_NAMES[site]:
                return None
            tls_verdict(state, source, port, 443, rule["id"], "Lab endpoint returned a TLS alert after ClientHello")
            return ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME if rule["id"] == "tls-name" else ssl.ALERT_DESCRIPTION_ACCESS_DENIED
        return None

    tls.sni_callback = server_name

    def wrap(connection, peer, port):
        state = agent.state
        if port == t.DOT_PORT:
            rule = match_source(state, peer[0], site, "dns-dot")
        else:
            rule = match_source(state, peer[0], site, "https", "tls-reset", "tls-trust", "tls-timeout")
        key = rule["id"] if rule else ""
        if key == "tls-trust":
            tls_verdict(state, *peer[:2], port, key, "Lab endpoint offered a certificate for different.test")
            return alternate_tls.wrap_socket(connection, server_side=True)
        if key:
            with connection.makefile("rb") as stream:
                header = read_exact(stream, 5)
                size = int.from_bytes(header[3:], "big")
                if header[0] != 22 or not 0 < size <= 16384 or read_exact(stream, size)[0] != 1:
                    return None
            if key == "tls-reset":
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                detail = "Lab endpoint reset its own connection after ClientHello"
            elif key == "tls-timeout":
                tls_verdict(state, *peer[:2], port, key, "The fixture withheld its handshake reply")
                time.sleep(2.2)
                return None
            else:
                detail = "Fixture closed after ClientHello"
            tls_verdict(state, *peer[:2], port, key, detail)
            return None
        return tls.wrap_socket(connection, server_side=True)

    class Web(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            return

        def reply(self, status, body, content_type="text/plain", location=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            if location:
                self.send_header("Location", location)
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def is_client(self):
            return self.client_address[0] in t.BY_IP and self.headers.get("Host") == t.SITE_NAMES[site]

        def do_POST(self):
            if (not self.is_client() or self.server.server_port != 443
                    or self.path != "/dns-query"
                    or self.headers.get_content_type() != "application/dns-message"):
                self.reply(404, b"Unknown lab service\n")
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1024:
                    raise ValueError("Invalid size")
                data = read_exact(self.rfile, size)
                answer = normal_dns(data)
            except (OSError, EOFError, ValueError, struct.error):
                self.reply(400, b"Invalid lab DNS request\n")
                return
            source, port = self.client_address[:2]
            state = agent.state
            rule = match_source(state, source, site, "dns-doh")
            status = 403 if rule else 200
            agent.emit("decision" if rule else "server", state=state, source=source,
                       site=site, protocol="DoH", outcome="blocked" if rule else "answered",
                       status=status, rule_id="dns-doh" if rule else "",
                       method="DNS over HTTPS denial" if rule else "",
                       flow=connect_id(source, port, address, 443))
            self.reply(status, b"Lab DoH endpoint restricted\n" if rule else answer,
                       "text/plain" if rule else "application/dns-message")

        def do_GET(self):
            source, port = self.client_address[:2]
            relay = (site == "restricted" and source == t.SITE_IPS["allowed"]
                     and self.server.server_port == 80 and self.headers.get("Host") == t.SITE_NAMES[site]
                     and self.path.startswith("/probe/") and agent.state.get("tunnel"))
            if not self.is_client() and not relay:
                self.send_error(403)
                return
            if site == "domestic" and self.path.startswith("/notice"):
                self.reply(200, b"Synthetic notice from the local lab\n")
                return
            state = agent.state
            port_number = self.server.server_address[1]
            protocol = "HTTPS" if port_number == 443 else "HTTP"
            flow = connect_id(source, port, address, port_number)
            request = self.path.rsplit("/", 1)[-1][:32]
            rule = match_source(state, source, site, *HTTP_RULES) if protocol == "HTTP" else None
            if rule and rule["id"] == "http-path" and not self.path.startswith("/section/"):
                rule = None
            origin = match_source(state, source, site, "origin-denial") if protocol == "HTTPS" else None
            if self.path.startswith("/stream/") and not rule:
                agent.emit("server", state=state, source=source, site=site, protocol=protocol,
                           outcome="stream opened", flow=flow, request=request)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                payload = b"\x5a" * 4096
                run = state.get("run")
                try:
                    while agent.state.get("run") == run and agent.state.get("phase") in (
                        "baseline", "experiment", "recovery",
                    ):
                        self.wfile.write(payload)
                        time.sleep(len(payload) * 8 / (state.get("rate_kbit", 500) * 1000))
                except OSError:
                    pass
                return
            status = (302 if rule["id"] == "http-redirect" else 403) if rule else 403 if origin else 200
            agent.emit("decision" if rule else "server", state=state, source=source,
                       site=site, protocol=protocol, outcome="blocked" if rule else "origin denied" if origin else "received",
                       status=status, rule_id=rule["id"] if rule else "origin-denial" if origin else "",
                       method="HTTP fixture response" if rule else "",
                       detail=f"Synthetic response to {self.path.split('/')[1]}", flow=flow, request=request)
            body = (b"Origin service access policy\n" if origin else b"Request restricted by the synthetic lab\n"
                    if rule else (request + "\n").encode())
            self.reply(status, body, location="http://domestic.test/notice" if status == 302 else None)

    class WebServer(http.server.ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 32

        def process_request_thread(self, connection, peer):
            connection.settimeout(3)
            if self.server_port == 443:
                try:
                    secured = wrap(connection, peer, 443)
                except (OSError, EOFError):
                    secured = None
                if secured is None:
                    connection.close()
                    return
                connection = secured
            super().process_request_thread(connection, peer)

    class EncryptedDNS(socketserver.BaseRequestHandler):
        def handle(self):
            if self.client_address[0] not in t.BY_IP:
                return
            try:
                self.request.settimeout(3)
                secured = wrap(self.request, self.client_address, t.DOT_PORT)
                if secured is None:
                    return
                with secured, secured.makefile("rb") as stream:
                    size = struct.unpack("!H", read_exact(stream, 2))[0]
                    if not 0 < size <= 1024:
                        return
                    data = normal_dns(read_exact(stream, size))
                    secured.sendall(struct.pack("!H", len(data)) + data)
            except (OSError, EOFError, ValueError, struct.error):
                return

    class EchoTCP(socketserver.BaseRequestHandler):
        def handle(self):
            if self.client_address[0] in t.BY_IP:
                try:
                    self.request.settimeout(2)
                    self.request.sendall(self.request.recv(64))
                except OSError:
                    return

    class EchoUDP(socketserver.BaseRequestHandler):
        def handle(self):
            data, connection = self.request
            if self.client_address[0] in t.BY_IP and len(data) <= 64:
                connection.sendto(data, self.client_address)

    servers = [WebServer((address, port), Web) for port in (80, 443, 8081)]
    if site in t.OUTSIDE:
        servers.extend(socketserver.UDPServer((address, port), EchoUDP)
                       for port in (t.UDP_PORT, t.ECHO_PORT, t.IPV6_MODEL_PORT))
        servers.extend((socketserver.ThreadingTCPServer((address, t.DOT_PORT), EncryptedDNS),
                        socketserver.ThreadingTCPServer((address, t.ECHO_PORT), EchoTCP)))
    for server in servers:
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
