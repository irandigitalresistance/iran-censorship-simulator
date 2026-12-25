"""Public bibliography search. Host only. Never fetch or execute candidate software."""

import argparse
import datetime
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import urlencode

QUERIES = {
    "GitHub": [
        "topic:xray-panel",
        '"xray panel" in:description',
        "topic:3x-ui",
        "topic:v2ray-panel",
        '"xray-core" panel language:Go',
        '"xray-core" panel language:Python',
        '"پنل" xray',
        '"панель" xray',
        "Xray 面板",
        "topic:pluggable-transports",
        "topic:censorship-resistance",
        "topic:dns-over-quic",
        "topic:encrypted-client-hello",
        "topic:oblivious-doh",
        "topic:masque",
        "topic:domain-fronting",
        "topic:tor-transport",
        '"censorship resistance" archived:true',
        "topic:v2ray-core",
        "topic:shadowsocks library",
        "topic:wireguard library",
        "topic:censorship-circumvention archived:true",
        "topic:openvpn library",
        "topic:ipfs library",
        "topic:snowflake tor",
    ],
    "OpenAlex": [
        "internet censorship circumvention",
        "network censorship resistance systems",
        "censorship pluggable transports",
        "censorship internet Iran",
        "domain fronting TLS",
        "refraction networking censorship",
        "network censorship anonymous communication",
        "encrypted DNS accessibility censorship",
        "internet censorship surveys",
        "SNI censorship",
    ],
    "Crossref": [
        "domain fronting censorship",
        "censorship resistance systems",
        "censorship circumvention Iran",
        "pluggable transports",
    ],
    "Google Scholar": ["network censorship circumvention survey"],
    "Semantic Scholar": ["censorship resistance"],
    "arXiv": ['all:"censorship circumvention"'],
}
URLS = {
    "GitHub": "https://api.github.com/search/repositories",
    "OpenAlex": "https://api.openalex.org/works",
    "Crossref": "https://api.crossref.org/works",
    "Google Scholar": "https://scholar.google.com/scholar",
    "Semantic Scholar": "https://api.semanticscholar.org/graph/v1/paper/search",
    "arXiv": "https://export.arxiv.org/api/query",
}


def search_url(index, query, page):
    params = {
        "GitHub": dict(q=query, per_page=100, page=page),
        "OpenAlex": dict(search=query, per_page=100, page=page, select="id,title,doi,publication_year"),
        "Crossref": dict(
            **{"query.title": query}, rows=100, offset=(page - 1) * 100, select="title,DOI,issued"
        ),
        "Google Scholar": dict(q=query),
        "Semantic Scholar": dict(query=query, limit=100),
        "arXiv": dict(search_query=query, max_results=100),
    }
    return URLS[index] + "?" + urlencode(params[index])


def fetch(url, cache):
    path = cache / hashlib.sha256(url.encode()).hexdigest()
    if not path.exists():
        p = subprocess.run(
            [
                "curl",
                "-q",
                "--max-time",
                "25",
                "--max-filesize",
                "6000000",
                "-sS",
                "-w",
                "\n%{http_code}",
                url,
            ],
            capture_output=True,
        )
        body, _, code = p.stdout.rpartition(b"\n")
        if code != b"200" or p.returncode:
            return None, code.decode() or "failed", False
        path.write_bytes(body)
        return body, "200", False
    return path.read_bytes(), "200", True


def parse(index, body):
    if index == "arXiv":
        import xml.etree.ElementTree as ET

        tree = ET.fromstring(body)
        rows = [
            (
                e.findtext("{*}id").replace("http:", "https:"),
                e.findtext("{*}title"),
                e.findtext("{*}published")[:4],
            )
            for e in tree.findall("{*}entry")
        ]
        return int(tree.findtext("{*}totalResults")), rows
    if index == "Google Scholar":
        return None, []
    obj = json.loads(body)
    if index == "GitHub":
        return obj["total_count"], [
            (
                r["html_url"],
                r["full_name"],
                r["created_at"][:4],
                r["language"],
                (r["license"] or {}).get("spdx_id"),
                r["archived"],
                r["fork"],
            )
            for r in obj["items"]
        ]
    if index == "OpenAlex":
        return obj["meta"]["count"], [
            (r["doi"] or r["id"], r["title"], r["publication_year"]) for r in obj["results"]
        ]
    if index == "Crossref":
        m = obj["message"]
        return m["total-results"], [
            ("https://doi.org/" + r["DOI"], (r.get("title") or [""])[0], r["issued"]["date-parts"][0][0])
            for r in m["items"]
            if r["issued"]["date-parts"][0]
        ]
    return obj["total"], [
        ("https://www.semanticscholar.org/paper/" + r["paperId"], r["title"], r.get("year"))
        for r in obj["data"]
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", choices=QUERIES)
    parser.add_argument("--out", type=Path, default=Path("var/review"))
    parser.add_argument("--pages", type=int, default=1, choices=range(1, 11))
    args = parser.parse_args()
    idx = args.index
    cache = args.out / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    records, log = {}, []
    for q in QUERIES[idx]:
        for page in range(1, args.pages + 1):
            url = search_url(idx, q, page)
            body, code, cached = fetch(url, cache)
            total, rows = None, []
            try:
                if body:
                    total, rows = parse(idx, body)
                    if total is None:
                        code = "manual review required"
                    elif idx == "GitHub" and json.loads(body)["incomplete_results"]:
                        code = "incomplete"
            except (ValueError, TypeError, KeyError, IndexError):
                code = "unparsed"
            log.append(
                dict(
                    source=idx,
                    query=q,
                    url=url,
                    page=page,
                    date=str(datetime.datetime.now(datetime.timezone.utc).date()),
                    status=code,
                    available=total,
                    returned=len(rows),
                )
            )
            print(idx, q, page, code, len(rows), total, flush=True)
            for url, title, year, *rest in rows:
                if not title or not url.startswith("https://"):
                    continue
                r = records.setdefault(
                    url.lower(), dict(url=url, title=" ".join(title.split()), year=year, queries=[])
                )
                r["queries"].append(len(log) - 1)
                if rest:
                    r.update(zip(("language", "license", "archived", "fork"), rest))
                else:
                    r["relevant_title"] = bool(
                        re.search(
                            "censor|pluggable transport|refraction network|domain fronting|decoy routing|snowflake|tor bridge|circumvent|blocking.resistan",
                            title,
                            re.I,
                        )
                    )
            (args.out / (idx + ".json")).write_text(
                json.dumps(dict(log=log, records=list(records.values())), ensure_ascii=False, indent=2) + "\n"
            )
            if not cached:
                time.sleep(6.5 if idx == "GitHub" else 1.5)
            if code != "200" or not rows or total <= page * 100:
                break


if __name__ == "__main__":
    main()
