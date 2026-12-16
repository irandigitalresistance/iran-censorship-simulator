# Provider and location validation

These checks ran in a separate local Docker Compose project with synthetic traffic and fictional volunteer reports. The other local deployment and its recordings stayed in place.

## Recordings and replay

| Check | Result |
| --- | --- |
| Nine original scenarios | Passed. During the international shutdown, all nine clients still reached the domestic services. Three open downloads survived the DNS interference experiment. |
| Combined rules | Verified 32 protocol outcomes and 33 exported capture checksums. The overlapping step stopped three clients at DNS and two at TLS. Four reached the test site. |
| Live expansion | RighTel in Tehran brought the lab to 20 containers. Its North and South clients brought it to 22. Adding Shatel in Isfahan brought it to 23 containers and 18 capture points. |
| Rule inheritance | The RighTel client in Tehran inherited the active Central DNS restriction. The North client reached the same site. The new Shatel client had a DNS exception. |
| Live recording integrity | The original download stayed connected. The archive preserved the original nine-client roster and all three joins. The SHA-256 checksums of all 28 exported files matched. |
| Browser comparison | The saved RighTel client in Tehran had no shared baseline in a comparison with a later run. The same client’s DNS failure linked to its connection stages and original capture frames. |
| Browser and CLI feedback | Both download paths produced their own complete diagnostic ZIP. Each ZIP contained its own summary, event log and recording from 14 capture points. All capture hashes matched. The volunteer review screen stayed hidden in the default deployment. |
| Continuous and independent playback | The mobile outage replay and its independent snapshot completed. Two ten-session runs produced six TLS resets and four successes in the same order. Fresh snapshots verified one reset and one success. |
| Recovery | All 18 initial container namespaces passed isolation checks. Losing the gateway interrupted the outside sites while domestic DNS and HTTP passed. Restarting the controller marked the interrupted recording incomplete. |
| Failed join and CLI recovery | With one new recorder unavailable, the request failed and its new container and bridge were removed. The active recording stayed healthy. Two scheduled CLI additions completed, and retrying their request IDs created no duplicate clients. |
| Province scope | A Shatel-only rule in Kurdistan affected its selected client. RighTel in Kurdistan and Shatel in Isfahan both reached the test site. The updated routers and access clients passed the isolation checks. |
| Secure setup timeout | MCI clients completed TCP setup and timed out during TLS. The Irancell comparison reached the endpoint. |

## Capacity

The first successful benchmark recorded 600 seconds with all 18 containers and 14 capture points. Across 75 resource samples, aggregate container memory peaked at 435 MiB and CPU at 0.50 cores. The recording indexed 1,521,966 frames across 192 PCAP files. Every capture size and checksum matched, and every recorder reported zero kernel drops. The 95th-percentile delay from an event to ingestion was 205 ms.

That benchmark used a 998 MiB aggregate memory limit. A diagnostic command later hit a router’s individual memory limit in the expanded layout. The current generator allocates 44 MiB per router and 1,022 MiB in total for the default deployment. CPU limits still add up to two cores. The host browser, Docker VM and separate REA processes are outside these budgets.

After the router adjustment, the 25-container layout recorded another 600 seconds. The preview and Docker inspection both reported 1,342 MiB of configured memory and 2.44 CPU cores. All 20 capture points finished with zero kernel drops. Peak sampled usage was 595 MiB and 0.77 CPU cores across 72 samples. The 316 capture files held 2,524,832 frames and matched their manifest sizes and hashes. The 95th-percentile delay from an event to ingestion was 739 ms.

A fresh default deployment with the final 1,022 MiB limit also completed a 60-second recording. Its 14 capture points wrote 26 files with zero kernel drops. The shorter run peaked at 396 MiB and 0.30 CPU cores.

## Evidence and tools

- The provider comparison cites public OONI measurements for a Shatel DNS reply, an Irancell connection reset during secure setup, and TCP timeouts on MCI and MobinNet. The examples describe particular dates and one destination. [Published OONI study](https://ooni.org/post/2025-iran-censorship-womens-rights/)
- The final default preview recorded the three active providers. Shatel received the simulated unexpected DNS answer, MCI timed out during TCP setup, and Irancell received a reset during TLS. The dashboard displayed the archived observations, planned local rules and actual recorded outcomes together.
- REA opened a public encrypted DNS capture and a synthetic lab DNS capture in a disconnected Docker container. The private import verified the synthetic capture hash and REA identifier. The private manifest was absent from the ordinary references endpoint.
- TShark and the volunteer parser matched 15 packets from a selected synthetic TCP connection and found its ClientHello. The summary marked the scan partial at the 4,500-frame boundary.
- Private review kept a conflicting observed ASN and reported provider for manual resolution. Reimporting the original ZIP counted once. Three distinct fictional sessions supported a tested MCI revision scoped to Central. The owner approved it, recorded it, and rolled back the active profile. The approved recording preserved its version and 26 verified file hashes. The private comparison recordings were absent from the ordinary run API.
- The macOS arm64 desktop bundle launched offscreen. Its packaged CLI ran from outside the checkout, listed the catalog in English and Persian, and produced an offline ZIP with the selected provider and province. The Windows x64 ZIP passed archive and runtime file checks. Native Windows and a new Linux bundle remain unverified for this revision.
- The source and Docker build inputs were checked for workstation paths, account markers, credentials and private captures. The only email pattern was a reserved example address in a test. Generated packages, captures and report ZIPs stay in the ignored local output directory.

Historical coverage varies by provider, date, service and province. The guide labels hypotheses and preserves missing measurements. The lab uses IPv4 UDP illustrations for its QUIC and IPv6 examples. The [coverage notes](coverage.md) describe their scope.
