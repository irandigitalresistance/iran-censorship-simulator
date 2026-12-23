# Iran measurement notes and provider counts

[All 54 findings](iran-results.md) · [Download the provider table](iran-provider-results.csv) · [Historical background](iran-evidence.md)

A result such as **58/58** means 58 records met the criterion out of 58 eligible records. One probe can supply many records. A successful DNS lookup, a Tor bootstrap and a page fetch answer different questions. **0/19** means none of 19 met the criterion. **—** means no eligible measurement. **n/a** means the test was outside this review's sampling window.

## Reading the provider table

The [CSV](iran-provider-results.csv) contains **869 rows across 62 autonomous system numbers (ASNs)** for nine of the 54 methods. It preserves 81,958 raw-record outcomes and 712 historical web classifications in separate rows. The other methods draw on the papers, service reports and firsthand accounts in the [method review](iran-results.md). A missing combination of method, date and provider has no result in this sample.

- Filter by `method_id`, then `asn` and the inclusive UTC dates. Keep `variant` and `positive_criterion` visible. Rows for the 2017 web test span a calendar year. Each other row covers one day. `period_context` describes the broader event. It cannot establish the restriction in force for a particular request.
- All rows have OONI probe country **IR**. The tables below use only ASNs with **IR** registry labels, including hosted, academic and institutional networks. There are 56 such ASNs across all periods. The AS identifies a network seen by the measurement system. It can differ from a subscriber's last-mile operator. The recorded data do not establish an individual, province, SIM or access technology.
- Display labels come from the [lab provider list](../../volunteer/networks.json) and [RIPE's AS name list](https://ftp.ripe.net/ripe/asnames/asn.txt) at review time. Registry country and ownership can change. Four ASNs carry foreign labels (AS9009, AS24940, AS59580 and AS142578). AS15696 and AS50591 lack a verified current label here. All six remain in the CSV for audit. The 12 January 2026 records came entirely from AS9009. Attributing those results to a domestic carrier would be misleading.
- The dates were selected to compare periods of disruption, partial recovery and other available test days. They are a sample. Uploads require connectivity, and failed or delayed uploads are particularly likely during outages. Differences in users, test versions, time of day and destination mix can change the results. Treat the counts as historical observations, never as current availability forecasts or a ranking.

## Selected days on IR-registered networks

| Date (UTC) | Period context | DoT | DoH | ECH | Psiphon | Tor direct | Snowflake | OpenVPN |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022-09-16 | Early protest period, before the escalation in resolver filtering | 665/5,350 | 3,976/8,410 | n/a | 210/231 | 50/105 | 101/108 | — |
| 2022-09-24 | Mobile curfews and increased resolver filtering | 236/9,258 | 1,588/14,350 | n/a | 325/372 | 34/149 | 121/143 | — |
| 2022-10-05 | Early October Snowflake disruption | 88/2,304 | 278/3,151 | n/a | 83/162 | 0/65 | 62/73 | — |
| 2023-02-01 | Comparison day, OpenVPN pilot on one network | 167/4,547 | 370/5,574 | n/a | 211/302 | 50/198 | 161/203 | 34/2,868 |
| 2024-10-09 | Comparison day, specific policy unknown | 133/1,370 | 154/1,657 | n/a | 111/171 | 31/138 | 0/12 | 35/425 |
| 2025-02-14 | Comparison day, specific policy unknown | 54/1,079 | 84/1,309 | — | 59/81 | 26/73 | 0/35 | 15/123 |
| 2025-06-10 | Before the June shutdown | 25/371 | 107/886 | — | 38/65 | 18/32 | 0/12 | 0/18 |
| 2025-06-18 | International traffic fell during the day | 2/57 | 42/290 | — | 14/19 | 1/6 | 0/2 | — |
| 2025-06-19 | Severe international outage | — | — | — | — | — | — | — |
| 2025-06-21 | Uneven return of international traffic | 2/19 | 61/367 | — | 10/16 | 0/8 | 0/1 | — |
| 2025-06-25 | Recovery with continuing restrictions | 4/117 | 44/950 | — | 31/73 | 0/9 | 0/9 | 0/10 |
| 2026-01-07 | HTTP/3 decline, before the national shutdown | 11/382 | 274/2,339 | 21/21 | 95/158 | 16/79 | 4/43 | — |
| 2026-01-12 | National shutdown, no IR-registered results here | — | — | — | — | — | — | — |
| 2026-01-29 | Uneven restoration | 0/209 | 69/2,290 | 3/3 | 39/145 | 0/50 | 1/12 | — |
| 2026-02-20 | Between shutdowns, selected for ECH coverage | 2/213 | 225/2,771 | 47/48 | 80/177 | 10/106 | 1/12 | — |
| 2026-03-20 | Prolonged shutdown, very sparse coverage | — | 14/16 | 1/1 | 2/2 | — | 0/1 | — |
| 2026-05-27 | Early partial restoration | 0/171 | 85/1,991 | 8/8 | 38/168 | 2/100 | 0/12 | — |
| 2026-11-10 | Later restrictions, exact policy unknown | — | 258/1,116 | 4/4 | 29/102 | — | 2/3 | — |

The **19 June 2025** gap overlaps severe international disruption. On **20 March 2026** just two Psiphon fetches qualify here, one on Shatel and one on an institutional AS. The DNS and ECH positives that day all came from that institutional network. These small samples leave ordinary residential availability unresolved.

## Within-day comparisons

The [event window CSV](iran-event-windows.csv) splits 25,075 of the same records into 266 groups on 32 ASNs. **Do not add these counts to the daily file.** The split uses the recorded measurement start time in UTC, including the start of each window and excluding its end. The value 24:00 means midnight at the end of the day. A test can finish in a later window. Probe clocks, outage boundaries and the underlying access path are uncertain.

### Mobile curfew on 24 September 2022

The [joint measurement report](https://ooni.org/post/2022-iran-technical-multistakeholder-report/) describes typical mobile curfew hours of 16:00 to midnight local time, approximately 12:30–20:30 UTC. The comparison separates the first and last hours to check how sensitive the conclusion is to those boundaries. Figures below cover the middle six hours, **13:30–19:30 UTC**. Fixed services offer context for the mobile interruptions.

| Network | DoH | DoT | Psiphon | Direct Tor | Snowflake |
| --- | ---: | ---: | ---: | ---: | ---: |
| Irancell | 17/197 | 0/121 | 2/2 | 0/1 | — |
| MCI | 5/76 | 1/47 | — | — | — |
| RighTel | — | — | — | — | — |
| TCI | 102/798 | 28/526 | 37/41 | 0/7 | 3/6 |
| Shatel | 65/527 | 11/341 | 13/15 | 0/8 | 5/7 |

Of Irancell's 58 successful Psiphon records, 44 started before the typical window, three in its first hour, two in its middle six hours and nine after it ended. There were no such records in the final hour. The two middle-window observations are evidence of isolated completions. Their ASN and timestamps cannot establish that an ordinary mobile subscriber had service continuously, or that a nationwide curfew was absent.

### International outage on 18–21 June 2025

Cloudflare saw traffic fall near 12:00 UTC on 18 June. IODA saw a sharp decline around 12:50 UTC. The comparison treats 12:00–13:00 as the transition. The [joint shutdown report, figures 3.7–3.9](https://filter.watch/wp-content/uploads/sites/2/2026/01/Irans-Stealth-Blackout_-A-Multi-stakeholder-Analysis-of-the-June-2025-Internet-Shutdown.pdf#page=13) places the first broader recovery near 02:00 UTC on 21 June.

| UTC window | Psiphon on IR-registered networks | What can be attributed |
| --- | ---: | --- |
| 18 June before 12:00 | 12/16 | All seven RighTel tests started here, with six positive. TCI recorded 1/2. |
| 18 June 12:00–13:00 | 0/1 | The single observation came from MCI. |
| 18 June 13:00–20:00 | — | No qualifying records for any of the five selected tests on IR-registered ASNs. |
| 18 June 20:00–24:00 | 2/2 | TCI and Tebyan had one positive each. TCI also recorded 13/16 DoH answers and 1/1 direct Tor bootstrap. |
| 19 June | — | Coverage gap. This review did not sample 20 June. |
| 21 June before 02:00 | — | No observations in this window. |
| 21 June from 02:00 | 10/16 | Includes Shatel 3/3, TCI 2/7 and Asiatech 2/2. No results for the three major mobile providers in this sample. |

## Period sources

- September and October 2022 are anchored to the [joint Iran measurement report](https://ooni.org/post/2022-iran-technical-multistakeholder-report/) and [Snowflake deployment history](https://www.usenix.org/system/files/usenixsecurity24-bocovich.pdf#page=11). A UTC day can include hours before and after a mobile outage.
- For June 2025, the [multi-organization shutdown study](https://filter.watch/wp-content/uploads/sites/2/2026/01/Irans-Stealth-Blackout_-A-Multi-stakeholder-Analysis-of-the-June-2025-Internet-Shutdown.pdf) compares operators and the [protocol study](https://www.petsymposium.org/foci/2026/foci-2026-0016.php) describes which protocols recovered at different times.
- For 2026, see the [January traffic and protocol observations](https://blog.cloudflare.com/iran-protests-internet-shutdown/), [Internet Society timeline](https://pulse.internetsociety.org/en/shutdowns/blackout-in-iran/), [IODA comparison](https://ioda.inetintel.cc.gatech.edu/reports/a-comparative-look-at-internet-shutdowns-in-iran-2019-2022-2026-and-2026/), [May partial restoration measurements](https://blog.cloudflare.com/iran-internet-partially-restored-may-2026/) and [November monitoring report](https://filter.watch/english/2026/12/10/network-monitoring-november-2026-from-centralized-power-and-censorship-to-an-islamic-internet/).

## What counted as a positive record

The table gives totals for IR-registered ASNs only. The last column counts ASNs with at least one positive record over all the dates sampled for that test. Even a single observation qualifies. The 2017 web data and the WireGuard series cover separate periods described below.

| ID and test | Required observation | Positive / total | ASNs with a positive / sampled |
| --- | --- | ---: | ---: |
| 2 · DoT | A global address in a successful DoT query for the control name | 1,389/25,447 | 24/31 |
| 3 · DoH | A global address in a successful DoH query for the control name | 7,629/47,467 | 38/41 |
| 9 · HTTPS | OONI classified the tested Global Voices URL as OK | 706/709 | 13/13 |
| 10 · ECH | Verified TLS 1.3 handshake with a real ECH configuration | 84/85 | 10/10 |
| 27 · WireGuard | Test recorded a successful URL retrieval | 0/688 | 0/1 |
| 29 · OpenVPN | Version-specific test success, including the separately labeled obfs4 variant | 84/3,444 | 6/13 |
| 34 · Psiphon | Bootstrap followed by at least one error-free HTTP 2xx response | 1,375/2,244 | 45/52 |
| 37 · Direct Tor | Successful Tor bootstrap | 238/1,118 | 22/33 |
| 41 · Snowflake | Successful Tor bootstrap using Snowflake | 453/681 | 23/26 |

### How to audit the counts

The raw source is the [OONI public archive](https://docs.ooni.org/data). For each selected day, examine the 24 UTC hourly folders under `raw/YYYYMMDD/HH/IR/<test>/` in the `ooni-data-eu-fra` bucket. This [example archive listing](https://ooni-data-eu-fra.s3.eu-central-1.amazonaws.com/?list-type=2&prefix=raw/20220924/12/IR/psiphon/) shows one hour. Count one JSON record per measurement in the compressed JSONL files when the country is IR, the test matches and the start date matches the archive date. Group by start date, probe ASN and test. A record with several retries contributes at most one positive. This convention misses uploads filed on a later day. No requests were sent to Iranian networks for this review.

- **DNSCheck** uses the `dnscheck` folder. Keep inputs with schemes `dot` or `https` and match the query engine to `dot` or `doh`, respectively. Require null failure on both the lookup and a query for `example.org` with at least one globally routable IPv4 or IPv6 answer. Records without a qualifying answer remain in the denominator, even when setup failed before a query. Exclude the 39 other-scheme records. This criterion does not validate the answer against an authoritative record or test a blocked site. [DNSCheck specification](https://github.com/ooni/spec/blob/master/nettests/ts-028-dnscheck.md)
- **ECHCheck** uses `echcheck` from 14 February 2025 onward. Keep version 0.3.x. Exclude 33 earlier 0.2.x records that only tested a dummy extension. Require a handshake with a populated non-GREASE `echconfig`, TLS 1.3, `no_tls_verify` false and null failure. This tests the configured handshake. It leaves hidden-name acceptance by each origin and actual content retrieval unverified. [Test change](https://github.com/ooni/probe-cli/pull/1705) and [handshake implementation](https://github.com/ooni/probe-cli/blob/76bfcf657ac5/internal/experiment/echcheck/handshake.go)
- **Psiphon** uses `psiphon` with null test failure, positive bootstrap time and at least one response code from 200 to 299 with no request error. Every positive record also showed a local SOCKS5 proxy. That co-occurrence supplies no independent trial of an external SOCKS5 service. [Psiphon test](https://ooni.org/nettest/psiphon/)
- **Tor** uses the archive folders `vanillator` and `torsf`. Require `test_keys.success` true and `test_keys.failure` null. Neither test establishes that a particular page loaded. Some Snowflake runs could reuse prior state. [Direct Tor definition](https://ooni.org/nettest/vanilla-tor/), [Snowflake definition](https://ooni.org/nettest/tor-snowflake/) and [state reuse caveat](https://ooni.org/post/2022-iran-blocks-social-media-mahsa-amini-protests/)
- **OpenVPN** uses `openvpn` with the same success and failure flags. On 1 February 2023 the 0.0.18 sample on Green Web (AS61173) separates 2,591 plain tests with zero positives and 277 obfs4 tests with 34 positives. Of those 34, 32 also reported URL retrieval and all 34 reported ping success. The 50 later positives in versions 0.1.5 and 0.1.6 had successful handshake entries. Application use after those handshakes remains unverified. [OpenVPN test specification](https://github.com/ooni/spec/blob/master/nettests/ts-040-openvpn.md)
- **HTTPS** uses a separate [2017 Web Connectivity aggregate](https://api.ooni.io/api/v1/aggregation?probe_cc=IR&since=2017-01-01&until=2018-01-01&test_name=web_connectivity&domain=globalvoices.org&axis_x=input&axis_y=probe_asn). Count `ok_count` over `measurement_count` for the HTTPS root URL. The full set was 709/712 across 15 ASNs, including three positive records on the two ASNs whose current labels are unknown. OONI reported an HTTP block page but its linked example used another hostname. A same-host, same-time comparison remains unverified. [Original field report](https://ooni.org/post/iran-internet-censorship/)

### Two conflicts with the public summaries

**WireGuard, 21 and 28–30 November and 1 December 2022.** On AS201295, the raw `wireguard` counts were 1, 95, 253, 255 and 84 respectively. All 688 records had a true `success` flag and no top-level test failure. Each had false `success_urlgrab` and `success_icmp` fields. The [OONI aggregate](https://api.ooni.io/api/v1/aggregation?probe_cc=IR&test_name=wireguard&since=2022-11-21&until=2022-12-02&axis_x=measurement_start_day&axis_y=probe_asn) classified all 688 as failures. The CSV counts the URL flag. The contradiction leaves usable access and the cause of the negative results unresolved.

**Direct Tor, 24 September 2022.** The [OONI aggregate](https://api.ooni.io/api/v1/aggregation?probe_cc=IR&since=2022-09-24&until=2022-09-25&test_name=vanilla_tor&axis_x=probe_asn) shows 149 OK out of 149. Only 34 records met the raw bootstrap criterion. On Irancell the corresponding counts are 19/19 and 8/19. The reason for the difference is unverified. This review uses the test-specific raw outcome.

## Bridge usage estimates

The [Tor Metrics Iran series](https://metrics.torproject.org/userstats-bridge-combined.csv?start=2022-08-01&end=2026-11-30&country=ir) supplies daily lower and upper estimates from bridge reporting by transport. Identical bounds are shown once. These numbers **estimate clients** and have no ISP dimension, test denominator or confirmation of a completed page. A zero estimate applies only to the reporting bridges. Reporting coverage can change. The [Tor Metrics methodology](https://metrics.torproject.org/userstats-bridge-combined.html) and [Tor's discussion of the 2022 reporting anomaly](https://forum.torproject.org/t/graphs-of-user-counts-from-iran-since-the-onset-of-shutdowns/4843) explain limitations.

| Date | obfs4 | Snowflake | WebTunnel | meek |
| --- | ---: | ---: | ---: | ---: |
| 2025-06-10 | 1,351–2,150 | 5,063–5,070 | 55–72 | 17–21 |
| 2025-06-18 | 8,020–8,477 | 7,084–7,090 | 176–198 | 90–100 |
| 2025-06-19 | 1,730–1,861 | 757–762 | 19–22 | 0 |
| 2025-06-21 | 4,024–4,284 | 5,575–5,582 | 69–80 | 54–64 |
| 2025-06-25 | 7,218–7,716 | 10,393–10,397 | 239–260 | 164–174 |
| 2026-01-07 | 5,338–6,308 | 6,647–6,657 | 996–1,040 | 127–155 |
| 2026-01-12 | 13–32 | 1–3 | 1 | 0–1 |
| 2026-01-29 | 8,659–9,678 | 10,435–10,452 | 3,971–4,017 | 958–987 |
| 2026-02-20 | 31,412–33,494 | 4,349–4,351 | 5,470–5,551 | 599–609 |
| 2026-03-20 | 63–133 | 4–12 | 10–16 | 0–3 |
| 2026-05-27 | 14,454–15,477 | 5,179–5,183 | 11,656–11,755 | 1,353–1,428 |
| 2026-11-10 | 13,412–15,972 | 2,128–2,157 | 12,567–12,681 | 258–402 |

On 19 June 2025, the selected OONI tests yielded no eligible rows while bridges still reported activity associated with Iran. On 25 June Snowflake had a high estimated population alongside 0/9 OONI bootstraps. The populations, software, methods and time windows differ. Neither series establishes availability for a particular unobserved subscriber.
