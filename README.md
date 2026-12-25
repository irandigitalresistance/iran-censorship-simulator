# Filtering Lab

A local Docker Compose laboratory for studying observable internet filtering and connectivity failures. Nine automated clients start on Hamrah-e Aval (MCI), Irancell and Shatel across North, Central and South. They issue fresh DNS, HTTP and HTTPS requests and keep a separate download open. The controller shows how a change moves through the lab and how each client experiences it.

## Start the lab

Start the lab from this directory with Python 3.9 or later, Docker Engine 28 or later, and Docker Compose 2.36 or later. Leave the local launcher open to add providers from the dashboard. [Docker Engine networking requirements](https://docs.docker.com/engine/release-notes/28/)

~~~sh
python3 -m lab providers start
~~~

Open [the local dashboard](http://127.0.0.1:8090). Wait for all 18 containers, choose a scenario and select **Start recording**. Automatic runs move through a baseline, an experimental change and recovery. Turn off **Auto advance** to apply and restore a change manually. Use **Saved experiments** to compare two completed runs or export a ZIP with the original packet files, checksums and event history.

Open **Providers** to choose named networks, review dated observations and add locations. Open **Methods** to see the research behind each observable effect, compare normal and affected requests and open a demonstration. **History** filters the sources by period and provider. Open an incident to play a sequence with persistent connections or record one historical condition from a fresh start.

Open [Access methods](http://127.0.0.1:8090/#access) for 67 documented methods, including the original 54 historical entries. The source library indexes 2,905 records. Search leads and project metadata are separate from tested software. Choose a provider, a sample day or inclusive date range, and a network condition. Select a method and expand a result to see its test criterion, counts, time windows and sources. **With failures** includes mixed samples. **Measured** restricts the view to tests and studies. The [research notes](evidence/access-methods/iran-samples.md) explain gaps in coverage. Viewing the archive runs no network experiments.

Closing the launcher leaves the lab and recordings running. To stop the lab, finish any active recording, close the launcher and run the stop command.

~~~sh
python3 -m lab providers stop
~~~

Saved data stays in var/lab. Set LAB_PORT to change the loopback port, LAB_RECORDING_MIB to change the shared recording budget or LAB_RATE_KBIT to change the stream rate per client. Defaults are 8090, 2048 MiB and 500 kbit/s. LAB_DATA_DIR selects a different host folder for experiments. Export a run before removing it if you want to keep a copy.

## Choose providers and locations

The default 18-container layout uses 1,022 MiB of configured memory and two CPU cores. **Providers** has 51 named organizations and a search over 862 registered Iranian network numbers from the 13 December 2026 RIPEstat snapshot. Entries labeled **Registry only** can be simulated. The registry alone does not establish a retail subscription or a filtering policy. [Provider coverage and sources](evidence/README.md#provider-evidence)

Choose any of five broad regions or 31 provinces. The broad region groups are a documented convention of this lab. Choose a provider, its locations and when it should join. **Preview resources** shows the container count, configured memory and CPU limits, capture points and estimated recording space. Only the selected clients are started. Adding a provider in three locations to the default lab brings the total to 22 containers and 17 capture points.

For a live addition, matching nationwide, provider and geographic rules apply by default. Use **Rules to exclude for the new clients** to keep part of the test as a comparison. The recording tracks when each client joined. Earlier intervals without that client’s traffic have no samples. Use **Join next experiment** to include the new provider from the baseline. You can also replace the provider assigned to a slot between experiments.

**The dashboard uses a local launcher.** Docker access stays with the host. A queued dashboard request shows a matching CLI command when the launcher is offline. To use the CLI directly, close the foreground launcher first. The containers and active recordings keep running while you switch between the two controls.

~~~sh
python3 -m lab providers add rightel --location ir-23 --preview
python3 -m lab providers add rightel --location ir-23
python3 -m lab providers add shatel --location ir-12 --next
~~~

Plain `docker compose up -d --build` also starts the default deployment. Use the launcher to restore a previously expanded roster. For an existing installation, finish the active recording, close the old deployment with `docker compose down`, then start the launcher. The Compose network ranges changed to accommodate additional routers. Keep the existing data directory to read earlier recordings. Exports retain their saved provider names and settings.

A separate local deployment lets you try the new version alongside a running lab. Pick an unused port and private prefix. This example keeps its recordings under `var/preview`. Pass the same options to `providers stop` when you finish.

~~~sh
python3 -m lab providers start --port 8093 --prefix 10.214 --project filtering-preview --data-dir var/preview
~~~

**Replay sessions** records an explicitly ordered list of connection outcomes, or opens one outcome in its own snapshot. The saved view shows the planned action and actual result. **History** preserves gaps in the source data. Editing a historical scenario creates a labeled hypothetical variant. Simulated requests stay on the test network.

### Compare a dated observation

1. Open **Providers** and choose **One destination, different failure stages**. The report links to published examples for the same website on Shatel, Irancell, MCI and MobinNet. The rows describe when each example was measured.
2. Select **Record simulated case**. During the experiment, choose HTTPS and the restricted site. Follow a Shatel request to the unexpected DNS answer, an Irancell request to the TLS reset, and an MCI request to the TCP timeout. Add MobinNet before the run to include its clients.
3. Open an affected request in the live or saved view to see the failed stage, the local rule, and the frame references. Compare the same provider and location during baseline and recovery in **Saved experiments**. [Published OONI comparison](https://ooni.org/post/2025-iran-censorship-womens-rights/)

## Research workspace

The [review log and validation report](evidence/review/README.md) cover the search, screening gaps and isolated experiments. The catalog links methods to source revisions, public evidence and labeled models. A panel such as 3x-ui can use the same engine as another tool. The current network comparison measures the installed Xray build. It leaves management-panel compatibility unverified.

In **Access methods**, use **All lab coverage** to filter by the most detailed exercise installed for each method. Four methods have a network comparison and two have an offline timing model. All 67 have checklists. A checklist only assesses the observations you enter. Open **Source library** and select **Papers linked to methods** to navigate from an indexed publication to its reading notes and methods.

See the [extension guide](extensions/README.md) to add method records, independent offline simulators, analysis workers or dashboard panels.

## Compare tunnels

Open [Tunnels](http://127.0.0.1:8090/#tunnels), choose a client network and select **Run comparison**. Choose **All conditions** for ten stages or one condition for a baseline, a change and recovery. Each stage starts after the nodes acknowledge the policy. The default comparison schedules five repetitions per cell. Each stage lasts at least five seconds by default and can extend to finish pending checks.

To upgrade an older running lab, finish any recording, close the launcher, run `python3 -m lab providers stop` and then `python3 -m lab providers start`. This rebuilds the node image and keeps the recording directory. Use the same port, project and data directory settings as before.

The lab uses [Xray-core](https://github.com/XTLS/Xray-core) directly, the engine managed by [3x-ui](https://github.com/MHSanaei/3x-ui). The selected client and `allowed-web` run temporary peers. The relay can send requests only to `restricted.test` on TCP 80. The comparison adds no containers or published ports. The client starts a fresh peer after a failed batch to keep retries from crossing into recovery.

| Client path | How it reaches the same test server |
|---|---|
| Direct HTTP | Fresh domestic DNS lookup, followed by TCP 80 |
| VLESS over TLS | Local certificate verification and relay TCP 18081 |
| VMess | Relay TCP 18082 |
| Trojan over TLS | Local certificate verification and relay TCP 18083 |
| Shadowsocks | AES-128-GCM and relay TCP 18084 |

The tunneled paths use fixed lab addresses. With the synthetic DNS error or destination address block, only the direct path should fail. Blocking the relay should leave only the direct path working. Each individual port drop should affect one path. Removing both outside routes should interrupt all five. The results describe synthetic conditions. A port drop gives no evidence that a provider recognizes the protocol by inspecting its payload.

Each cell reports the number of successes among valid trials. Select it to open individual requests. Missing and excluded checks stay visible. A pass requires HTTP 200 and a matching unique response token. Select a result to see the elapsed time, filter decisions and capture frame numbers. The trace matches the outer connection by client address, relay port and time window. The destination exchange uses the token. Allow a moment for the capture index to catch up during a run. Background downloads pause during a comparison. **Saved experiments** reopens the matrix and provides a ZIP export.

### Run a repeatable comparison

The dashboard and CLI share the same loopback coordinator. Preview the estimated time, allocated CPU and memory, and recording space. Automatic grouping uses the reviewed concurrency limit and the remaining recording space. The CLI also accepts ordered paths, a parallel group size and a batch size.

~~~sh
python3 -m lab compare preview --trials 5
python3 -m lab compare start --condition dns --trials 5 --parallel 2
python3 -m lab compare list
python3 -m lab compare status RUN_ID
python3 -m lab compare series RUN_ID
python3 -m lab compare export RUN_ID --output recording.zip
~~~

Use `stop RUN_ID` and `resume RUN_ID` under the same command. Each recording has its own ZIP. Use **Batch recordings and attempts** for earlier batches and interrupted attempts. The per-recording summary includes direct requests, baseline and recovery. The series summary combines experimental trials from all batches, counting each trial once. The capture allowance is shared across experiments. When the next batch cannot fit, earlier recordings stay intact.

### Open a shell on any node

Use the **SSH into a container** section under **Tunnels** to copy a command for a running client, router, server, gateway or controller. The local host needs Docker, OpenSSH and `ssh-keygen`. Run these commands in the project directory. Put `--port 8093` before the node name or option when using a dashboard at port 8093.

~~~sh
python3 -m lab ssh --list
python3 -m lab ssh client-a-north
python3 -m lab ssh gateway 'ip -4 route'
python3 -m lab ssh allowed-web 'ss -lnt'
~~~

For regular OpenSSH and SFTP clients, generate a configuration for the current containers. Regenerate it after a restart, rebuild or provider change.

~~~sh
config=$(python3 -m lab ssh --config)
ssh -F "$config" router-b
sftp -F "$config" restricted-web
~~~

The launcher pins host keys through local Docker and starts an SSH server for each session over a Docker stream. It keeps the project key in the ignored `var/ssh/` folder. There is no SSH listener, shared password, root login or forwarding. The `lab` account can run programs and write to its 8 MiB temporary home. Restarting the container clears the home. The system filesystem stays read-only and the original network restrictions apply. Only give local Docker access to trusted operators. Commands inside a node can change experiment traffic and appear in packet recordings.

## Follow a request

- **Client access.** Each client has a private link to its provider router. The domestic resolver answers the lab’s fictional names without using an upstream resolver. An unused name and a response carrying the request identifier provide evidence of fresh domestic access.
- **International path.** Both simulated foreign sites are local containers beyond the inspection gateway. The gateway can observe both sides of the forwarding path. The dashboard displays selected protocol fields and where they were visible. A route withdrawn at the provider can stop a request before the gateway sees it.
- **Control plane.** A separate Unix socket carries scenario changes, acknowledgements and recording data. The dashboard shows what was requested, which nodes applied each revision and what the client observed. A new request records the applied revision at its start and flags a change during the request.
- **Evidence.** DNS and web fixtures report their simulated decisions. Gateway observations link to capture files and original frame numbers. A packet may appear at several observation points. Each fixture or address policy decision has its own count. Recorder loss, missing stages and simulated packet loss have separate outcomes.
- **Isolation.** Dedicated Docker links carry only test traffic. Container firewalls, explicit routes, disabled IPv6 and the absence of default routes enforce the data boundary. Data links have no NAT. The lab resolver handles test lookups, and container firewalls block Docker’s embedded DNS address. The dashboard binds to host loopback and its container allows reply traffic. No lab container mounts the Docker socket.

## Experiments

The nine original scenarios remain in the control panel. **Build an experiment** adds independent rules for individual clients, providers, provinces, regions or the whole lab. Add a step to change the rules during playback. In a manual run, **Change current methods** records a new step and leaves the remaining planned steps available. Use the route diagram and request trace to see the earliest observed failure. Compare provider and location pairs in equivalent observation windows in **Saved experiments**. A rule can be enabled even when a request never reaches it.

| Scenario | What changes and what to compare |
| --- | --- |
| DNS interference | The lab resolver refuses a restricted test name. New requests fail during resolution while an existing download can continue. |
| IP connectivity failure | The gateway rejects the selected clients’ route to the restricted test address. DNS can still succeed. |
| HTTP filtering | The restricted HTTP fixture returns a denial. The same site’s HTTPS endpoint remains usable in this scenario. |
| HTTPS disruption | The restricted TLS fixture closes an affected connection during the handshake. The gateway records visible handshake metadata. |
| Regional outage | One region or provider loses both outside routes. Other clients provide the comparison. |
| International shutdown | Every active client loses both outside routes. Fresh domestic DNS and web requests continue. |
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

Use the public manifest importer for reviewed publishable sources. Use the private review command for a separately authorized capture and its offline REA analysis. Both workflows accept evidence from different observation points. Read the [evidence format](evidence/README.md) for scope and retention details.

## Generate a feedback ZIP

On **Live network**, select **Generate feedback**. For ten seconds, the running clients make fresh DNS, HTTP and HTTPS requests to the domestic service and both simulated international destinations. Select **Download feedback ZIP** when the recording finishes. The ZIP includes a summary, request timings, event history and packet captures with checksums. The recording also stays in **Saved experiments**.

The terminal command runs the same short recording in the local lab.

~~~sh
python3 -m lab feedback --output filtering-feedback.zip
~~~

For diagnostics on your own network without Docker, use the organizer’s HTTPS profile or the offline mode. The standalone tool records only its own session measurements. [Standalone volunteer guide](volunteer/README.md)

### Submission email

The organizer will list the submission address here. Review your ZIP and attach it to an email you send yourself.

The volunteer review screen is hidden by default. Import and review a volunteer ZIP privately from the local terminal. The first successful private import enables automatic local trials for eligible observations. The owner still approves each revision.

~~~sh
python3 -m lab review import /path/to/volunteer-report.zip
python3 -m lab review status
python3 -m lab review resolve REPORT_ID shatel
python3 -m lab review link SECONDARY_REPORT_ID PRIMARY_REPORT_ID
python3 -m lab review corroborate REPORT_ID polygon-2024 --same-test
python3 -m lab review decide TRIAL_ID approve
python3 -m lab review rollback PRESET_ID 0
~~~

When a volunteer’s selected ISP and observed ASN disagree, the review keeps both values and requires an attribution decision. A report, its packet summary and the same privately analyzed recording count as one session. Three comparable sessions or independent corroboration are required before approving a tested revision. Use the IDs shown by the status command. The lab checks the 30-day expiry of detailed reports, private capture references and associated trial recordings on startup and while running. The source files and email copies have separate retention.

The private status output flags reports with identical attempt timings and outcomes as possible overlaps. Link reports only when they describe one session. Use corroboration when the public case independently measured the same service and agrees with the report’s provider, period, location precision and protocol. Rollback selects an earlier profile revision for future runs. Saved recordings preserve the version they used.

For an explicitly enabled review screen set `LAB_FEEDBACK_REVIEW=1` when recreating the controller.

## Capacity and tests

The current Compose allocation is 1,022 MiB of container memory and two CPU cores in aggregate. The 2 GiB recording budget is shared across experiments. The host browser, Docker VM and separate REA analysis have their own resource costs.

~~~sh
python3 -m unittest discover -s tests
python3 tests/experiments.py --report var/scenarios.json
python3 tests/recovery.py
docker compose exec -T client-a-north python -m lab verify client-a-north
~~~

The topology generator reads the default roster in lab/topology.py and the shared provider catalog in volunteer/networks.json. After editing it, regenerate the checked-in definition with python3 scripts/compose.py and recheck aggregate resource limits.

With Playwright and Chromium installed, set `LAB_BROWSER_URL` to an idle test lab and run `LAB_BROWSER_RUN_TUNNELS=1 node tests/browser_filtering.js`. This opt-in test creates a single-repetition comparison, checks each of the 50 results and opens packet traces before and after reload.

Use a distinct project, data directory, port and private prefix for local failure tests. The example below uses 10.204 if that prefix is free.

~~~sh
LAB_PREFIX=10.204 python3 scripts/compose.py --output var/validation/compose-test.yaml
LAB_PORT=8091 LAB_DATA_DIR=./var/test-lab LAB_IMAGE=filtering-lab:review \
  docker compose --project-directory . -f var/validation/compose-test.yaml -p filtering-test up -d --build
python3 tests/expansion.py --url http://127.0.0.1:8091
~~~

See the [validation record](evidence/validation.md) for measured resource usage, scenario results and public evidence comparisons.
The [expansion validation](evidence/expansion-validation.md) covers combined experiments, historical recordings and the volunteer tools.
The [provider validation](evidence/provider-validation.md) covers the named profiles, live joins and current capacity checks.
