# Validation record

## Lab outcomes

The nine acceptance runs verified a working baseline and recovery from all nine clients. The affected scope was the North across three providers, except for the international shutdown, which affected all nine clients. The other clients acted as controls. These runs used seven seconds per phase and retained complete packet files at all 14 configured observation points.

| Experiment | Observed result |
| --- | --- |
| DNS interference | Fresh lookups failed for the three affected clients. All three existing transfers continued on the same connections. |
| IP connectivity failure | DNS succeeded. The gateway recorded 18 address decisions on new connections to the restricted test site. |
| HTTP filtering | The fixture recorded 12 HTTP denials. REA independently decoded 12 HTTP 403 status fields alongside 96 HTTP 200 status fields in the selected server capture. |
| HTTPS disruption | The endpoint recorded 12 closures after the TLS ClientHello. All clients reconnected after restoration. |
| Regional outage | The three affected clients lost both outside sites. The other six kept access. Routing did not register as a filter decision. |
| International shutdown | All nine lost outside access and still resolved fresh domestic names and loaded the local site. |
| Bandwidth degradation | Median delivered throughput for affected clients fell from about 486 to 144 kbit/s and recovered to about 491 kbit/s. |
| Packet loss | The largest observed Linux queue drop count was 59. REA identified 212 frames matching the TCP retransmission filter in the selected allowed server capture. |
| Increased latency | Median HTTP request time on affected clients was about 97 ms before the change, 285 ms during it and 3 ms after restoration. |

The lower latency after recovery shows that this short run had some variable local conditions. The simultaneous unaffected clients and the applied queue state provide additional checks. TCP analyzer retransmission flags and router drop counters measure different things. A retransmission lacks a one-to-one match to a dropped segment in these results.

## Public comparison

| Observable behavior | Result and limit |
| --- | --- |
| HTTP rejection | The June 17 public prefix and the lab both include HTTP 403 fields. The lab knows the exact cause through the fixture log. The public status alone cannot establish the cause. |
| DNS outcome | The June 17 public prefix contains DNS replies with NOERROR. The June 28 prefix shows queries with no reply flags in the selected window. The DNS fixture deliberately returns NXDOMAIN. These observations illustrate different symptoms. |
| TLS setup | The public files include visible ClientHello fields. The lab reproduces a handshake interruption and records the fixture decision. The public packet samples do not identify a private TLS rule. |
| Selective outage and domestic continuity | The public studies document historical regional and national disruptions and continued domestic service in one shutdown. The simulated three-by-three layout isolates the variables for comparison. |
| Bandwidth, latency and packet loss | The local controls make the causes measurable. The selected public captures lack matched controls for a quantitative comparison. |

The three public evidence manifests document their individual limits and point to the repositories. The REA output for the raw reference packets stays under var/research. Raw public captures are excluded from the application and saved lab experiments.

## Capacity and fault checks

A ten-minute recording used all 18 containers, nine clients running parallel requests and downloads at 500 kbit/s each, and the dashboard open. Docker statistics were summed across the containers at each of 75 samples.

| Measure | Result |
| --- | --- |
| Configured limits | 998 MiB of RAM and 2 CPU cores |
| Sampled peak use | 424 MiB of RAM and 0.48 CPU cores |
| Recorded evidence | 1,513,282 frames in 191 files across 14 observation points |
| Packet file size | 1.41 GiB |
| Reported recorder drops | 0 across all 14 observation points |
| 95th percentile event delivery | 785 ms across 1,200 displayed probe events |

The CPU quota counters showed brief throttling on some containers even though the sampled aggregate stayed within the budget. Docker VM, browser and offline REA usage are outside these container measurements. The benchmark has its own local archive under var/benchmark.

All 18 network namespaces passed their route and egress checks. The manual Provider B trial affected exactly three clients. All nine recovered. The export matched all 14 capture checksums. Stopping the gateway interrupted access to both outside sites while fresh domestic DNS and HTTP still worked. Restarting the controller marked the active run incomplete.

The final deployment passed its 18 isolation checks again and completed an HTTP smoke test. Browser checks verified the Provider B outage and the HTTP-versus-HTTPS comparison, opened a packet trace, showed the three imported public references and fit in 320-pixel and 393-pixel viewports.
