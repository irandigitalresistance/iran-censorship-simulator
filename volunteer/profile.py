"""Load the test profile packaged by the owner."""

import json
import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from .report import CHECKS, KINDS, PROFILE_ID, unique_fields

HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", re.ASCII)
PATH = re.compile(r"/[A-Za-z0-9._~/\-]{0,119}", re.ASCII)
MAIL = re.compile(r"[A-Za-z0-9.!#$%&'+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}", re.ASCII)


@dataclass(frozen=True)
class Endpoint:
    host: str
    path: str

    @property
    def url(self):
        return f"https://{self.host}{self.path}"


@dataclass(frozen=True)
class Profile:
    id: str
    contact: str
    checks: dict
    verification: Optional[Endpoint]

    def endpoint(self, check, kind):
        return self.checks.get((check, kind))


def endpoint_from(url):
    if not isinstance(url, str) or len(url) > 240 or not url.startswith("https://"):
        raise ValueError("The profile requires dedicated HTTPS URLs")
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = parts.port
    except ValueError as exc:
        raise ValueError("The profile contains an invalid HTTPS URL") from exc
    labels = host.split(".")
    if (parts.netloc.lower() not in (host, f"{host}:443") or port not in (None, 443)
            or len(labels) < 2 or not all(HOST_LABEL.fullmatch(x) for x in labels)
            or labels[-1].isdigit() or host.endswith((".local", ".localhost"))
            or parts.query or parts.fragment or any(c in url for c in ("?", "#"))
            or not PATH.fullmatch(parts.path or "/") or ".." in parts.path.split("/")):
        raise ValueError("Use an ordinary HTTPS URL on port 443 without credentials or a query")
    return Endpoint(host, parts.path or "/")


def load_profile(path=None):
    source = Path(path) if path is not None else files("volunteer").joinpath("profile.json")
    with source.open("rb") as file:
        payload = file.read(8193)
    if len(payload) > 8192:
        raise ValueError("The diagnostic profile is too large")
    try:
        profile = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_fields)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Invalid JSON in diagnostic profile") from exc
    if not isinstance(profile, dict) or profile.keys() != {"id", "contact", "checks", "verification_url"}:
        raise ValueError("Invalid diagnostic profile")
    key = profile["id"]
    if not isinstance(key, str) or not PROFILE_ID.fullmatch(key):
        raise ValueError("Invalid diagnostic profile ID")
    contact = profile["contact"]
    if not isinstance(contact, str) or len(contact) > 160 or (contact and not MAIL.fullmatch(contact)):
        raise ValueError("Invalid submission email in diagnostic profile")
    checks = profile["checks"]
    if not isinstance(checks, dict) or not checks.keys() <= set(CHECKS):
        raise ValueError("Unknown diagnostic service in profile")
    endpoints = {}
    for check, definitions in checks.items():
        if not isinstance(definitions, dict) or not definitions.keys() <= set(KINDS):
            raise ValueError("Unknown diagnostic check in profile")
        for kind, url in definitions.items():
            endpoints[check, kind] = endpoint_from(url)
    verify = profile["verification_url"]
    if not isinstance(verify, str):
        raise ValueError("Invalid network lookup service in profile")
    lookup = endpoint_from(verify) if verify else None
    if lookup and lookup in endpoints.values():
        raise ValueError("Network verification needs its own URL")
    return Profile(key, contact, endpoints, lookup)
