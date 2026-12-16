"""Small, one-session diagnostics for the packaged HTTPS services."""

import http.client
import ipaddress
import json
import queue
import socket
import ssl
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.request import getproxies

from . import networks
from .report import CHECKS, KINDS, MAX_ELAPSED_MS, PROVIDER, REGIONS, SCHEMA, TESTS_VERSION

TRANSFER_BYTES = 96 * 1024
LOOKUP_BYTES = 1024
DNS_SECONDS = 2
CONNECT_SECONDS = 2
READ_IDLE_SECONDS = 1.3
REQUEST_SECONDS = 6
TRANSFER_SECONDS = 12
LOOKUP_SECONDS = 5

HTTP_HEADERS = {
    "User-Agent": "FilteringLabDiagnostics/1",
    "Accept-Encoding": "identity",
    "Connection": "close",
}


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Verification:
    status: str = "skipped"
    provider: str = ""


def has_proxy():
    try:
        proxies = getproxies()
    except OSError:
        return True
    return any(proxies.get(key) for key in ("http", "https", "all"))


def skipped_attempt(check, kind):
    return {"check": check, "kind": kind, "stage": "none", "outcome": "not-run", "elapsed_ms": 0}


class TimeWindow:
    """Interrupt a socket if a peer keeps a request open or the user stops."""

    def __init__(self, cancelled, seconds):
        self.cancelled = cancelled
        self.end = time.monotonic() + seconds
        self.connection = None
        self.finished = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.watch, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.finished.set()
        self.thread.join(timeout=.15)

    def watch(self):
        while not self.finished.wait(.05):
            expired = time.monotonic() >= self.end
            if not expired and not self.cancelled.is_set():
                continue
            with self.lock:
                if self.connection is not None:
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
            return

    def attach(self, connection):
        with self.lock:
            self.connection = connection
        if connection is not None:
            self.remaining()

    def remaining(self, maximum=None):
        if self.cancelled.is_set():
            raise Cancelled()
        seconds = self.end - time.monotonic()
        if seconds <= 0:
            raise TimeoutError()
        return seconds if maximum is None else min(seconds, maximum)


def _resolve_public(host, window):
    """Use the device resolver. Never send a diagnostic request to a local address."""
    result = queue.Queue(1)

    def resolve():
        try:
            records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        except OSError:
            records = []
        result.put(records)

    window.remaining()
    threading.Thread(target=resolve, daemon=True).start()
    deadline = time.monotonic() + DNS_SECONDS
    while True:
        seconds = min(window.remaining(.075), deadline - time.monotonic())
        if seconds <= 0:
            raise TimeoutError()
        try:
            records = result.get(timeout=seconds)
            break
        except queue.Empty:
            continue
    for family, kind, proto, _, address in records:
        ip = ipaddress.ip_address(address[0].split("%", 1)[0])
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None:
            ip = mapped
        if ip.is_global and not ip.is_multicast and not ip.is_reserved:
            return family, kind, proto, address
    raise OSError("No public address returned")


def _elapsed_ms(start):
    return min(MAX_ELAPSED_MS, round((time.monotonic() - start) * 1000))


class Trace:
    def __init__(self, check, kind):
        self.started = time.monotonic()
        self.data = {"check": check, "kind": kind, "stage": "dns", "events": []}
        self.mark("started")

    def mark(self, event):
        self.data["events"].append({"offset_ms": _elapsed_ms(self.started), "event": event})

    def stage(self, value):
        self.data["stage"] = value

    def complete(self, outcome):
        self.mark("completed" if outcome == "ok" else "ended")
        self.data.update(outcome=outcome, elapsed_ms=_elapsed_ms(self.started))
        return self.data


