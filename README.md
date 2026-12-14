# Filtering Lab

A local Docker Compose laboratory for studying observable internet filtering and connectivity failures. Nine automated clients cover every combination of three simulated providers and three regions. They issue fresh DNS, HTTP and HTTPS requests and keep a separate download open. The controller shows how a change moves through the lab and how each client experiences it.

## Start the lab

Start the lab from this directory with Docker Compose 2.36 or later.

~~~sh
docker compose up -d --build
~~~

Open [the local dashboard](http://127.0.0.1:8090). Wait for all 18 containers, choose a scenario and select **Start recording**. Automatic runs move through a baseline, an experimental change and recovery. Turn off **Auto advance** to apply and restore a change manually. Use **Saved experiments** to compare two completed runs or export a ZIP with the original packet files, checksums and event history.

Open **Methods** to see the research behind each observable effect, compare normal and affected requests and open a demonstration. **History** filters the sources by period and provider. Open an incident to play a sequence with persistent connections or record one historical condition from a fresh start.

Stop the lab after ending any active recording.

~~~sh
docker compose down
~~~

Saved data stays in var/lab. Set LAB_PORT to change the loopback port, LAB_RECORDING_MIB to change the shared recording budget or LAB_RATE_KBIT to change the stream rate per client. Defaults are 8090, 2048 MiB and 500 kbit/s. LAB_DATA_DIR selects a different host folder for experiments. Export a run before removing it if you want to keep a copy.

## Follow a request

- **Client access.** Each client has a private link to its provider router. The domestic resolver answers the lab’s fictional names without using an upstream resolver. An unused name and a response carrying the request identifier provide evidence of fresh domestic access.
- **International path.** Both simulated foreign sites are local containers beyond the inspection gateway. The gateway can observe both sides of the forwarding path. The dashboard displays selected protocol fields and where they were visible. A route withdrawn at the provider can stop a request before the gateway sees it.
- **Control plane.** A separate Unix socket carries scenario changes, acknowledgements and recording data. The dashboard shows what was requested, which nodes applied each revision and what the client observed. A new request records the applied revision at its start and flags a change during the request.
- **Evidence.** DNS and web fixtures report their simulated decisions. Gateway observations link to capture files and original frame numbers. A packet may appear at several observation points. Each fixture or address policy decision has its own count. Recorder loss, missing stages and simulated packet loss have separate outcomes.
- **Isolation.** Dedicated Docker links carry only test traffic. Container firewalls, explicit routes, disabled IPv6 and the absence of default routes enforce the data boundary. Data links have no NAT. The lab resolver handles test lookups, and container firewalls block Docker’s embedded DNS address. The dashboard binds to host loopback and its container allows reply traffic. No lab container mounts the Docker socket.

## Experiments

The nine original scenarios remain in the control panel. **Build an experiment** adds independent rules for selected clients, providers, regions or all nine clients. Add a step to change the rules during playback. In a manual run, **Change current methods** records a new step and leaves the remaining planned steps available. Use the route diagram and request trace to see the earliest observed failure. A rule can be enabled even when a request never reaches it.

| Scenario | What changes and what to compare |
| --- | --- |
| DNS interference | The lab resolver refuses a restricted test name. New requests fail during resolution while an existing download can continue. |
| IP connectivity failure | The gateway rejects the selected clients’ route to the restricted test address. DNS can still succeed. |
| HTTP filtering | The restricted HTTP fixture returns a denial. The same site’s HTTPS endpoint remains usable in this scenario. |
| HTTPS disruption | The restricted TLS fixture closes an affected connection during the handshake. The gateway records visible handshake metadata. |
| Regional outage | One region or provider loses both outside routes. Other clients provide the comparison. |
| International shutdown | All nine clients lose both outside routes. Fresh domestic DNS and web requests continue. |
| Bandwidth degradation | Linux traffic control limits replies on the allowed site’s download port. Compare throughput, pauses and recovery. |
| Packet loss | Linux traffic control drops some allowed site replies. Compare its actual drop counters with observed stalls and packet recordings. |
| Increased latency | Linux traffic control delays allowed site replies. Compare response times with an unaffected client. |

Every scenario uses a healthy baseline and a recovery phase. DNS, HTTP and TLS experiments use real exchanges with the synthetic services. The gateway indexes visible fields and local decisions with packet references. The QUIC and IPv6 guide entries use labeled IPv4 UDP examples. Read the [research coverage and evidence limits](evidence/coverage.md) before comparing a lab rule with a published observation.

## Recordings and REA

Recordings start before client traffic and include the client links, DNS resolver, web fixtures and gateway. The lab writes ordered chunks of up to 8 MiB for each IPv4 experiment at those points. The live SQLite index retains representative frames. The PCAP files retain packets beyond that index.

If data goes missing or a recorder reports drops, the run is marked incomplete. The controls show estimated recording size before you start. The controller checks available storage for each stage and accounts for index growth and finalization against the shared budget. Longer or repeated recordings may require exporting earlier runs or increasing the disk limit.

Build the offline analysis image once.

~~~sh
docker build --target analysis --tag filtering-rea:6.7.0 .
~~~

Then inspect a selected capture under 32 MiB.

~~~sh
python3 scripts/inspect_capture.py /absolute/path/to/recording.pcap var/research/capture.rea.json
~~~

The helper uses REA’s packet inspector with TShark, reads at most 4,500 input frames by default and runs in a container with no network. An analysis covers just the selected file and fields. A complete experiment may span several files and connection stages may cross file boundaries.

## Evidence from an authorized host

The application already accepts a versioned offline evidence manifest from public research or an authorized host. This interface can accommodate captures from different observation points without adding nodes to the simulation. When you have an authorized machine, record its provenance and use the same importer for a saved capture and REA result. See [the evidence format](evidence/README.md).

## Generate a feedback ZIP

On **Live network**, select **Generate feedback**. For ten seconds, all nine clients make fresh DNS, HTTP and HTTPS requests to the domestic service and both simulated international destinations. Select **Download feedback ZIP** when the recording finishes. The ZIP includes a summary, request timings, event history and packet captures with checksums. The recording also stays in **Saved experiments**.

The terminal command runs the same short recording in the local lab.

~~~sh
python3 -m lab feedback --output filtering-feedback.zip
~~~

For diagnostics on your own network without Docker, use the organizer’s HTTPS profile or the offline mode. The standalone tool records only its own session measurements. [Standalone volunteer guide](volunteer/README.md)

### Submission email

The organizer will list the submission address here. Review your ZIP and attach it to an email you send yourself.

The separate volunteer review screen and automatic comparison runs are disabled by default. An operator can re-enable them with `LAB_FEEDBACK_REVIEW=1` when recreating the controller.

## Capacity and tests

The current Compose allocation is 998 MiB of container memory and two CPU cores in aggregate. The 2 GiB recording budget is shared across experiments. The host browser, Docker VM and separate REA analysis have their own resource costs.

~~~sh
python3 -m unittest discover -s tests
python3 tests/experiments.py --report var/scenarios.json
python3 tests/recovery.py
docker compose exec -T client-a-north python -m lab verify client-a-north
~~~

The topology generator reads the provider, region and service definitions in lab/topology.py. After editing it, regenerate the checked-in definition with python3 scripts/compose.py and recheck aggregate resource limits.

Use a distinct project, data directory, port and private prefix for local failure tests. The example below uses 10.204 if that prefix is free.

~~~sh
LAB_PREFIX=10.204 python3 scripts/compose.py --output var/validation/compose-test.yaml
LAB_PORT=8091 LAB_DATA_DIR=./var/test-lab LAB_IMAGE=filtering-lab:review \
  docker compose --project-directory . -f var/validation/compose-test.yaml -p filtering-test up -d --build
python3 tests/expansion.py --url http://127.0.0.1:8091
~~~

See the [validation record](evidence/validation.md) for measured resource usage, scenario results and public evidence comparisons.
The [expansion validation](evidence/expansion-validation.md) covers combined experiments, historical recordings and the volunteer tools.
