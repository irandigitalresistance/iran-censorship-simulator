# Research evidence and authorized host imports

The lab compares observable network behavior at specific observation points. A missing reply in an endpoint recording can indicate an incomplete exchange. It cannot establish where it stopped or which private rule caused it. The lab’s own decisions are known because the fixtures and routers report them.

## Public references

The [Iran access-method review](access-methods/iran-results.md) covers 54 published methods. It links individual findings to their sources and includes [provider counts](access-methods/iran-provider-results.csv), [outage windows](access-methods/iran-event-windows.csv) and [sampling limits](access-methods/iran-samples.md).

- Paderborn University published packet recordings from its study of the June 2025 Iranian internet shutdown. The study used one observation point in Iran and one outside. Its second sampling period has a gap. The recordings support individual observations about DNS and web traffic. The nine simulated clients illustrate comparisons across providers and regions. [Study](https://www.petsymposium.org/foci/2026/foci-2026-0016.php) · [Packet archive](https://github.com/UPB-SysSec/InsightsIntoAnIranianInternetShutdownPcaps)
- A 2025 companion study published Iran-related captures of encrypted connection experiments. The authors documented replacement of their measurement addresses. The evidence can show visible connection stages and does not identify the software running inside the network. [Study](https://www.petsymposium.org/foci/2025/foci-2025-0016.php) · [Packet archive](https://github.com/UPB-SysSec/EchCensorshipResults)
- OONI and partners reported separate regional outages, mobile outages and service restrictions in 2022. IODA documented continued domestic access for many users in the 2019 blackout. These reports inform the outage and domestic-access scenarios. Fresh domestic DNS during a real outage remains dependent on the place and incident observed. [2022 report](https://ooni.org/post/2022-iran-technical-multistakeholder-report/) · [2019 report](https://ioda.inetintel.cc.gatech.edu/reports/irans-nation-wide-internet-blackout-measurement-data-and-technical-observations/)
- IRBlock supplies dated measurement results. They give evidence of reported DNS and HTTP behavior across networks with limits on the researchers’ view. Lab policies remain illustrative wherever the public evidence cannot establish a match. [Research archive](https://zenodo.org/records/15572895)

## Import a reviewed public source

Use an already collected and authorized capture. The import expects a JSON object using the schema filtering-evidence/v1. Give each source a stable anonymous identifier. Record the place in the network where it was observed as precisely as authorization and privacy permit. Preserve the beginning and end of each available measurement interval, especially when describing timing or a missing response.

Run the offline REA helper first. It produces an evidence identifier and a SHA-256 digest. Add them to the manifest. The optional file arguments verify the association locally.

~~~sh
python3 scripts/inspect_capture.py /absolute/path/to/recording.pcap var/research/reference.rea.json
python3 -m lab evidence /absolute/path/to/manifest.json --capture /absolute/path/to/recording.pcap --rea-report var/research/reference.rea.json
~~~

| Field | Value |
| --- | --- |
| schema | filtering-evidence/v1 |
| id | Unique lowercase filename identifier, up to 56 characters |
| title | Short name for the recording or observation |
| origin | public for the reference catalog. Use authorized-host for private review. |
| citation | HTTPS source for a public recording. For a private recording this can be empty. |
| observed_at | Date, time or approximate interval supported by the recording |
| vantage | Anonymous description of the observation point |
| scope | Input window and comparison the recording supports |
| limitations | Capture gaps, redactions, absent controls and unsupported conclusions |
| usage | Basis for local analysis and any redistribution constraints |
| capture_sha256 | SHA-256 of the original observed file |
| rea_evidence_id | Identifier from the REA result |
| observations | One to twenty descriptions of visible events |

The importer stores only the manifest locally. It uses the hostname in a citation as documentation and does not fetch it. Raw captures remain outside the running topology. For a privately held authorized recording, set the origin to `authorized-host` and use the host review command. It verifies the recording and REA digest locally, then imports the manifest into the private store. Add the report ID when the recording covers the same session.

~~~sh
python3 -m lab review capture /absolute/path/to/manifest.json \
  --capture /absolute/path/to/recording.pcap \
  --rea-report var/research/reference.rea.json \
  --report REPORT_ID
python3 -m lab review captures
~~~

The report link is optional. The private store expires capture manifests after 30 days or when the linked report expires, whichever is earlier. It leaves local source files and full analysis output under the analyst’s control. Keep private captures, manifests and REA output outside public or build paths.

To list the sources, open **Research evidence** in the dashboard. Importing the same manifest again has no effect. Use a new source identifier for a revised file. Existing laboratory recordings and imported observations retain their own provenance.

## Provider evidence

The named operator mappings in [the catalog](../volunteer/networks.json) cover 51 organizations identified by public registry and research sources. The catalog separately records 862 ASNs in the RIPEstat country snapshot and 59 ASNs listed in OONI’s 2014–17 study. Some owners are infrastructure organizations. An ASN alone does not identify a subscriber’s retail provider or location. The catalog links to the source used for the 31 province identifiers. Its five regional groupings are simulation choices. [RIPEstat country resources](https://stat.ripe.net/docs/data-api/api-endpoints/country-resource-list) · [OONI’s Iran study](https://ooni.org/post/iran-internet-censorship/)

The [provider evidence file](../lab/provider_evidence.json) records dated DNS, TCP and TLS outcomes for one website, a comparison of DNS over TLS, and a limited RIPE Atlas context sample. For the Atlas sample, existing measurement 1001 was read for 8 May 2025 UTC. Public IPv4 probes listed for each ASN at retrieval supplied the selected results. The table counts Atlas results and takes the median of those that carry an average round-trip time. No probe identifiers or addresses are included. An empty sample means the query found no matching records.
