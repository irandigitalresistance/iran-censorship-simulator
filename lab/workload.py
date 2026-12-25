"""Fresh DNS and web requests plus a continuous download for each lab client."""

import concurrent.futures
import contextlib
import http.client
import socket
import ssl
import struct
import threading
import time
import uuid

from . import dnswire, topology as t, tunnels
from .common import CONTROL, unix_now
from .fixtures import connect_id, read_exact

PHASES = {"baseline", "experiment", "recovery"}


def seconds(start):
    return round((time.monotonic() - start) * 1000, 2)


def resolve(client, name, event, tcp=False):
    identifier = uuid.uuid4().int & 65535
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM if tcp else socket.SOCK_DGRAM) as connection:
        connection.bind((client.ip, 0))
        port = connection.getsockname()[1]
        event["dns_flow"] = connect_id(client.ip, port, t.DNS, 53)
        connection.settimeout(1)
        begin = time.monotonic()
        connection.connect((t.DNS, 53))
        query = dnswire.query(name, identifier)
        if tcp:
            event["stages"]["resolver_tcp"] = seconds(begin)
            connection.sendall(struct.pack("!H", len(query)) + query)
            with connection.makefile("rb") as stream:
                response = read_exact(stream, struct.unpack("!H", read_exact(stream, 2))[0])
        else:
            connection.send(query)
            response = connection.recv(4096)
    return dnswire.response_address(response, name, identifier)


def active(agent, run):
    return agent.state.get("run") == run and agent.state.get("phase") in PHASES and not agent.state.get("hold")


def start_event(client, site, protocol, state):
    token = f"{client.index}-{uuid.uuid4().hex[:14]}"
    name = f"{token}.{t.SITE_NAMES[site]}"
    return {
        "source": client.ip, "site": site, "protocol": protocol,
        "request": token, "qname": name, "phase": state["phase"], "started_ms": unix_now(),
        "resolution": "fresh", "stages": {}, "outcome": "error",
    }


def read_notice(client, token):
    with contextlib.closing(http.client.HTTPConnection(t.SITE_IPS["domestic"], 80, timeout=1.6,
                                                      source_address=(client.ip, 0))) as connection:
        connection.request("GET", "/notice/" + token, headers={"Host": t.SITE_NAMES["domestic"]})
        response = connection.getresponse()
        return response.status


