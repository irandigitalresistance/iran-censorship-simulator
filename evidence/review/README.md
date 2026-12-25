# Source review and validation

Snapshot dated 24 December 2026. **The review remains open.** The inventory contains 2,855 distinct search URLs plus 50 additional project seeds. A search result can be a paper, documentation, a wrapper, an unrelated project or a duplicate implementation. The 2,905 indexed records do not represent 2,905 methods.

## What was checked

| Unit | Coverage | What it establishes |
| --- | ---: | --- |
| Method descriptions | 67 | The 54 historical entries keep their IDs. Thirteen additional entries have source links and no inferred Iranian outcomes. |
| [Project seeds](../access-methods/projects.json) | 53 | Public repository revision, method relationships, metadata and license where identified |
| [Static source checks](../access-methods/source-checks.json) | 53 | A pinned build file for 44 projects and a README for nine. Each record includes a file digest. |
| [Go dependency checks](modules.json) | 147 | 65 declared a matching engine, 62 had no matching declaration, 20 lacked a retrievable root manifest. This sample overlaps the project seeds. |
| Installed network engine | 1 | The existing Xray-core 26.11.9 image, with four synthetic paths plus a direct control |
| [Linked reading notes](studies.json) | 22 | 27 publication records associated with 18 catalog methods |
| Evidence checklists | 67 | [Nine research designs](../../extensions/papers/manifest.json) and [58 other methods](../../extensions/observations/manifest.json) have individual observation criteria. A checklist does not run the implementation. |
| Offline delivery models | 2 | [Collage](model-63.json) and [SWEET](model-64.json) illustrate a sequence of dependencies under synthetic delays and interruptions. |

