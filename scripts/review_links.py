"""Follow references from selected published surveys and evaluations via OpenAlex."""

import datetime
import json
import time
from pathlib import Path
from urllib.parse import urlencode

from review_sources import fetch


def collect(root):
    cache = root / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    date = str(datetime.datetime.now(datetime.timezone.utc).date())
    log, records = [], {}

    def get(endpoint):
        url = "https://api.openalex.org/works" + endpoint
        body, code, cached = fetch(url, cache)
        if not cached:
            time.sleep(1.2)
        log.append(dict(url=url, date=date, status=code, source="OpenAlex", query=endpoint))
        return json.loads(body) if body else {}

    for doi in (
        "10.1515/popets-2016-0028",
        "10.1515/popets-2015-0009",
        "10.1145/3618257.3624817",
        "10.48550/arxiv.1412.7448",
    ):
        work = get("/https://doi.org/" + doi + "?select=id,referenced_works")
        if not work:
            continue
        refs = [r.split("/")[-1] for r in work["referenced_works"]]
        filters = ["cites:" + work["id"].split("/")[-1]]
        filters.extend("openalex_id:" + "|".join(refs[n : n + 50]) for n in range(0, len(refs), 50))
        for f in filters:
            for page in range(1, 11):
                doc = get(
                    "?"
                    + urlencode(
                        dict(filter=f, page=page, per_page=100, select="id,title,doi,publication_year")
                    )
                )
                if not doc:
                    break
                log[-1].update(
                    seed=doi, available=doc["meta"]["count"], returned=len(doc["results"]), page=page
                )
                for w in doc["results"]:
                    url = w["doi"] or w["id"]
                    item = records.setdefault(
                        url.lower(),
                        dict(url=url, title=w["title"] or "", year=w["publication_year"], queries=[]),
                    )
                    item["queries"].append(len(log) - 1)
                if page * 100 >= doc["meta"]["count"]:
                    break
    (root / "References.json").write_text(
        json.dumps(dict(log=log, records=list(records.values())), ensure_ascii=False, indent=2) + "\n"
    )
    print(len(log), len(records))


if __name__ == "__main__":
    collect(Path("var/review"))