def request_start(agent, client, site, protocol, state, *, download=False):
    event = start_event(client, site, protocol, state)
    token, name = event["request"], event["qname"]
    begin = time.monotonic()
    step = "dns"
    try:
        address, result = resolve(client, name, event, tcp=protocol == "DNS TCP")
        event["stages"]["dns"] = seconds(begin)
        event.update(dns_answer=result, address=address)
        if address != t.SITE_IPS[site]:
            if address == t.SITE_IPS["domestic"] and not download and protocol == "HTTP":
                event["outcome"] = "dns-redirected"
                event["reason"] = "unexpected-answer"
                event["detail"] = "DNS returned the address of the simulated notice"
                step = "http"
                event["redirect_status"] = read_notice(client, token)
                return event, None, None
            event["outcome"] = "dns-failed"
            event["detail"] = result if not address else "Answer does not match the lab destination"
            event["reason"] = "unexpected-answer" if address else result
            return event, None, None
        if protocol == "DNS TCP":
            event["outcome"] = "ok"
            return event, None, None
        step = "tcp"
        encrypted = protocol in ("HTTPS", "TLS name", "DoH", "DoT")
        port = (8081 if download else t.DOT_PORT if protocol == "DoT"
                else 443 if encrypted else t.ECHO_PORT if protocol == "Protocol" else 80)
        step_start = time.monotonic()
        with contextlib.ExitStack() as stack:
            connection = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            connection.bind((client.ip, 0))
            event["flow"] = connect_id(client.ip, connection.getsockname()[1], address, port)
            connection.settimeout(1.6)
            connection.connect((address, port))
            event["stages"]["tcp"] = seconds(step_start)
            if encrypted:
                step = "tls"
                step_start = time.monotonic()
                hostname = t.SITE_NAMES["domestic" if protocol == "TLS name" else site]
                connection = stack.enter_context(agent.tls.wrap_socket(connection, server_hostname=hostname))
                event["stages"]["tls"] = seconds(step_start)
                event["tls"] = connection.version()
            if protocol in ("DoT", "DoH"):
                step = "encrypted_dns"
                secure_lookup(connection, protocol, site, token, event)
                return event, None, None
            if protocol == "Protocol":
                socket_echo(connection, token, event, "tcp")
                return event, None, None
            step = "http"
            step_start = time.monotonic()
            prefix = "stream" if download else "section" if protocol == "HTTP path" else "probe"
            path = f"/{prefix}/{token}"
            connection.sendall(f"GET {path} HTTP/1.1\r\nHost: {t.SITE_NAMES[site]}\r\nConnection: close\r\n\r\n".encode())
            response = stack.enter_context(http.client.HTTPResponse(connection))
            response.begin()
            event["stages"]["first_response"] = seconds(step_start)
            event["status"] = response.status
            if response.status == 302 and response.getheader("Location") == "http://domestic.test/notice":
                event["outcome"] = "http-redirected"
                event["redirect_status"] = read_notice(client, token)
            elif response.status != 200:
                event["outcome"] = "http-rejected" if response.status == 403 else "http-error"
            elif download:
                event["outcome"] = "connected"
                return event, stack.pop_all(), response
            elif response.read(128) == (token + "\n").encode():
                event["outcome"] = "ok"
            else:
                event["outcome"] = "body-mismatch"
    except (OSError, EOFError, ValueError, struct.error, http.client.HTTPException) as exc:
        event["outcome"] = f"{step}-failed"
        if isinstance(exc, ConnectionResetError):
            event["reason"] = "reset"
        elif isinstance(exc, TimeoutError):
            event["reason"] = "timeout"
        elif isinstance(exc, ConnectionRefusedError):
            event["reason"] = "refused"
        elif isinstance(exc, ssl.SSLCertVerificationError):
            event["reason"] = "certificate"
        elif isinstance(exc, ssl.SSLError) and "ALERT" in (exc.reason or ""):
            event["reason"] = "tls-alert"
        elif isinstance(exc, (EOFError, ssl.SSLEOFError)):
            event["reason"] = "closed"
        event["detail"] = str(exc)[:160] or type(exc).__name__
    finally:
        event["elapsed_ms"] = seconds(begin)
        event["end_revision"] = agent.state.get("revision")
    return event, None, None


def secure_lookup(connection, protocol, site, token, event):
    begin = time.monotonic()
    name = token + ".domestic.test"
    identifier = uuid.uuid4().int & 65535
    query = dnswire.query(name, identifier)
    if protocol == "DoT":
        connection.sendall(struct.pack("!H", len(query)) + query)
        with connection.makefile("rb") as stream:
            response = read_exact(stream, struct.unpack("!H", read_exact(stream, 2))[0])
    else:
        headers = (f"POST /dns-query HTTP/1.1\r\nHost: {t.SITE_NAMES[site]}\r\n"
                   f"Content-Type: application/dns-message\r\nContent-Length: {len(query)}\r\nConnection: close\r\n\r\n")
        connection.sendall(headers.encode() + query)
        with http.client.HTTPResponse(connection) as message:
            message.begin()
            event["status"] = message.status
            if message.status != 200:
                event["outcome"] = "http-rejected" if message.status == 403 else "http-error"
                return
            response = message.read(1024)
    address, code = dnswire.response_address(response, name, identifier)
    event["stages"]["encrypted_dns"] = seconds(begin)
    event["dns_answer"] = code
    event["outcome"] = "ok" if address == t.SITE_IPS["domestic"] else "dns-failed"


