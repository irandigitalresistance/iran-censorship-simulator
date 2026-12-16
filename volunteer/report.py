"""The volunteer report format shared by the collector and the lab importer."""

import io
import json
import os
import re
import zipfile
import zlib
from datetime import date
from pathlib import Path

from . import networks

LEGACY_SCHEMA = "filtering-volunteer/v1"
SCHEMA = "filtering-volunteer/v2"
TESTS_VERSION = 1
MAX_ZIP_BYTES = 64 * 1024
MAX_JSON_BYTES = 64 * 1024
MAX_ATTEMPTS = 16
MAX_EVENTS = 32
MAX_ELAPSED_MS = 30_000

CHECKS = ("domestic", "international")
KINDS = ("request", "transfer")
STAGES = ("none", "dns", "tcp", "tls", "https", "transfer")
OUTCOMES = ("ok", "timeout", "failed", "interrupted", "not-run")
VERIFICATION = ("consistent", "different", "unavailable", "skipped")
REGIONS = ("north", "central", "south", "east", "west")
EVENTS = (
    "started", "dns-ok", "tcp-ok", "tls-ok", "https-ok", "transfer-started",
    "stalled", "reconnected", "completed", "ended",
)

PROFILE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}", re.ASCII)
PROVIDER = re.compile(r"AS[1-9][0-9]{0,9}", re.ASCII)
REPORT_ID = re.compile(r"[a-f0-9]{32}", re.ASCII)
ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)

REQUIRED_REPORT = frozenset((
    "schema", "report_id", "observed_date", "profile", "tests_version", "mode",
    "verification", "attempts",
))
OPTIONAL_REPORT = frozenset(("provider", "provider_source", "region"))
OPTIONAL_V2 = OPTIONAL_REPORT | {"reported_isp", "observed_asn", "province", "packet_summary"}
PACKET_COUNTS = frozenset(("frames_analyzed", "matched_packets", "flows", "tcp_resets",
                           "tcp_retransmissions", "tls_hellos", "tls_alerts"))
PACKET_DNS = frozenset(("dns_replies", "dns_errors"))
REQUIRED_ATTEMPT = frozenset(("check", "kind", "stage", "outcome", "elapsed_ms"))
OPTIONAL_ATTEMPT = frozenset(("status_code", "throughput_kbps", "events"))
REQUIRED_EVENT = frozenset(("offset_ms", "event"))


def require_object(record, required, optional=()):
    if not isinstance(record, dict) or not required <= record.keys() <= required.union(optional):
        raise ValueError("Unexpected fields in volunteer report")


def require_match(value, pattern):
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise ValueError("Invalid identifier in volunteer report")


