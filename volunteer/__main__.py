"""Command-line interface for a single volunteer diagnostic session."""

import argparse
import signal
import sys
from contextlib import contextmanager
from pathlib import Path

from . import networks
from .engine import Collector, has_proxy, optional_fields
from .profile import load_profile
from .report import REGIONS, report_json, save_report
from .strings import default_language, translate


def confirm(prompt, ask):
    return ask(prompt + " ").strip().casefold() in ("y", "yes", "ب", "بله", "آری")


@contextmanager
def stop_on_interrupt(cancelled):
    previous = signal.signal(signal.SIGINT, lambda *_: cancelled.set())
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


def start_session(profile, lang, output, ask=input, say=print, *, capture=None):
    def t(key):
        return translate(lang, key)

    for key in ("title", "intro", "privacy", "sharing", "offline_note"):
        say(t(key))
    say(f"{t('contact')}  {profile.contact}" if profile.contact else t("contact_missing"))
    if profile.checks:
        say(t("destinations"))
        for (check, kind), endpoint in profile.checks.items():
            say(f"  {t(check)} · {t(kind)}  {endpoint.url}")
    else:
        say(t("unconfigured"))
    if profile.verification:
        say(t("lookup_note"))
        say(f"{t('lookup')}  {profile.verification.url}")
    if not confirm(t("consent_prompt"), ask):
        say(t("discarded"))
        return 0

    collector = Collector(profile)
    proxy = bool(profile.checks) and has_proxy()
    if proxy:
        say(t("proxy"))
    online = bool(profile.checks) and not proxy and confirm(t("choose_online"), ask)
    if online and profile.verification and confirm(t("choose_lookup"), ask):
        say(t("verifying"))
        with stop_on_interrupt(collector.cancelled):
            verification = collector.verify()
        if collector.cancelled.is_set():
            online = False
        elif verification.status == "unavailable":
            say(t("verify_unavailable"))
            online = confirm(t("continue_prompt"), ask)

    def progress(check, kind):
        say(f"{t(check)} · {t(kind)}")

    with stop_on_interrupt(collector.cancelled):
        report = collector.collect(online, progress)
    say(f"{t('network_status')}  {t(report['verification'])}")
    if collector.network.provider:
        say(f"{t('lookup_provider')}  {collector.network.provider}")

    while True:
        choice = ask(t("provider_prompt") + "\n> ").strip()
        reported_isp = networks.choose_provider(choice)
        provider = choice.upper() if networks.ASN.fullmatch(choice.upper()) and not reported_isp else ""
        if not choice or provider or reported_isp or choice == "-" and collector.network.provider:
            break
        say(t("invalid_provider"))
    observed = ""
    if collector.network.provider and (choice == "-" or confirm(t("share_lookup"), ask)):
        observed = collector.network.provider
    say(" / ".join(REGIONS))
    while True:
        choice = ask(t("region_prompt") + "\n> ").strip()
        location = networks.choose_location(choice)
        if not choice or location:
            break
        say(t("invalid_region"))
    packet_summary = None
    if capture:
        try:
            packet_summary = collector.packet_summary(capture)
        except (OSError, ValueError):
            say(t("capture_unavailable"))
    report = optional_fields(report, provider=provider, source="self-reported", reported_isp=reported_isp,
                             observed_asn=observed, region=location if location in REGIONS else "",
                             province=location if location.startswith("ir-") else "", packet_summary=packet_summary)
    say(t("review"))
    say(t("details"))
    say(report_json(report))
    if not confirm(t("save_prompt"), ask):
        say(t("discarded"))
        return 0
    filename = Path(output or ask(t("path_prompt") + " ").strip() or "filtering-report.zip")
    if filename.suffix.lower() != ".zip":
        filename = filename.with_name(filename.name + ".zip")
    try:
        save_report(report, filename)
    except (OSError, ValueError):
        say(t("save_error"))
        return 1
    say(t("saved"))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare a local volunteer diagnostic ZIP")
    parser.add_argument("--language", choices=("en", "fa"), default=default_language())
    parser.add_argument("--profile", type=Path, help="Use an organizer-provided HTTPS diagnostic profile")
    parser.add_argument("--output", help="Set the ZIP location. Saving still requires consent.")
    parser.add_argument("--capture", type=Path, help="Analyze a saved capture of this session locally")
    parser.add_argument("--list-providers", action="store_true", help="List named providers without running a check")
    parser.add_argument("--list-locations", action="store_true", help="List regions and province codes without running a check")
    args = parser.parse_args(argv)
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if args.list_providers or args.list_locations:
        data = networks.catalog()
        records = data["providers"] if args.list_providers else data["regions"] | data["provinces"]
        for key, item in records.items():
            print(f"{key}  {item[args.language]}")
        return 0
    try:
        profile = load_profile(args.profile)
    except (OSError, ValueError):
        print(translate(args.language, "profile_error"), file=sys.stderr)
        return 1
    try:
        return start_session(profile, args.language, args.output, capture=args.capture)
    except (EOFError, KeyboardInterrupt):
        print("\n" + translate(args.language, "discarded"))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
