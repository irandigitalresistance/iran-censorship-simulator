"""Resolve a report's provider attribution without discarding either source."""

from volunteer import networks


def identify(report, decision=None):
    observed = report.get("observed_asn")
    legacy = report.get("provider")
    if report.get("provider_source") == "lookup":
        observed = observed or legacy
        legacy = None
    reported = report.get("reported_isp")
    named = networks.choose_provider(reported) if reported else None
    declared = networks.provider_for_asn(legacy) if legacy else None
    observed_network = networks.provider_for_asn(observed) if observed else None
    information = {"reported_isp": reported, "observed_asn": observed, "reported_asn": legacy}
    if decision == "unresolved":
        return information | {"state": "conflict", "provider": None}
    if decision == "exclude":
        return information | {"state": "excluded", "provider": None}
    if decision:
        return information | {"state": "reviewed", "provider": decision}
    choice = named or declared
    if (choice and observed and choice != observed_network or
            named and legacy and declared != named):
        return information | {"state": "conflict", "provider": None}
    if choice:
        return information | {"state": "matched" if observed_network else "self-reported", "provider": choice}
    if observed_network:
        return information | {"state": "observed-asn", "provider": observed_network}
    if observed or legacy or reported:
        return information | {"state": "unknown-network", "provider": None}
    return information | {"state": "unspecified", "provider": None}


def separate(peer):
    return peer["state"] in ("conflict", "excluded", "unknown-network", "duplicate")