def require_choice(value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ValueError("Unknown category in volunteer report")


def require_integer(value, maximum, minimum=0):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Number outside volunteer report limits")


def validate_attempt(attempt):
    require_object(attempt, REQUIRED_ATTEMPT, OPTIONAL_ATTEMPT)
    require_choice(attempt["check"], CHECKS)
    require_choice(attempt["kind"], KINDS)
    require_choice(attempt["stage"], STAGES)
    require_choice(attempt["outcome"], OUTCOMES)
    elapsed = attempt["elapsed_ms"]
    require_integer(elapsed, MAX_ELAPSED_MS)
    if attempt["outcome"] == "not-run":
        if attempt["stage"] != "none" or elapsed != 0 or attempt.keys() != REQUIRED_ATTEMPT:
            raise ValueError("An unattempted check cannot contain measurements")
    elif attempt["stage"] == "none":
        raise ValueError("An attempted check needs a stage")
    if "status_code" in attempt:
        require_integer(attempt["status_code"], 599, 100)
    if "throughput_kbps" in attempt:
        if attempt["kind"] != "transfer":
            raise ValueError("Throughput needs a transfer measurement")
        require_integer(attempt["throughput_kbps"], 10_000_000)
    events = attempt.get("events", [])
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise ValueError("Too many events in one diagnostic attempt")
    previous = 0
    for event in events:
        require_object(event, REQUIRED_EVENT)
        require_choice(event["event"], EVENTS)
        require_integer(event["offset_ms"], elapsed, previous)
        previous = event["offset_ms"]


def validate_report(report):
    schema = report.get("schema") if isinstance(report, dict) else None
    require_object(report, REQUIRED_REPORT, OPTIONAL_V2 if schema == SCHEMA else OPTIONAL_REPORT)
    if schema not in (SCHEMA, LEGACY_SCHEMA):
        raise ValueError("Unsupported volunteer report version")
    if type(report["tests_version"]) is not int or report["tests_version"] != TESTS_VERSION:
        raise ValueError("Unsupported volunteer report version")
    require_match(report["report_id"], REPORT_ID)
    require_match(report["profile"], PROFILE_ID)
    require_match(report["observed_date"], ISO_DAY)
    date.fromisoformat(report["observed_date"])
    require_choice(report["mode"], ("online", "offline"))
    require_choice(report["verification"], VERIFICATION)
    if "provider" in report:
        require_match(report["provider"], PROVIDER)
        require_choice(report.get("provider_source"), ("lookup", "self-reported"))
        if report["provider_source"] == "lookup" and report["verification"] not in ("consistent", "different"):
            raise ValueError("Lookup provider has no corresponding verification")
    elif "provider_source" in report:
        raise ValueError("Provider source has no corresponding provider")
    if "region" in report:
        require_choice(report["region"], REGIONS)
    if "province" in report and ("region" in report or not isinstance(report["province"], str)
                                or report["province"] not in networks.catalog()["provinces"]):
        raise ValueError("Choose either a broad region or one province")
    if "reported_isp" in report and not networks.provider(report["reported_isp"]):
        raise ValueError("Choose a provider from the catalog")
    if "observed_asn" in report:
        require_match(report["observed_asn"], PROVIDER)
        if report["verification"] not in ("consistent", "different"):
            raise ValueError("Observed network number has no verification result")
        if report.get("provider_source") == "lookup":
            raise ValueError("The lookup is already represented by the observed network number")
    if "packet_summary" in report:
        packet_summary = report["packet_summary"]
        require_object(packet_summary, PACKET_COUNTS | {"span_ms", "partial"}, PACKET_DNS)
        for field in PACKET_COUNTS | PACKET_DNS.intersection(packet_summary):
            require_integer(packet_summary[field], 4500)
        dns_replies, dns_errors = (packet_summary.get(key, 0) for key in ("dns_replies", "dns_errors"))
        require_integer(packet_summary["span_ms"], 120_000)
        if type(packet_summary["partial"]) is not bool or report["mode"] != "online":
            raise ValueError("The packet summary needs a matching online diagnostic session")
        if (not 0 < packet_summary["flows"] <= packet_summary["matched_packets"] <= packet_summary["frames_analyzed"]
                or any(packet_summary[field] > packet_summary["matched_packets"] for field in
                       ("tcp_resets", "tcp_retransmissions", "tls_hellos", "tls_alerts"))
                or dns_errors > dns_replies
                or dns_replies + packet_summary["matched_packets"] > packet_summary["frames_analyzed"]):
            raise ValueError("Packet summary counts are inconsistent")
    attempts = report["attempts"]
    if not isinstance(attempts, list) or not 1 <= len(attempts) <= MAX_ATTEMPTS:
        raise ValueError("Invalid diagnostic attempt count")
    for attempt in attempts:
        validate_attempt(attempt)
        if report["mode"] == "offline" and attempt["outcome"] != "not-run":
            raise ValueError("Offline reports cannot contain network measurements")
    return report


def report_json(report):
    validate_report(report)
    return json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True) + "\n"


def make_zip(report):
    payload = report_json(report).encode("utf-8")
    if len(payload) > MAX_JSON_BYTES:
        raise ValueError("Volunteer report is too large")
    zip_buffer = io.BytesIO()
    info = zipfile.ZipInfo("report.json", date_time=(1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o600 << 16
    with zipfile.ZipFile(zip_buffer, "w", allowZip64=False) as archive:
        archive.writestr(info, payload)
    result = zip_buffer.getvalue()
    if len(result) > MAX_ZIP_BYTES:
        raise ValueError("Volunteer ZIP is too large")
    return result


def save_report(report, filename):
    path = Path(filename)
    payload = make_zip(report)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
    except (OSError, KeyboardInterrupt):
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return path


def unique_fields(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Duplicate JSON field in volunteer report")
    return result


def bounded_integer(value):
    if len(value) > 11:
        raise ValueError("Oversized integer in volunteer report")
    return int(value)


def decode_report(payload):
    if len(payload) > MAX_JSON_BYTES:
        raise ValueError("Volunteer report is too large")
    try:
        report = json.loads(
            payload.decode("utf-8"), object_pairs_hook=unique_fields,
            parse_int=bounded_integer,
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Invalid JSON in volunteer report") from exc
    return validate_report(report)


def read_zip(payload):
    if not isinstance(payload, bytes) or not payload.startswith(b"PK\x03\x04") or len(payload) > MAX_ZIP_BYTES:
        raise ValueError("Expected a volunteer ZIP under 64 KiB")
    if payload[-22:-18] != b"PK\x05\x06" or payload[-2:] != b"\x00\x00":
        raise ValueError("Unexpected trailing data in volunteer ZIP")
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            members = archive.infolist()
            if len(members) != 1 or archive.comment:
                raise ValueError("Expected exactly one report.json ZIP member")
            info = members[0]
            if (info.orig_filename != "report.json" or info.extra or info.comment
                    or ((info.external_attr >> 16) & 0o170000) not in (0, 0o100000)
                    or info.flag_bits & 1 or info.file_size > MAX_JSON_BYTES
                    or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                raise ValueError("Unsupported ZIP member")
            with archive.open(info) as source:
                contents = source.read(MAX_JSON_BYTES + 1)
                if len(contents) != info.file_size or source.read(1):
                    raise ValueError("Volunteer report size differs from ZIP header")
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError, zlib.error) as exc:
        raise ValueError("Invalid volunteer ZIP") from exc
    return decode_report(contents)
