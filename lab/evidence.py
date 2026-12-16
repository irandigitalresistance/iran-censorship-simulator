"""A file-only evidence boundary shared by public and authorized-host imports."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

SCHEMA = "filtering-evidence/v1"
IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9-]{0,55}$")
DIGEST = re.compile(r"^[a-f0-9]{64}$")
EVIDENCE_ID = re.compile(r"^ev_[a-f0-9]{64}$")
FIELDS = {
    "schema", "id", "title", "origin", "citation", "observed_at", "vantage",
    "scope", "limitations", "usage", "capture_sha256", "rea_evidence_id", "observations",
}


def digest(path):
    with Path(path).open("rb") as stream:
        result = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
        return result.hexdigest()


def text_field(obj, key, limit=800, required=True):
    value = obj.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"Invalid {key}")
    return value.strip()


def validate_manifest(obj):
    if not isinstance(obj, dict) or obj.get("schema") != SCHEMA or not set(obj) <= FIELDS:
        raise ValueError(f"Expected the {SCHEMA} format.")
    record = {key: text_field(obj, key) for key in FIELDS - {"observations", "citation"}}
    if not IDENTIFIER.fullmatch(record["id"]):
        raise ValueError("Use a short lowercase evidence identifier.")
    if record["origin"] not in ("public", "authorized-host"):
        raise ValueError("Choose public or authorized-host evidence.")
    if not DIGEST.fullmatch(record["capture_sha256"]) or not EVIDENCE_ID.fullmatch(record["rea_evidence_id"]):
        raise ValueError("The manifest needs a SHA-256 and an REA evidence identifier.")
    citation = text_field(obj, "citation", required=record["origin"] == "public")
    if citation:
        url = urlsplit(citation)
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("Citations must be HTTPS links without credentials.")
    record["citation"] = citation
    observations = obj.get("observations")
    if not isinstance(observations, list) or not 1 <= len(observations) <= 20:
        raise ValueError("Provide one to twenty observations.")
    record["observations"] = [text_field({"observation": item}, "observation", 800) for item in observations]

    return record


def read_manifest(file, *, capture=None, report=None):
    source = Path(file)
    if source.stat().st_size > 128 * 1024:
        raise ValueError("Evidence manifests must be smaller than 128 KiB.")
    record = validate_manifest(json.loads(source.read_text()))
    if capture and digest(capture) != record["capture_sha256"]:
        raise ValueError("Capture SHA-256 differs from the manifest.")
    if report:
        result = json.loads(Path(report).read_text())
        if (result.get("evidence_id") != record["rea_evidence_id"]
                or result.get("subject", {}).get("digest", {}).get("sha256") != record["capture_sha256"]):
            raise ValueError("The REA record does not match the manifest.")
    return record


def import_manifest(file, root, *, capture=None, report=None):
    record = read_manifest(file, capture=capture, report=report)
    if record["origin"] != "public":
        raise ValueError("Send authorized-host manifests to the private review store.")
    destination = Path(root) / "references" / (record["id"] + ".json")
    destination.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if destination.exists():
        if destination.read_text() != encoded:
            raise ValueError("This evidence identifier is already assigned. Use a new identifier for a revision.")
        return destination
    with tempfile.NamedTemporaryFile("w", dir=destination.parent, suffix=".tmp", delete=False) as tmp:
        staging = Path(tmp.name)
        tmp.write(encoded)
    os.chmod(staging, 0o644)
    try:
        os.link(staging, destination)
    except FileExistsError:
        if destination.read_text() != encoded:
            raise ValueError("Another import already claimed this identifier.")
    finally:
        staging.unlink()
    return destination