class HTTPSChecks:
    def __init__(self):
        self.context = None
        self.capture_flows = []

    def tls_context(self):
        if self.context is None:
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self.context.load_default_certs()
        return self.context

    @contextmanager
    def response(self, endpoint, window, method, trace=None):
        if trace:
            trace.stage("dns")
            trace.data.pop("status_code", None)
        family, kind, proto, address = _resolve_public(endpoint.host, window)
        if trace:
            trace.mark("dns-ok")
            trace.stage("tcp")
        flow = None
        try:
            with socket.socket(family, kind, proto) as clear:
                # This metadata stays in memory so the optional offline reader
                # can distinguish our diagnostic connections from other traffic.
                if trace:
                    clear.bind(("::" if family == socket.AF_INET6 else "0.0.0.0", 0))
                    flow = {"peer": address[0], "port": clear.getsockname()[1],
                            "started": time.time(), "finished": None, "local": None}
                    self.capture_flows.append(flow)
                window.attach(clear)
                clear.settimeout(window.remaining(CONNECT_SECONDS))
                clear.connect(address)
                if flow:
                    flow["local"] = clear.getsockname()[0]
                if trace:
                    trace.mark("tcp-ok")
                    trace.stage("tls")
                context = self.tls_context()
                with context.wrap_socket(clear, server_hostname=endpoint.host, do_handshake_on_connect=False) as secured:
                    window.attach(secured)
                    secured.settimeout(window.remaining(CONNECT_SECONDS))
                    secured.do_handshake()
                    if trace:
                        trace.mark("tls-ok")
                        trace.stage("https")
                    secured.settimeout(window.remaining(READ_IDLE_SECONDS))
                    connection = http.client.HTTPSConnection(endpoint.host)
                    connection.sock = secured
                    try:
                        connection.request(method, endpoint.path, headers=HTTP_HEADERS)
                        with connection.getresponse() as response:
                            window.remaining()
                            if trace:
                                if 100 <= response.status <= 599:
                                    trace.data["status_code"] = response.status
                                if 200 <= response.status < 300:
                                    trace.mark("https-ok")
                            yield response
                    finally:
                        connection.close()
        finally:
            if flow:
                flow["finished"] = time.time()
            window.attach(None)

    def verify(self, endpoint, cancelled):
        try:
            with TimeWindow(cancelled, LOOKUP_SECONDS) as window:
                with self.response(endpoint, window, "GET") as response:
                    if response.status != 200:
                        return Verification("unavailable")
                    payload = response.read(LOOKUP_BYTES + 1)
                    window.remaining()
                if len(payload) > LOOKUP_BYTES:
                    return Verification("unavailable")
                result = json.loads(payload)
        except (Cancelled, OSError, http.client.HTTPException, ValueError, RecursionError):
            return Verification("unavailable")
        if not isinstance(result, dict):
            return Verification("unavailable")
        country = result.get("country")
        if not isinstance(country, str) or len(country) != 2 or not country.isascii() or not country.isalpha():
            return Verification("unavailable")
        provider = result.get("provider", "")
        if type(provider) is int:
            provider = f"AS{provider}"
        if not isinstance(provider, str) or not PROVIDER.fullmatch(provider):
            provider = ""
        return Verification("consistent" if country.upper() == "IR" else "different", provider)

    def transfer(self, endpoint, window, trace):
        remaining = TRANSFER_BYTES
        transfer_start = None
        outcome = "failed"
        for retry in (False, True):
            try:
                with self.response(endpoint, window, "GET", trace) as response:
                    if not 200 <= response.status < 300:
                        break
                    trace.stage("transfer")
                    if retry:
                        trace.mark("reconnected")
                    else:
                        transfer_start = time.monotonic()
                        trace.mark("transfer-started")
                    while remaining:
                        window.remaining()
                        chunk = response.read1(min(8192, remaining))
                        if not chunk:
                            raise EOFError()
                        remaining -= len(chunk)
                    outcome = "ok"
                    break
            except (EOFError, OSError, http.client.HTTPException) as exc:
                window.remaining()
                outcome = "timeout" if isinstance(exc, TimeoutError) else "failed"
                if trace.data["stage"] != "transfer" or retry:
                    break
                trace.mark("stalled")
        if transfer_start is not None and remaining < TRANSFER_BYTES:
            seconds = max(.001, time.monotonic() - transfer_start)
            trace.data["throughput_kbps"] = round((TRANSFER_BYTES - remaining) * 8 / (1000 * seconds))
        return outcome

    def attempt(self, endpoint, check, kind, cancelled):
        trace = Trace(check, kind)
        duration = TRANSFER_SECONDS if kind == "transfer" else REQUEST_SECONDS
        with TimeWindow(cancelled, duration) as window:
            try:
                if kind == "transfer":
                    outcome = self.transfer(endpoint, window, trace)
                else:
                    with self.response(endpoint, window, "HEAD", trace) as response:
                        outcome = "ok" if 200 <= response.status < 300 else "failed"
            except Cancelled:
                outcome = "interrupted"
            except (OSError, http.client.HTTPException) as exc:
                if cancelled.is_set():
                    outcome = "interrupted"
                elif isinstance(exc, TimeoutError) or time.monotonic() >= window.end:
                    outcome = "timeout"
                else:
                    outcome = "failed"
        return trace.complete(outcome)