For example, the pinned [3x-ui manifest](https://github.com/MHSanaei/3x-ui/blob/eda491a203aba219cb4591ed9d6aaf207cf4b4f3/go.mod) declares Xray-core. The [project documentation](https://github.com/MHSanaei/3x-ui/blob/main/docs/content/docs/en/guide/index.mdx) describes a management panel. The running image is pinned separately in the [Dockerfile](../../Dockerfile). No execution of the panel or the 53 upstream source revisions is claimed. The module check reads root declarations only. Some panels invoke external programs without a module dependency.

## Search and screening

[Search log](searches.json) · [Candidate index](leads.json) · [Historical evidence](../access-methods/iran-results.md)

The starting set combines the six historical method families, public source links, related tools and academic references. Queries covered English, Persian, Chinese and Russian terms and included archived projects. The log stores the original query URL, UTC date, page, returned count and status. Each candidate points to the zero-based query indexes that found it.

| Source | Requests in snapshot | Rows returned |
| --- | ---: | ---: |
| GitHub repository search | 32 | 1,580 |
| OpenAlex including reference and citation lookups | 25 | 1,492 |
| Crossref | 4 | 400 |
| arXiv | 1 | 29 |
| Google Scholar | 1 | HTTP 403 |
| Semantic Scholar | 1 | HTTP 429 |

The 3,501 returned rows reduced to 2,855 URL keys after merging repeated results. The index contains 1,499 repository hits and 1,356 scholarly records. The title screen retained 672 paper leads and kept 684 other records available for later review. It can miss relevant work and include false positives. Different IDs for the same article or fork can survive URL matching.

The [reading notes](studies.json) link selected records by URL and preserve their original title classifications. Ten of the 27 linked records fell outside the title screen, including the [SWEET preprint](https://arxiv.org/abs/1211.3191). The groups are bibliographic associations. They do not imply that different editions have identical code or results. The notes distinguish [transport performance](https://arxiv.org/abs/2309.14856), [resolver accessibility](https://arxiv.org/abs/2202.00663) and [one-sided connection measurements](https://doi.org/10.1145/3708821.3733879) from evidence of successful page delivery.

The broad academic queries sampled the first 100 results per query. The [citation pass](../../scripts/review_links.py) followed references and citations for four seeds, including [SoK](https://doi.org/10.1515/popets-2016-0028), [domain fronting](https://doi.org/10.1515/popets-2015-0009), [PTPerf](https://doi.org/10.1145/3618257.3624817) and the [pluggable transport review](https://arxiv.org/abs/1412.7448). Repository metadata and root manifests leave source equivalence, release history, mirrors and the contents of many repositories unresolved. A missing license remains unknown. Redistribution requires separate review.

**Completion rule.** Count two complete consecutive rounds with no new method or distinct implementation after the initial sweep. A discovery resets the count. Failed or truncated searches cannot count toward it. Neither round has been established here. An implementation needs its own build and settings record, or evidence of equivalence, before any compatibility claim. Retain conflicting field observations and leave unmatched conditions unknown. [PRISMA-S](https://www.prisma-statement.org/prisma-search) informed the log design.

## Reproduce the inventory

These optional host tools read public metadata over HTTPS. They run separately from the isolated lab. They never install candidate software. The default cache and new indexes stay under the ignored `var/` directory. Preserve the old directory or choose a fresh cache when updating a snapshot. Search service rankings and branch tips change over time.

~~~sh
python3 scripts/review_sources.py GitHub --pages 4
python3 scripts/review_sources.py OpenAlex
python3 scripts/review_sources.py Crossref
python3 scripts/review_sources.py arXiv
python3 scripts/review_links.py
python3 scripts/review_index.py
python3 scripts/review_builds.py --out var/review-index/source-checks.json
~~~

`review_sources.py` also records attempts for indexes that require manual access. A refusal or quota response stays in the log. The Go review uses `python3 scripts/review_modules.py` against the saved lead list and refreshes `modules.json`. Inspect the changes before replacing any snapshot. The test in [test_comparisons.py](../../tests/test_comparisons.py) checks the source counts, identities, models and extension approval.

## Results from the isolated lab

All 57 local tests passed, including exercises for the 67 checklists with positive, absent and unknown inputs. The browser suite verified coverage filters, paper links, saved views and the existing dashboard workflows. All 18 containers passed routing, egress and applicable DNS checks.

The scheduler test enumerated 100 logical paths across 20 conditions and five repetitions. All 10,000 keys were unique. This tested the batch partitioner only. The runtime experiments below used the installed engine.

The [validation output](validation.json) uses the same ten stages, five paths and response criterion throughout. The direct path and the baseline and recovery stages are included. A failed request under a restriction can be the expected result of the experiment.

| Repetitions | Requests | Passed | Failed | Missing or excluded |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 50 | 35 | 15 | 0 |
| 5 | 250 | 175 | 75 | 0 |
| 10 | 500 | 350 | 150 | 0 |

All three ZIP exports were read back. The tests compared every request ID, the summary, the full packet file checksums and a trace sample per repetition. The 500-check case exposed an incomplete ZIP after a filesystem listing error. Export now checks the manifest before streaming and verifies segment hashes. The CLI rejects unfinished ZIP files.

A four-batch run completed with 20 experimental trials across the four paths. A controlled stop preserved ten valid experimental checks and resumed the outstanding work with fresh controls. A separate controller restart preserved four checks and completed all ten experimental trials on two selected paths. The combined results exclude control traffic to keep retries from inflating the denominator.

The separate 18-container project had a configured allocation of 1,022 MiB and two CPUs. The largest of five Docker samples during the ten-repetition run was about 422 MiB of memory. The highest sampled CPU reading was 0.2854 cores. These samples exclude Docker's VM, browser, research tools and optional workers. They do not establish peak resource use under other loads.

Recheck complete recordings by passing their local IDs to `python3 tests/research_recordings.py --port PORT RUN_ID ...`. This reads existing recordings and creates temporary verification ZIPs. No personal data, raw captures or local run IDs are included in this report.