def socket_echo(connection, token, event, stage):
    begin = time.monotonic()
    message = token.encode("ascii")
    connection.sendall(message)
    event["outcome"] = "ok" if connection.recv(64) == message else f"{stage}-failed"
    event["stages"][stage] = seconds(begin)


def udp_probe(agent, client, site, protocol, state):
    port = {"UDP": t.ECHO_PORT, "QUIC model": t.UDP_PORT, "IPv6 model": t.IPV6_MODEL_PORT}[protocol]
    event = start_event(client, site, protocol, state)
    event["resolution"] = "fixed lab destination"
    begin = time.monotonic()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
            connection.bind((client.ip, 0))
            connection.settimeout(1.1)
            address = t.SITE_IPS[site]
            event["flow"] = connect_id(client.ip, connection.getsockname()[1], address, port)
            connection.connect((address, port))
            socket_echo(connection, event["request"], event, "udp")
    except OSError as exc:
        event["outcome"] = "udp-failed"
        event["detail"] = type(exc).__name__
    event["elapsed_ms"] = seconds(begin)
    event["end_revision"] = agent.state.get("revision")
    agent.emit("probe", state=state, **event)


def probe(agent, client, site, protocol, state):
    if protocol in ("UDP", "QUIC model", "IPv6 model"):
        udp_probe(agent, client, site, protocol, state)
        return
    event, _, _ = request_start(agent, client, site, protocol, state)
    agent.emit("probe", state=state, **event)


def compare_tunnel(agent, client, state, key, repetition):
    if key == "direct":
        event, _, _ = request_start(agent, client, "restricted", "HTTP", state)
    else:
        title, port = t.TUNNELS[key]
        event = start_event(client, "restricted", title, state)
        event.pop("qname")
        event.update(relay=t.SITE_IPS["allowed"], relay_port=port, resolution="fixed lab address")
        token = event["request"]
        start = time.monotonic()
        try:
            with contextlib.closing(http.client.HTTPConnection("127.0.0.1", tunnels.LOCAL[key], timeout=1.6)) as connection:
                connection.request("GET", "/probe/" + token,
                                   headers={"Host": t.SITE_NAMES["restricted"], "Connection": "close"})
                with connection.getresponse() as response:
                    event["status"] = response.status
                    if response.status != 200:
                        event["outcome"] = "http-error"
                    else:
                        event["outcome"] = "ok" if response.read(128) == (token + "\n").encode() else "body-mismatch"
        except (OSError, EOFError, http.client.HTTPException) as exc:
            event["outcome"] = "timeout" if isinstance(exc, socket.timeout) else "connection-failed"
            event["detail"] = str(exc)[:160] or type(exc).__name__
        event.update(elapsed_ms=seconds(start), end_revision=agent.state.get("revision"))
    spec = state["tunnel"]
    rep_id = f"{spec['comparison_id']}/{spec['batch_index']}/{state['step_id']}/{key}/{repetition}"
    agent.emit("tunnel", state=state, path=key, repetition=repetition, repetition_id=rep_id,
               attempt_id=state["run"] + "/" + event["request"], **event)
    return key != "direct" and event["outcome"] != "ok"