class Collector:
    def __init__(self, profile, checks=None):
        self.profile = profile
        self.checks = checks if checks is not None else HTTPSChecks()
        self.cancelled = threading.Event()
        self.network = Verification()
        self.observed_date = datetime.now(timezone.utc).date().isoformat()
        self.report_id = uuid.uuid4().hex

    def verify(self):
        if not self.profile.verification:
            return self.network
        if self.cancelled.is_set() or has_proxy():
            self.network = Verification("unavailable")
        else:
            self.network = self.checks.verify(self.profile.verification, self.cancelled)
        return self.network

    def collect(self, online=False, progress=None):
        if hasattr(self.checks, "capture_flows"):
            self.checks.capture_flows.clear()
        can_run = online and bool(self.profile.checks) and not has_proxy()
        attempts = []
        for check in CHECKS:
            for kind in KINDS:
                endpoint = self.profile.endpoint(check, kind)
                if can_run and endpoint and not self.cancelled.is_set():
                    if progress is not None:
                        progress(check, kind)
                    attempt = self.checks.attempt(endpoint, check, kind, self.cancelled)
                else:
                    attempt = skipped_attempt(check, kind)
                attempts.append(attempt)
        return {
            "schema": SCHEMA, "report_id": self.report_id, "observed_date": self.observed_date,
            "profile": self.profile.id, "tests_version": TESTS_VERSION,
            "mode": "online" if can_run else "offline", "verification": self.network.status,
            "attempts": attempts,
        }


    def packet_summary(self, filename):
        from .packets import summarize
        return summarize(filename, getattr(self.checks, "capture_flows", ()))


def optional_fields(report, *, provider="", source="", region="", province="", reported_isp="",
                    observed_asn="", packet_summary=None):
    optional = {"provider", "provider_source", "region", "province", "reported_isp", "observed_asn", "packet_summary"}
    updated = {key: value for key, value in report.items() if key not in optional}
    provider = provider.strip().upper()
    if provider:
        if not PROVIDER.fullmatch(provider) or source not in ("lookup", "self-reported"):
            raise ValueError("Invalid provider")
        updated.update(provider=provider, provider_source=source)
    if region:
        if region not in REGIONS:
            raise ValueError("Invalid region")
        updated["region"] = region
    if province:
        if region or province not in networks.catalog()["provinces"]:
            raise ValueError("Invalid province")
        updated["province"] = province
    if reported_isp:
        if not networks.provider(reported_isp):
            raise ValueError("Invalid reported provider")
        updated["reported_isp"] = reported_isp
    if observed_asn:
        if not PROVIDER.fullmatch(observed_asn):
            raise ValueError("Invalid observed network number")
        updated["observed_asn"] = observed_asn
    if packet_summary is not None:
        updated["packet_summary"] = packet_summary
    return updated
