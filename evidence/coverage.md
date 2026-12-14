# What the evidence can show

Reviewed 14 December 2026. The [dashboard catalog](../lab/catalog.json) covers 8 families, 31 distinct entries and 27 observable outcomes. These are counts of the material reviewed. They include alternative explanations and do not estimate the size of Iran’s filtering system.

**Start with a failed request.** Did the name resolve? Did a connection open? Did the secure handshake finish? Did the web server answer? If the name lookup failed, the client never attempted the later steps. If the recording ends early, a later step can be unknown. An established download may continue through a failure that prevents a fresh request.

## What to count

| Catalog label | Entries | What justifies the label |
| --- | ---: | --- |
| Measured | 15 | A published study reports the effect on the paths it observed. The experiment may use a different cause. |
| Inferred | 7 | Comparisons support an explanation while the decision itself remains out of view. |
| Hypothesis | 9 | A credible alternative illustrates a symptom. This review lacks evidence assigning that particular cause to an Iranian network. |

The guide links to 31 distinct demonstrations. The plain HTTP notice and the secure origin service refusal each produce a 403. Their traces show who made the decision and whether secure setup succeeded. The regional and nationwide presets change the scope of a route failure, so the catalog counts that mechanism once. The 33 source records distinguish individual results within a study, protocol references and saved excerpts. Several records point to the same publication.

