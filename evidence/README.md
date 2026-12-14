# Research evidence and authorized host imports

The lab compares observable network behavior at specific observation points. A missing reply in an endpoint recording can indicate an incomplete exchange. It cannot establish where it stopped or which private rule caused it. The lab’s own decisions are known because the fixtures and routers report them.

## Public references

- Paderborn University published packet recordings from its study of the June 2025 Iranian internet shutdown. The study used one observation point in Iran and one outside. Its second sampling period has a gap. The recordings support individual observations about DNS and web traffic. The nine simulated clients illustrate comparisons across providers and regions. [Study](https://www.petsymposium.org/foci/2026/foci-2026-0016.php) · [Packet archive](https://github.com/UPB-SysSec/InsightsIntoAnIranianInternetShutdownPcaps)
- A 2025 companion study published Iran-related captures of encrypted connection experiments. The authors documented replacement of their measurement addresses. The evidence can show visible connection stages and does not identify the software running inside the network. [Study](https://www.petsymposium.org/foci/2025/foci-2025-0016.php) · [Packet archive](https://github.com/UPB-SysSec/EchCensorshipResults)
- OONI and partners reported separate regional outages, mobile outages and service restrictions in 2022. IODA documented continued domestic access for many users in the 2019 blackout. These reports inform the outage and domestic-access scenarios. Fresh domestic DNS during a real outage remains dependent on the place and incident observed. [2022 report](https://ooni.org/post/2022-iran-technical-multistakeholder-report/) · [2019 report](https://ioda.inetintel.cc.gatech.edu/reports/irans-nation-wide-internet-blackout-measurement-data-and-technical-observations/)
- IRBlock supplies dated measurement results. They give evidence of reported DNS and HTTP behavior across networks with limits on the researchers’ view. Lab policies remain illustrative wherever the public evidence cannot establish a match. [Research archive](https://zenodo.org/records/15572895)

## Import another source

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
| origin | public or authorized-host |
| citation | HTTPS source for a public recording. For a private recording this can be empty. |
| observed_at | Date, time or approximate interval supported by the recording |
| vantage | Anonymous description of the observation point |
| scope | Input window and comparison the recording supports |
| limitations | Capture gaps, redactions, absent controls and unsupported conclusions |
| usage | Basis for local analysis and any redistribution constraints |
| capture_sha256 | SHA-256 of the original observed file |
| rea_evidence_id | Identifier from the REA result |
| observations | One to twenty descriptions of visible events |

The importer stores only the manifest locally. It uses the hostname in a citation as documentation and does not fetch it. Raw captures remain outside the running topology. Use the same format after acquiring an authorized host recording through your own approved access. A future connector can hand off saved observations at this boundary while the application’s scenario controls remain limited to the synthetic network.

To list the sources, open **Research evidence** in the dashboard. Importing the same manifest again has no effect. Use a new source identifier for a revised file. Existing laboratory recordings and imported observations retain their own provenance.
