"""Reviewed public observations and the local fixtures that illustrate them."""

import json
from functools import lru_cache

from volunteer import networks

from .common import PROJECT


@lru_cache(maxsize=1)
def evidence():
    return json.loads((PROJECT / "provider_evidence.json").read_text(encoding="utf-8"))


def source_for(case):
    return evidence()["sources"][case["source"]]


def presets():
    for case in evidence()["cases"]:
        source = source_for(case)
        method_groups = {}
        observations = [row | {"provider_name": networks.provider(row["provider"])["en"]}
                        for row in case["observations"]]
        for row in observations:
            if row.get("method"):
                method_groups.setdefault(row["method"], []).append(f"isp:{row['provider']}")
        yield {
            "id": f"profile-{case['id']}", "kind": "provider-profile", "title": case["title"],
            "description": case["description"], "version": evidence()["version"],
            "evidence": case | {"publication": source, "observations": observations},
            "steps": [{"label": case["title"], "seconds": 12, "rules": [
                {"id": method, "site": case["local_site"], "clients": sorted(selectors)}
                for method, selectors in method_groups.items()
            ]}],
        }


def history(incidents):
    """Mark the documented scope independently from each local fixture."""
    groups = {
        "messaging-2018": (
            ("31 December · MCI failed", ("mci",), ("irancell",), "2017-12-31"),
            ("1 January · MCI and Pars Online failed", ("mci", "pars-online"), ("irancell",), "2018-01-01"),
            ("2 January · All three tested networks failed", ("mci", "pars-online", "irancell"), (), "2018-01-02"),
        ),
        "mobile-2022": (
            ("First evening interruption", ("mci", "irancell", "rightel"), ("tci",), "Recurring evenings"),
            ("Daytime interval", (), ("tci",), "Between the interruptions"),
            ("Another evening interruption", ("mci", "irancell", "rightel"), ("tci",), "Recurring evenings"),
        ),
        "address-family-2022": (
            ("IPv6 comparison on Irancell", ("irancell",), (), "22 September–2 October 2022"),
        ),
        "dot-2020": (
            ("Compare secure DNS setup", ("mci", "irancell", "shatel", "tci"), (), "29–30 May 2020"),
        ),
        "dns-2024": (
            ("Unexpected DNS answer on the TCI comparison", ("tci",), (), "15 November 2024"),
        ),
        "messaging-2025": (
            ("Secure setup times out on the measured networks", ("mci", "tci"), (), "June 2025"),
        ),
        "september-2026": (
            ("Unexpected DNS answer on the TCI comparison", ("tci",), (), "15 September 2026"),
        ),
    }
    for incident in incidents:
        key = incident["id"]
        plan = list(incident["steps"])
        mode = "illustrative"
        limits = incident["limits"]
        variant = plan[:]
        if key in groups:
            mode = "documented-scope"
            for index, (label, affected, controls, date) in enumerate(groups[key]):
                old = plan[index]
                rules = old["rules"]
                if key in ("dns-2024", "september-2026"):
                    rules = [{"id": "dns-wrong", "clients": ["isp:tci"]}]
                if key == "messaging-2025":
                    rules = [{"id": "tls-timeout", "clients": ["isp:mci", "isp:tci"]}]
                plan[index] = old | {
                    "label": label, "observed_date": date, "observed_providers": list(affected),
                    "comparison_providers": list(controls), "coverage": "documented networks",
                    "rules": [r | {"clients": [f"isp:{item}" for item in affected]} for r in rules],
                }
            limits = {
                "messaging-2018": "A date describes the observation. The lab uses a local connection timeout to represent the interruption.",
                "mobile-2022": "Local route changes approximate recurring mobile disruptions. TCI provided an aggregate fixed-line comparison.",
                "address-family-2022": "The lab uses a labeled IPv4 UDP exchange to illustrate the reported difference. It does not measure IPv6.",
                "dot-2020": "All four networks returned a mix of results across resolvers. The run reproduces one example interruption.",
                "dns-2024": "The TCI reference concerns DNS. The HTTP comparison stays available as a hypothetical variant.",
                "messaging-2025": "The lab withholds its own TLS reply after ClientHello to reproduce the reported timeout.",
                "september-2026": "The named provider comparison covers DNS. The additional HTTP and TLS effects are hypothetical for these clients.",
            }[key]
        elif key in ("kurdistan-2022", "khuzestan-2022"):
            mode = "documented-location"
            place = "ir-12" if key.startswith("kurdistan") else "ir-06"
            plan = [step | {"observed_location": place, "coverage": "provincial indicators",
                     "rules": [rule | {"clients": [f"province:{place}"]} for rule in step["rules"]]}
                    for step in plan]
            limits = "The source describes a province-wide change in aggregate indicators. The local rule illustrates that change without assigning it to specific providers."
        elif key == "november-2019":
            mode = "illustrative-national"
            limits += " The all-client rule illustrates the reported nationwide scale. It does not represent full measurement coverage."
            plan = [step | {"rules": [rule for rule in step["rules"] if rule["clients"] == ["all"]]}
                    for step in plan]
        elif key == "january-2026":
            mode = "documented-scope"
            plan[0] = plan[0] | {"label": "HTTP/3 decline on Irancell", "observed_date": "Early January",
                        "observed_providers": ["irancell"],
                        "rules": [{"id": "quic-example", "clients": ["isp:irancell"]}]}
            plan[1] = plan[1] | {"label": "HTTP/3 decline on TCI", "observed_date": "Early January",
                        "observed_providers": ["irancell", "tci"],
                        "rules": [{"id": "quic-example", "clients": ["isp:irancell", "isp:tci"]}]}
            plan[2] = plan[2] | {"observed_date": "8 January", "coverage": "National observation. Simulated nationwide scope"}
            plan[3] = plan[3] | {"label": "First recovery signals", "observed_date": "18 January", "rules": []}
            plan[4] = plan[4] | {"label": "Further recovery signals", "observed_date": "24 and 27 January", "rules": []}
        elif key in ("june-2025", "may-2026", "quic-2022"):
            mode = "illustrative-national"
            plan = [step | {"rules": [rule for rule in step["rules"] if rule["clients"] == ["all"]]}
                    for step in plan]
        else:
            plan = [step | {"label": "Coverage unknown · " + step["label"], "rules": []} for step in plan]
        yield incident | {"steps": plan, "variant_steps": variant if variant != plan else [],
                          "evidence_mode": mode, "limits": limits, "version": evidence()["version"]}
