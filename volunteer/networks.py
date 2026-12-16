"""Versioned provider and location names shared by the lab and diagnostics."""

import json
import re
from functools import lru_cache
from pathlib import Path

ASN = re.compile(r"AS[1-9][0-9]{0,9}", re.ASCII)


@lru_cache(maxsize=1)
def catalog():
    return json.loads(Path(__file__).with_name("networks.json").read_text(encoding="utf-8"))


def provider(key):
    if not isinstance(key, str):
        return None
    data = catalog()
    if key in data["providers"]:
        return data["providers"][key]
    if ASN.fullmatch(key.upper()) and key.startswith("as"):
        number = int(key[2:])
        if number in data["registered_asns"] or number in data["historic_asns"]:
            access = "registry only" if number in data["registered_asns"] else "historical study"
            return {"en": key.upper(), "fa": key.upper(), "access": access,
                    "asns": [key.upper()], "aliases": []}
    return None


def provider_for_asn(number):
    matches = [key for key, record in catalog()["providers"].items() if number in record["asns"]]
    if len(matches) == 1:
        return matches[0]
    if not matches and provider(number.lower()):
        return number.lower()
    return None


def location(key):
    if not isinstance(key, str):
        return None
    return catalog()["regions"].get(key) or catalog()["provinces"].get(key)


def choose_provider(value):
    value = value.strip().casefold()
    if ASN.fullmatch(value.upper()):
        return provider_for_asn(value.upper()) or ""
    if provider(value):
        return value
    matches = [key for key, record in catalog()["providers"].items()
               if value in {item.casefold() for item in (record["en"], record["fa"], *record["aliases"])}]
    return matches[0] if len(matches) == 1 else ""


def choose_location(value):
    value = value.strip().casefold()
    if location(value):
        return value
    data = catalog()
    return next((key for key, record in (data["regions"] | data["provinces"]).items()
                 if value in (record["en"].casefold(), record["fa"].casefold())), "")
