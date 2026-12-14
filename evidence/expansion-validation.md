# Expansion validation

## Research and demonstrations

The catalog has 8 families, 31 entries and 27 observable behaviors. It contains 15 measured effects, 7 inferences and 9 hypotheses. These counts describe the material reviewed. The [evidence notes](coverage.md) give source dates, provider coverage and the limits of the public packet recordings.

The isolated lab passed all nine original scenarios. Under a simulated international shutdown, all nine clients lost access to the outside sites and still made fresh domestic requests. Under DNS interference, three already open downloads kept transferring.

| Combined experiment check | Result |
| --- | --- |
| DNS interference for Provider A and TLS disruption in the North | Three clients stopped at DNS, two stopped at TLS and four reached the site. |
| DNS restored and TLS disruption retained | Three clients stopped at TLS. |
| Extra resolver, web, transport and access tests | 32 protocol outcomes verified, including real local DNS over TLS and DNS over HTTPS, a same-address TLS name comparison and an origin service denial. |
| Recording | 338,437 frames in 30 capture files from 14 observation points. All exported checksums matched. Each recorder reported zero kernel drops. |
| Historical playback | A continuous recording and a separate snapshot both completed. An unaffected download kept its connection through the steps of the continuous run. |

The IPv6 and QUIC examples use labeled IPv4 tests. The origin service denial produced a 403 after TLS completed. It appears in the archive as a server decision.

## Fault and recovery checks

All 18 containers passed their route and egress checks. Applying a manual interruption to Provider B affected its three clients. All nine clients recovered, and the 14 capture checksums matched. With the international gateway stopped, fresh domestic DNS and web requests still passed. A controller restart marked the interrupted recording incomplete. A separate manual settings revision completed and remained visible in the archive.

## Independent packet read

REA inspected the first 12,000 input frames of `client-a-central-0001.pcap` from the combined run. It returned 2,012 matching rows. These include 228 ClientHello fields, 218 ServerHello fields and 16 TCP reset flags. Frame 5,418 shows one reset. Use the run timeline and the endpoint decision to attribute individual lab events. The packet flag alone leaves the cause open.

The REA evidence ID is `ev_0843b3fe49c4d8981585f61694b22d6a6e75f6fa2a2b63270572bc4d7f5ba52a`. The capture digest is `90620d3d806cea133640f7cdb759bffa198b0f9fa998af69403eecbf12207ac9`. The full report is retained locally under `var/research`.

## Compatibility and volunteer tools

The upgrade check opened a copy of the database with 21 legacy runs, preserved all three public manifests and verified 17 original capture checksums from one completed run. The previous archive still uses its original manifest format.

The deployed lab on `127.0.0.1:8090` reopened the 21 saved recordings and verified the same 17 legacy capture checksums. The saved DNS and TLS demonstration adds a new complete recording with 20 verified capture files. Its first experimental step reproduced three DNS failures, two TLS interruptions and four successful requests across the nine clients.

Evidence pagination returned 274 unique references across four pages. The existing unpaged endpoint returned its original limit of 250 items.

Chromium checks passed at desktop width and at 320 and 393 pixels. The browser followed the deployed recording from an affected client to its request trace and original frame reference. The same checks exercised independent client selections, catalog filters and historical snapshot setup.

| Platform | Verification |
| --- | --- |
| macOS ARM64 | The standalone CLI generated an offline ZIP in Persian with private file permissions. The desktop app passed local launch and code signature integrity checks. |
| Linux x86-64 | The standalone CLI saved an offline ZIP and the desktop bundle launched offscreen. Both ran as an ordinary user in a disconnected container. |
| Windows x64 | A portable ZIP contains both launchers, the official Python runtime and Qt. Archive and runtime file checks passed. A native Windows launch remains unverified. |

All 23 local unit tests passed with Qt available. They include explicit consent, cancellation, exact report preview and offline fallback. The test suite also checks growing packet-index capacity, a pending comparison with insufficient storage, inconsistent volunteer reports and report expiry one millisecond before the deadline, at the deadline and after a restart.

The bundled profile leaves the submission address and diagnostic services empty. The build scripts generate the desktop and CLI archives and their hashes locally. [Volunteer build instructions](../volunteer/README.md#prepare-an-approved-build)

## Import and review

The lab accepted three compatible fictional ZIPs during a recording. The comparison showed separate request and transfer outcomes for each session. A repeated ZIP left the totals and queue unchanged. The six comparison runs started sequentially after the original recording finished.

| Measure | Report median | Current lab | Proposed lab | Result |
| --- | ---: | ---: | ---: | --- |
| HTTPS response delay | 250 ms | 0.4 ms | 241.5 ms | Ready for review |
| Delivered bandwidth | 160 kbit/s | 487.3 kbit/s | 145.0 kbit/s | Ready for review |
| Transfer interruption | 7,900 ms | 6,545 ms | 6,678 ms | Inconclusive within the 900 ms tolerance |

Approval published the exact tested settings in a versioned preset. Rollback restored its original revision. Rejection of the other ready proposal appeared in the decision history. The recording exported synthetic evidence only.

## Capacity

All 18 services ran under their combined Compose limits of 998 MiB RAM and two CPU cores. The steady recording ran for 10 minutes with the live dashboard open. The 90-second recording combined latency, loss and address restriction and accepted a fictional volunteer report for analysis while recording.

| Measurement | Steady recording | Combined recording |
| --- | ---: | ---: |
| Peak sampled container memory | 429 MiB | 445 MiB |
| Peak sampled container CPU | 0.48 cores | 0.30 cores |
| Packet files | 191 | 32 |
| Frames | 1,512,304 | 216,704 |
| Packet file size | 1.41 GiB | 204 MiB |
| Recorder kernel drops across all 14 observation points | 0 | 0 |
| Recent event ingestion, 95th percentile | 599 ms | 207 ms |

All 223 file hashes and sizes matched the two manifests. The 95th percentile for the 1,200 sampled requests in the steady dashboard was 880 ms from event time to display. The timing sample describes visible requests. The Docker VM, browser and offline REA process have separate resource costs.