**Lab records have a different meaning.** One request has one final outcome. An enabled rule may never see the request. Count a decision only when the laboratory records it. A packet can appear at several observation points. A retry can add another packet without creating another application request. [OONI’s interpretation guide](https://ooni.org/support/interpreting-ooni-data/) explains why a single anomaly needs context.

## Evidence by family

| Family | Evidence and experiment boundary |
| --- | --- |
| Name lookups | [OONI and partners, 2014–17](https://ooni.org/post/iran-internet-censorship/) observed name lookups leading to notices. [Lange and colleagues](https://www.petsymposium.org/foci/2025/foci-2025-0002.pdf) saw different answers by domain. A false name error, a refusal and a missing response remain separate hypotheses. [DNS response codes](https://www.rfc-editor.org/rfc/rfc1035.html#section-4.1.1) distinguish the first two. The [June 2025 study](https://www.petsymposium.org/foci/2026/foci-2026-0016.pdf) also found that a TCP connection could open without a usable DNS answer. |
| Encrypted name lookups | [OONI’s May 2020 comparison](https://ooni.org/post/2020-iran-dot/) found many DNS over TLS failures during secure setup. [The 2022 joint report](https://ooni.org/post/2022-iran-technical-multistakeholder-report/) documented interference with ordinary resolution and TLS on the way to DNS over HTTPS services. The lab’s additional HTTP refusal happens after encryption. Only the endpoints can read that response. |
| Addresses and connections | [OONI’s 2017–18 observations](https://ooni.org/post/2018-iran-protests/) show connection failures appearing at different times by provider. An explicit unreachable error and a silent wait have different signatures. A restriction on one port is an alternative explanation. The 2022 Irancell IPv6 example uses a labeled IPv4 comparison inside this IPv4-only lab. |
| Web requests | [The 2013 study](https://www.usenix.org/conference/foci13/workshop-program/presentation/aryan) and [the 2024 measurements](https://www.petsymposium.org/foci/2025/foci-2025-0002.php) found effects linked to the site name or the page path in plain HTTP. The 2014–17 study also identified refusals at foreign services. [HTTP status semantics](https://www.rfc-editor.org/rfc/rfc9110.html#section-15) explain a denial and a redirect. Neither identifies the decision maker. |
| Secure connections | [OONI’s 2018 follow-up](https://ooni.org/post/2018-iran-protests-pt2/) implicated visible handshake names and certificate information on the paths then tested. [OONI’s 2025 messaging study](https://explorer.ooni.org/findings/2025-iran-blocked-whatsapp-amid-war-with-israel) reported timeouts after secure setup began. [Niere and colleagues](https://www.petsymposium.org/foci/2025/foci-2025-0016.pdf) saw resets for certain resolver names but found no direct block of the Encrypted ClientHello extension in their Iran sample. Local services demonstrate names, early closure and resets. A [TLS alert](https://www.rfc-editor.org/rfc/rfc8446.html#section-6) or name mismatch is another possible failure. [Google’s 2011 certificate incident](https://security.googleblog.com/2011/08/update-on-attempted-man-in-middle.html) involved a fraudulent certificate, which the lab does not recreate. |
| Traffic types | [Bock and colleagues](https://www.usenix.org/conference/foci20/presentation/bock) reported distinctions between protocols. [IRBlock](https://www.usenix.org/conference/usenixsecurity25/presentation/tai) reported UDP disruption. The 2022 and June 2025 studies observed changes involving QUIC. The lab can drop its own UDP traffic. Its QUIC and protocol comparisons use simple test services and do not implement HTTP/3 or a general traffic classifier. |
| Access to whole networks | [IODA’s 2019 report](https://ioda.inetintel.cc.gatech.edu/reports/irans-nation-wide-internet-blackout-measurement-data-and-technical-observations/) describes domestic continuity and different route changes across providers. [Cloudflare’s 2026 observations](https://blog.cloudflare.com/iran-internet-partially-restored-may-2026/) show IPv4 routes remaining visible during severe traffic loss. Compare a lost route, failed forwarding, selected exceptions and failure of the local connection. Fresh domestic DNS in the lab is a control. |
| Speed and reliability | [Anderson’s analysis of Measurement Lab tests](https://www.measurementlab.net/publications/dimming-the-internet.pdf) found two extended periods of lower throughput in 2011–12. The June 2025 study observed losses and instability. A speed limit, packet loss and added delay can each affect downloads. Only the lab has its own settings and counters to attribute the cause. Check unaffected clients, recorder health and machine load. |

### Where inspection fits

Deep packet inspection means examining fields inside a message. Some are readable at a particular observation point. For example, an observer may see the name in an ordinary DNS question, the path in plain HTTP or a visible server name during TLS setup. Encrypted application content is unavailable to the passive gateway. A result reported by an endpoint must be labeled as such.

Comparing the packets that reach two places can narrow down where a failure occurred. It cannot reveal private device software, rule lists, administrative control, the complete physical routing map or who ordered a change. The 18 containers model roles needed for experiments. The lab’s control channel and acknowledgement history are its own design.

## Twenty historical examples

Each example can run with continuous clients or as a fresh snapshot of one step. The 35 steps use seconds of lab time. The baseline and final reset are experimental controls. They supply no evidence about dates outside the historical observations. No fictional client represents a particular subscriber.

| Observation | How to interpret the comparison |
| --- | --- |
| 2011–12 and 2014–17 | The throughput study identified two distinct intervals. The later web study pooled many visits over three years. Its two types of notice are compared side by side. |
| 31 December 2017–2 January 2018 | OONI saw a messaging failure on MCI before Irancell. The first available Pars Online failure gives a latest possible onset. There was insufficient evidence to date its start precisely. |
| 16–21 November 2019 | Mobile and fixed networks lost reachability at different times. The route-loss demonstration compresses the sequence and preserves domestic controls. Some historical networks still had visible routes. |
| 29–30 May 2020 | Of 30 working resolvers, 17 failed on at least one of four providers in OONI’s study. The study measured service availability. The proportion of affected people remains unknown. |
| September–October 2022 | The [joint report](https://ooni.org/post/2022-iran-technical-multistakeholder-report/) separates Kurdistan and Khuzestan interruptions, encrypted DNS changes, evening mobile outages, HTTP/3 traffic loss and Irancell IPv6 problems. TCI supplies a fixed-line comparison for the mobile example. Two lab cycles stand in for thirteen evenings. |
| 15 November 2024 and 15 September 2026 | [IRBlock’s follow-up](https://irblock.org/blog-2026-10-two-years) describes two external measurement days. Samples and methods changed. The TCI comparison concerns DNS. The two days cannot establish a trend. |
| June–July 2025 | [External service observations](https://pulse.internetsociety.org/en/blog/2026/08/when-networks-stay-up-but-services-disappear/) show uneven disruption and recovery. The Paderborn team lost access to its Iranian server on 18 June and regained it on 25 June. Other networks showed recovery earlier. The two packet excerpts below are independent windows. The OONI messaging comparison concerns MCI and TCI, with poor measurement coverage during the interruption. |
| 31 December 2025–27 January 2026 | [Cloudflare](https://blog.cloudflare.com/iran-protests-internet-shutdown/) observed falling HTTP/3 use on Irancell and TCI before the wider 8 January drop. [IODA](https://ioda.inetintel.cc.gatech.edu/reports/a-comparative-look-at-internet-shutdowns-in-iran-2019-2022-2026-and-2026/) reported intermittent returns and different recovery dates across its indicators. The order alone cannot establish a cause. |
| 28 February–27 May 2026 | [Cloudflare](https://blog.cloudflare.com/iran-internet-partially-restored-may-2026/) dates the fall to 28 February. A [multi-perspective preprint](https://arxiv.org/abs/2605.00187) uses 1 March and infers failures in forwarding. [RANDLab’s preliminary study](https://randlab.engineering.ucsc.edu/blogs/iran-allowlist/) describes selective changes around 26 May, with limited access inside Iran. A destination exception in the lab illustrates partial access. Its three groups cannot quantify historical eligibility or the share of people online. |

**Provider labels describe coverage.** MCI and MCCI refer to the same carrier in the sources above. A named provider may be an unaffected comparison, and a report covering several networks may have more observations from one than another. The two providers with the most samples can also have the most failures. For a rate comparison, check the denominator, dates, service, direction and kind of measurement first.

Studies with only a year or month retain that precision. An unspecified provider stays out of provider-specific comparisons. Gaps remain unknown. The latest dated filtering comparison included here is 15 September 2026, published in October. This review makes no claim about uninterrupted coverage through December. [IRBlock’s methodology](https://irblock.org/research) describes outside-only blind spots, especially on mobile networks.

## Offline REA evidence ledger

This review reused the existing REA TShark reports under `var/research`. Each public evidence identifier and capture digest matched its [local manifest](README.md). No new traffic was acquired or replayed. The three public reads considered **up to 4,500 input frames per file before filtering**. All matching rows within those reads were returned. Frame numbers refer to the original file. Missing fields are unknown outside that window.

| Public excerpt | Matching frames | Selected field observations | Example frames |
| --- | ---: | --- | --- |
| [17 June 2025](june2025-before.json) | 1,256 | 1,031 DNS query flags, 42 replies with NOERROR, 161 ClientHello fields, 19 HTTP 403 and 3 HTTP 301 statuses | 678 has a DNS reply, 903 a 403 and 980 a 301. |
| [28 June 2025](june2025-after.json) | 532 | 432 DNS query flags and 100 ClientHello fields. No DNS reply flag in the selected rows. | 19 has a DNS query and 1,634 a ClientHello. |
| [Encrypted connection sample, study year 2025](iran-encrypted-dns.json) | 9 | 4 DNS query flags, 2 responses, 2 ClientHello fields and 1 HTTP 403 | 4 has a ClientHello, 10 a 403 and 40 a DNS reply. |

The [June archive](https://github.com/UPB-SysSec/InsightsIntoAnIranianInternetShutdownPcaps/tree/fdc44a8e2172e7bf1c311dad7740bcbea8a4c5cf) and [encrypted connection archive](https://github.com/UPB-SysSec/EchCensorshipResults/tree/42f025783fb2900acd99b7e6dad0b531bca8d583) document replacement of measurement addresses. The guide includes summaries only. The three summaries carry no provider attribution. The two copies of the encrypted connection analysis share an evidence identifier and count once.

| REA report | Evidence identifier |
| --- | --- |
| 17 June | `ev_14b170db3e2984d9261017b017e7a89f72dcb64979539d2d5b70e81c0412ef7a` |
| 28 June | `ev_a2d8da8ab9fdfaad32523f82d7f164b3ad16e13bd470a8874fcfc1de03dde0a6` |
| Encrypted connection sample | `ev_90dcf696cf55e1b5581c362eccdfe8e9762ec7dc1149e02b3fab971e7f215f8d` |
| Earlier lab HTTP comparison | `ev_69cae421860466a9216d0879e16681dda9c227fdca86a2d03657ffd02acf5dce` |
| Earlier lab loss comparison | `ev_64923ac0ba36ea0c035b73d1e3c9e8e941b2f87c9eb03f76878ce180820b798e` |

**What remains unresolved.** These public field counts do not pair questions and replies, establish unique visits or yield a blocking percentage. NOERROR does not guarantee a correct address. A 301 alone gives no evidence of a restriction. A missing DNS reply may reflect the recording limit. The public samples do not identify a private decision or quantify an outage.

**Local comparison.** In the [earlier validation](validation.md), the HTTP report found 12 status 403 fields and 96 status 200 fields within a read limited to 8,500 input frames. The loss report returned 212 matching frames within a 10,000-frame read. The 15 fast-retransmission flags occurred within those 212 frames. Adding them again would double-count evidence. The router’s drop counter and the analyzer’s retransmission flags measure different things.
