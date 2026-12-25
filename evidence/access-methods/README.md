# Research on existing censorship circumvention methods

The original 54-method archive is preserved below. The [current catalog](methods) contains 67 entries. The [source review](../review/README.md) records implementation coverage, test results and outstanding gaps. The lab comparisons describe expected behavior from the published designs.

**[Which methods worked in Iran?](iran-results.md)** The historical review covers the original 54 entries by provider, date and network conditions. It distinguishes direct measurements, telemetry, user reports and unverified outcomes.

Use the [provider data](iran-provider-results.csv) to filter by method and network. The [measurement notes](iran-samples.md) explain the sample dates, success criteria and conflicting records.

## Dashboard evidence

The **Access methods** tab loads the bundled records through the read-only `/api/access-methods` endpoint. It works offline. The browser only visits an external source when a reader opens its link. Filters and the selected method are reflected in the dashboard URL.

- The [numbered review](iran-results.md) supplies the method names, overall evidence grades, findings and citations. Grades describe evidence of successful use across the full review. The dashboard calculates the outcome separately for the selected records. A method can have a measured failure and no verified success.
- The [event windows](iran-event-windows.csv) divide some of the daily provider results into intervals. When filtering by network condition, matching windows replace the corresponding day. Each row contributes at most once. Window boundaries refer to UTC start times.
- The [observation index](iran-observations.csv) records the historical reports, study findings and contextual evidence that have no independent OONI row. Numeric source references select the numbered external links in that method's review entry, starting at one. Blank references use the entry's whole source list. The named references `dns`, `ooni` and `tor` point to the DNS study, OONI archive and Tor Metrics series. The [measurement notes](iran-samples.md#bridge-usage-estimates) supply the national bridge estimates.
- A provider named only by brand is indexed under its catalog network for filtering. The dashboard omits an ASN on the report itself. National, unnamed and offline observations stay separate from named providers. Undated evidence is excluded from date filters. Month and year entries match overlapping date ranges and retain their original precision.

After changing the evidence, run `python3 -m unittest discover -s tests -p test_access.py` and rebuild the controller image. [The loader](../../lab/access.py) defines the period and window categories.

| Area | Methods covered |
| --- | --- |
| [DNS resolution](dns.md) | Alternate resolvers, DoT, DoH, DoQ, DNS over DTLS, DNSCrypt and relay-based DNS privacy |
| [Transport and addressing](transport.md) | HTTPS, Encrypted Client Hello, preconfigured addresses, Happy Eyeballs, HTTP/3 fallback, alternative services and Multipath TCP |
| [Application proxies](proxies.md) | HTTP CONNECT, HTTPS proxies, SOCKS5, reverse proxies, Shadowsocks, Trojan, Hysteria, TUIC, Lantern, Signal TLS Proxy and Telegram MTProxy |
| [Network tunnels](tunnels.md) | WireGuard, AmneziaWG, OpenVPN, OpenConnect, IPsec with IKEv2, SSH forwarding, SoftEther, Psiphon and MASQUE |
| [Relay networks](relay-networks.md) | Tor, bridges, obfs4, Snowflake, WebTunnel, meek, Psiphon Conduit and I2P |
| [Alternate links and content delivery](delivery.md) | Independent providers and uplinks, refraction networking, mirrors, Ceno, IPFS, BitTorrent, Kiwix and local message exchange |
| [Iran measurements](iran-evidence.md) | Published outcomes by period, provider coverage and type of evidence |

Changing DNS changes how the client obtains a destination address. A relay changes the route used to carry application traffic. A mirror serves another copy. All three can produce a successful request, with different evidence about what became reachable.

```mermaid
flowchart LR
    client[Client] -->|Name lookup| resolver[Resolver]
    client -->|Direct request| origin[Original service]
    client -->|Relayed request| relay[Relay]
    relay --> origin
    client -->|Request for a copy| mirror[Mirror or cache]
```

## Expected results in the laboratory

| Lab condition | What an existing method could change | What to compare |
| --- | --- | --- |
| Ordinary DNS returns a false result, times out or declines the query | A reachable independent resolver or a valid preconfigured address can restore address selection. | Verify the address and the authenticated response from the intended service. A correct answer alone measures resolution. |
| The encrypted resolver endpoint is unreachable | A different reachable resolver or supported DNS transport can restore resolution. | Check the resolver connection, then the DNS result and the application connection as separate stages. A client may fall back to ordinary DNS and recover access while losing query confidentiality. |
| Plain HTTP returns a block page or redirect | A service that publishes the same resource over reachable HTTPS may still serve it. | Compare the content and origin identity. A successful response from a notice page is evidence of redirection. |
| The policy acts on the visible TLS server name | ECH can protect the inner name on a compatible connection. A reachable relay can change which connection the local network observes. | Check whether ECH was negotiated or the relay was reached, and whether the intended site answered. Separate visible-name rules from address and endpoint policies. |
| Direct destination address or TCP connection is blocked | A reachable relay can approach that destination from a different path. A publisher can offer the same resource at an independently reachable endpoint. | Compare first-hop reachability, relay-to-origin reachability or mirror content, and the final response. A correct address can still be unreachable. |
| UDP or the preferred address family is unavailable | TCP-based HTTP or the other address family may remain viable. | Compare which transport or address family completed the request and how much delay the fallback added. |
| The network restricts several transports or destinations | A proxy, tunnel or relay helps only when the pieces it needs remain reachable. | Distinguish reaching the entry point, establishing the path, and fetching the intended resource. |
| Loss, latency or a rate limit affects the connection | A different route or transport can change performance when its path is affected differently. | Compare completion rate, delay and sustained transfer rate. A small successful request gives limited information about a long-lived session. |
| External access is limited to a narrow set of destinations | Ordinary access can persist for specific services. A relay or tunnel still depends on reachability to a cooperating endpoint. | Compare results for the same provider and time, including ordinary service availability and relay bootstrap. Record the direction of each measurement. |
| The client retains domestic access while every external route on its link is unavailable | An independent uplink may supply a separate path. A reachable domestic mirror, local peer or previously saved copy can supply content. | Record whether any live external request reached its origin, or whether the client obtained a copy locally. |
| The service itself denies access | A service-side decision remains part of the application request. | Compare the authenticated origin response with evidence of a separate network block or relay failure. |

The current simulator already has separate controls for ordinary DNS, DoT and DoH, address and routing restrictions, TLS failures, and performance changes. Its QUIC and IPv6 probes are labeled IPv4 UDP illustrations. Those probes can support a discussion of fallback while leaving real HTTP/3 and dual-stack behavior to protocol-specific evidence. [Simulator coverage](../coverage.md)