def repeated_probes(agent, client):
    last_session = None
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        while True:
            state = agent.state
            if not active(agent, state.get("run")):
                time.sleep(.18)
                continue
            if state.get("tunnel", {}).get("client") == client.name:
                identity = (state["run"], state["step_id"])
                if state.get("tunnel_ready") and identity != last_session:
                    last_session = identity
                    spec = state["tunnel"]
                    skip = set(map(tuple, spec.get("skip", [])))
                    retrying = False
                    for n in range(spec["first"], spec["first"] + spec["trials"]):
                        if not active(agent, state["run"]) or agent.state.get("revision") != state["revision"]:
                            break
                        jobs = [pool.submit(compare_tunnel, agent, client, state, path, n)
                                for path in ["direct", *spec["paths"]]
                                if (state["step_id"], path, n) not in skip]
                        for job in jobs:
                            try:
                                retrying |= job.result()
                            except Exception as exc:
                                retrying = True
                                agent.emit("fault", state=state, detail=f"Tunnel probe failed: {type(exc).__name__}")
                        # Never overlap the same peer's attribution windows.
                        time.sleep(.025)
                    if retrying:
                        agent.expired_batch = (state["run"], state["revision"])
                time.sleep(.1)
                continue
            sequence = state.get("sequence")
            if sequence and sequence["client"] == client.name and state["phase"] == "experiment":
                index = sequence["snapshot"]
                if index is None:
                    index = state["sequence_step"]
                identity = (state["run"], state["step_id"])
                if state.get("sequence_ready") and identity != last_session:
                    last_session = identity
                    event, _, _ = request_start(agent, client, sequence["site"], sequence["protocol"], state)
                    agent.emit("probe", state=state, **event, session_index=index,
                               planned=sequence["outcomes"][index])
                time.sleep(.12)
                continue
            jobs = [pool.submit(probe, agent, client, site, protocol, state)
                    for site in t.SITE_IPS for protocol in ("HTTP", "HTTPS")]
            extras = set(state.get("extra_probes", ()))
            if "Protocol" in extras:
                extras.add("UDP")
            jobs.extend(pool.submit(probe, agent, client, site, protocol, state)
                        for site in t.OUTSIDE for protocol in sorted(extras))
            concurrent.futures.wait(jobs)
            time.sleep(1.8)


def transfers(agent, client):
    prior_run = None
    previous_open = False
    while True:
        state = agent.state
        run = state.get("run")
        if state.get("diagnostic") or state.get("tunnel") or not active(agent, run):
            time.sleep(.15)
            continue
        if run != prior_run:
            prior_run, previous_open = run, False
        site = state.get("transfer_site", "allowed")
        event, resources, response = request_start(agent, client, site, "HTTP", state, download=True)
        event["connection"] = "replacement" if previous_open else "new"
        agent.emit("transfer", state=state, **event)
        if resources is None:
            time.sleep(.8)
            continue
        previous_open = True
        with resources:
            start = last_read = time.monotonic()
            sample_bytes = 0
            max_gap = 0.0
            try:
                while active(agent, run):
                    data = response.read1(8192)
                    now = time.monotonic()
                    if not data:
                        break
                    max_gap = max(max_gap, now - last_read)
                    last_read = now
                    sample_bytes += len(data)
                    if now - start >= 1:
                        agent.emit("transfer", source=client.ip, site=site, protocol="HTTP",
                                   outcome="progress", flow=event["flow"], request=event["request"],
                                   bytes=sample_bytes, bps=round(sample_bytes * 8 / (now - start)),
                                   pause_ms=round(max_gap * 1000), connection="existing")
                        start, sample_bytes, max_gap = now, 0, 0
            except (OSError, http.client.HTTPException) as exc:
                agent.emit("transfer", source=client.ip, site=site, protocol="HTTP",
                           outcome="stalled", flow=event["flow"], request=event["request"],
                           detail=str(exc)[:160], pause_ms=round((time.monotonic() - last_read) * 1000),
                           connection="existing")
            finally:
                agent.emit("transfer", source=client.ip, site=site, protocol="HTTP",
                           outcome="closed", flow=event["flow"], request=event["request"])
        time.sleep(.45)


def start_workload(agent, client):
    agent.tls = ssl.create_default_context(cafile=CONTROL / "lab-cert.pem")
    agent.tls.load_verify_locations(cafile=CONTROL / "alternate-cert.pem")
    for target in (repeated_probes, transfers):
        threading.Thread(target=target, args=(agent, client), daemon=True).start()
