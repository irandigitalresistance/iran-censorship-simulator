"use strict";

const $ = id => document.getElementById(id);
const formatNumber = value => new Intl.NumberFormat().format(value);
const time = value => value ? new Date(value).toLocaleTimeString([], {hour12: false}) : "—";
const timestamp = value => value ? new Date(value).toLocaleString() : "—";
const bytes = value => value >= 1024 ** 3 ? (value / 1024 ** 3).toFixed(2) + " GiB" :
  (value / 1024 ** 2).toFixed(1) + " MiB";
const titleCase = value => value ? value[0].toUpperCase() + value.slice(1) : "";
const clean = value => String(value || "").replaceAll("-", " ");
let topology, status, manualRun = "", selectedClient = "", page = "live", renderedPhase = "";
let runList = [], removal = "", activeRun = "", generation = 0, requestPending = false;
let matrixState = new Map(), currentSummary = null, refreshing = false, traceSequence = 0;
let savedRun = "", savedRecord = null, savedTopology = null, savedChanges = [];
let referenceOffset = 0, comparisonRevision = 0;
let displayRun = "", displaySince = 0;
const displaySamples = new Map();

function element(tag, content, className) {
  const node = document.createElement(tag);
  if (content !== undefined) node.textContent = content;
  if (className) node.className = className;
  return node;
}

function message(text, error = false) {
  for (const id of ["notice", "saved-notice"]) {
    const node = $(id);
    if (!node) continue;
    node.hidden = !text;
    node.textContent = text || "";
    node.classList.toggle("error", error);
  }
}

async function api(path, body) {
  const settings = body === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
  };
  const response = await fetch(path, settings);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Could not read the lab controller");
  return data;
}

function badge(text, tone = "") {
  return element("span", text, ("pill " + tone).trim());
}

function optionList(select, options, selected) {
  const old = selected ?? select.value;
  select.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
  if (options.some(([value]) => value === old)) select.value = old;
}

function table(headers, records, empty) {
  if (!records.length) return element("p", empty, "empty");
  const node = element("table", undefined, "data-table");
  const head = node.createTHead().insertRow();
  for (const name of headers) {
    const cell = element("th", name);
    cell.scope = "col";
    head.append(cell);
  }
  const body = node.createTBody();
  for (const values of records) {
    const row = body.insertRow();
    for (const value of values) {
      const cell = row.insertCell();
      if (value instanceof Node) {
        cell.append(value);
        if (value.tagName === "BUTTON") row.dataset.interactive = "";
      } else {
        cell.textContent = value ?? "—";
      }
    }
  }
  return node;
}

function button(label, listener, className = "table-link") {
  const node = element("button", label, className);
  node.type = "button";
  node.addEventListener("click", listener);
  return node;
}

function effectiveTopology() {
  return activeRun && activeRun === savedRun && status?.state.run !== activeRun && savedTopology ?
    savedTopology : topology;
}

function providerName(slot, view = effectiveTopology()) {
  return view.providers?.[slot]?.name || "Provider " + slot.toUpperCase();
}

function locationName(client, view = effectiveTopology()) {
  return view.locations?.[client.location || client.region]?.en || titleCase(client.location || client.region);
}

function clientLabel(client, view = effectiveTopology()) {
  return client ? providerName(client.provider, view) + " · " + locationName(client, view) : "—";
}

function refreshClients(view) {
  optionList($("filter-client"), [["", "All clients"], ...view.clients.map(c => [c.name, clientLabel(c, view)])]);
  if (!view.clients.some(client => client.name === selectedClient)) selectedClient = view.clients[0]?.name;
}

function severity(outcome) {
  if (["ok", "complete", "received", "answered", "connected", "progress", "applied"].includes(outcome)) return "ok";
  if (["blocked", "http-rejected", "http-redirected", "dns-redirected"].includes(outcome)) return "blocked";
  if (/failed|error|stalled|incomplete/.test(outcome || "")) return "failed";
  if (["baseline", "experiment", "recovery", "active"].includes(outcome)) return "active";
  return "";
}

function reachLabel(outcome) {
  if (outcome === "ok") return "Reachable";
  if (outcome === "http-rejected" || outcome === "blocked") return "Restricted";
  if (["http-redirected", "dns-redirected"].includes(outcome)) return "Redirected";
  if (outcome === "dns-failed") return "DNS failed";
  if (outcome === "tcp-failed") return "TCP failed";
  if (outcome === "tls-failed") return "TLS failed";
  if (outcome === "udp-failed") return "UDP failed";
  return outcome ? "Unavailable" : "Pending";
}

function showPage(name, {key = "", record = true, focus = false} = {}) {
  if (name === "feedback" && !topology.feedback_review) {
    name = "live";
    key = "";
    if (!record) window.history.replaceState(null, "", "#live");
  }
  if (!$("page-" + name)) name = "live";
  generation += 1;
  page = name;
  if (name === "live") manualRun = /^[a-f0-9]{16}$/.test(key) ? key : "";
  if (record) {
    const hash = name === "live" && !key ? "#live" : "#" + name + (key ? "/" + encodeURIComponent(key) : "");
    if (location.hash !== hash) window.history.pushState(null, "", hash);
  }
  for (const item of document.querySelectorAll("nav [data-page]")) {
    if (item.dataset.page === name) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
    $("page-" + item.dataset.page).hidden = item.dataset.page !== name;
  }
  if (focus) {
    const title = $("page-" + name).querySelector("h1");
    title.tabIndex = -1;
    title.focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
  if (name === "methods" || name === "history") window.LabGuide?.show(name, key);
  if (name === "access") window.LabAccess.show(key);
  if (name === "tunnels") window.LabTunnels.show(key);
  if (name === "feedback") window.LabFeedback?.show();
  if (name === "providers") window.LabProviders?.show().catch(error => window.LabProviders.tell(error.message, true));
  if (name === "runs") loadRuns().catch(error => message(error.message, true));
  if (name === "evidence") refreshReferences();
  refresh();
}

function readLocation() {
  const [name, encoded = ""] = location.hash.slice(1).split("/", 2);
  let key = "";
  try { key = name === "access" ? encoded : decodeURIComponent(encoded); } catch {}
  showPage(name || "live", {key, record: false});
}

function runName(config) {
  const title = config?.name || topology.scenarios[config?.scenario] || config?.scenario || "Experiment";
  return config?.historical_variant && !title.includes("Hypothetical") ? title + " · Hypothetical variant" : title;
}

function effectiveConfig() {
  return status?.state.run === activeRun ? status.state : savedRecord?.config;
}

function renderRunSequence(state) {
  const holder = $("run-sequence");
  const steps = state.steps || [];
  holder.hidden = !state.run || steps.length < 1;
  if (holder.hidden) return;
  const markers = [{label: "Baseline", id: "baseline"}, ...steps.map((step, index) => ({
    label: step.label, id: step.step_id || step.id || "step-" + (index + 1),
  })), {label: "Recovery", id: "recovery"}];
  const nodes = markers.map(({label, id}, index) => {
    const current = id === state.step_id || (!state.step_id && index === state.step_index);
    const node = element("li", label);
    if (current) node.setAttribute("aria-current", "step");
    return node;
  });
  holder.replaceChildren(...nodes);
}

function renderConnection(info) {
  const ready = info.nodes.length === topology.nodes.length;
  $("online").textContent = (info.nodes.length + 1) + " / " + (topology.nodes.length + 1) + " containers online";
  document.querySelector(".online .dot").classList.toggle("ok", ready);
}

function renderEstimate(id, durations) {
  const holder = $(id);
  const model = status?.recording_model;
  holder.hidden = !model || durations.some(seconds => !Number.isInteger(seconds) || seconds < 3 || seconds > 600);
  if (holder.hidden) return;
  const seconds = durations.reduce((total, duration) => total + duration + model.seconds_per_stage, 0);
  const needed = model.fixed_bytes + seconds * model.bytes_per_second;
  const text = "Estimated recording " + bytes(needed) +
    (needed > status.free_bytes ? " · Shorten the stages to fit the available storage" : "");
  if (holder.textContent !== text) holder.textContent = text;
}

function renderQuickEstimate() {
  const seconds = Number($("seconds").value);
  renderEstimate("experiment-estimate", [seconds, seconds, seconds]);
}

function renderControl() {
  const state = status.state;
  const live = !!state.run;
  const controlledPhase = state.phase;
  const ready = status.nodes.length === topology.nodes.length;
  const busy = live || status.review_busy;
  renderConnection(status);
  $("start").disabled = busy || requestPending || !ready;
  $("generate-feedback").disabled = busy || requestPending || !ready;
  $("show-builder").disabled = busy || requestPending || !ready || !topology.methods?.length;
  $("experiment").hidden = live;
  $("control-extras").hidden = live;
  $("run-actions").hidden = !live;
  $("phase").textContent = status.review_busy ? "Local comparison" :
    live ? (state.step_label || titleCase(controlledPhase)) : titleCase(controlledPhase);
  $("phase").className = "pill " + severity(controlledPhase);
  $("running-tunnels").hidden = !state.tunnel;
  const advanceable = !state.tunnel && (controlledPhase === "baseline" || (controlledPhase === "experiment" && !!state.steps?.length));
  const applied = status.acks.filter(node => !node.error).length;
  $("apply").disabled = !advanceable || !!state.steady || requestPending || applied !== topology.nodes.length;
  $("apply").textContent = controlledPhase === "experiment" ? "Advance a step" : "Apply change";
  $("apply").dataset.action = controlledPhase === "experiment" ? "next" : "apply";
  $("restore").disabled = !!state.tunnel || controlledPhase !== "experiment" || requestPending || applied !== topology.nodes.length;
  const canRevise = live && controlledPhase === "experiment" && !state.auto && !state.trial && !!state.steps?.length;
  $("revise").hidden = !canRevise;
  $("revise").disabled = !canRevise || requestPending || applied !== topology.nodes.length;
  $("stop").disabled = ["idle", "draining", "finalizing"].includes(controlledPhase) || requestPending;
  $("acknowledgements").textContent = controlledPhase === "arming" ?
    status.recorders.length + " / " + topology.capture_nodes.length + " recorders connected" :
    applied + " / " + topology.nodes.length + " applied revision " + state.revision;
  $("control-note").textContent = live ?
    [runName(state), topology.scopes[state.scope],
      state.tunnel ? state.tunnel.client : state.diagnostic ? "Short probes across the lab" : state.transfer_site ?
        "Download from " + topology.sites[state.transfer_site] : ""].filter(Boolean).join(" · ") :
    status.review_busy ? "A local evidence comparison is in progress." :
      "Choose a scenario to establish a baseline, apply the change, and capture recovery.";
  renderRunSequence(state);
  if (!live) renderQuickEstimate();
  window.LabExperiments?.sync(state, ready && !status.review_busy, requestPending);
  if (status.notes.length && controlledPhase !== "idle") message(status.notes[0], true);
  $("metric-clients").textContent = status.nodes.filter(name => name.startsWith("client-")).length;
  $("metric-storage").textContent = bytes(status.quota_bytes);
  $("metric-free").textContent = bytes(status.free_bytes) + " available for captures";
  if (activeRun !== renderedPhase) {
    $("run-id").textContent = activeRun || "Ready to start";
    renderedPhase = activeRun;
  }
}

function renderFeedbackRecording(summary) {
  const holder = $("feedback-recording");
  holder.hidden = !summary || !effectiveConfig()?.diagnostic;
  if (holder.hidden) return;
  const live = status.state.run === activeRun;
  const link = $("feedback-download");
  const incomplete = !live && savedRecord.status === "incomplete";
  const requests = summary.probes.reduce((total, row) => total + row.count, 0);
  const count = formatNumber(requests) + " requests recorded";
  const text = live ? count + " · Collecting lab traffic" : incomplete ?
    count + " · " + (savedRecord.note || "Partial recording") :
    count + " · Packet captures, timings and outcomes are ready to share";
  const progress = $("feedback-recording-status");
  if (progress.textContent !== text) progress.textContent = text;
  link.hidden = live;
  if (!live) {
    const target = "/api/runs/" + activeRun + "/export";
    const label = incomplete ? "Download partial feedback ZIP" : "Download feedback ZIP";
    if (link.getAttribute("href") !== target) link.href = target;
    if (link.textContent !== label) link.textContent = label;
  }
}

function renderMatrix() {
  const view = effectiveTopology();
  const site = $("matrix-site").value;
  const protocol = $("matrix-protocol").value;
  const providers = [...new Set(view.clients.map(client => client.provider))];
  const locations = [...new Map(view.clients.map(client => [
    client.location || client.region, locationName(client, view),
  ])).entries()];
  const matrix = element("table", undefined, "matrix");
  matrix.setAttribute("aria-label", protocol + " access to " + topology.sites[site]);
  const head = matrix.createTHead().insertRow();
  for (const value of ["Location", ...providers.map(p => providerName(p, view))]) {
    const cell = element("th", value);
    cell.scope = "col";
    head.append(cell);
  }
  const body = matrix.createTBody();
  for (const [location, label] of locations) {
    const row = body.insertRow();
    const regionCell = element("th", label);
    regionCell.scope = "row";
    row.append(regionCell);
    for (const provider of providers) {
      const client = view.clients.find(c => (c.location || c.region) === location && c.provider === provider);
      const cell = row.insertCell();
      if (!client) {
        cell.textContent = "Not running";
        continue;
      }
      const recent = matrixState.get(client.name + "/" + site + "/" + protocol)?.outcome;
      const joins = status?.state.run === activeRun ? status?.joins :
        savedRun === activeRun ? savedRecord?.config?.topology_changes : [];
      const joined = joins?.find(change => change.added?.includes(client.name));
      const label = !recent && joined && $("matrix-phase").value === "baseline" && joined.step_id !== "baseline" ?
        "Had not joined" : reachLabel(recent);
      const target = button(label, () => {
        selectedClient = client.name;
        $("filter-client").value = client.name;
        renderPath();
        renderMatrix();
        loadTraffic().catch(error => message(error.message, true));
      }, "matrix-cell " + severity(recent));
      target.prepend(element("span", undefined, "dot " + severity(recent)));
      target.setAttribute("aria-label", clientLabel(client) + " · " + label);
      target.setAttribute("aria-pressed", String(selectedClient === client.name));
      target.dataset.client = client.name;
      cell.append(target);
    }
  }
  const focus = document.activeElement?.dataset?.client;
  $("matrix").replaceChildren(matrix);
  if (focus) $("matrix").querySelector('[data-client="' + focus + '"]')?.focus({preventScroll: true});
}

function renderPath(changes) {
  const view = effectiveTopology();
  const client = view.clients.find(c => c.name === selectedClient) || view.clients[0];
  const protocol = $("matrix-protocol").value;
  const site = $("matrix-site").value;
  const probe = matrixState.get(client.name + "/" + site + "/" + protocol);
  const outcome = probe?.outcome;
  const phase = probe?.step_label || stepLabel(probe?.step_id, probe?.phase);
  $("route-client").textContent = [clientLabel(client), phase, probe ? time(probe.time_ms) : ""].filter(Boolean).join(" · ");
  $("path-client").textContent = locationName(client, view) + " client";
  $("path-router").textContent = "Through " + providerName(client.provider, view);
  const dnsFailed = outcome === "dns-failed";
  const dnsRedirected = outcome === "dns-redirected";
  const resolved = probe && !dnsFailed && !dnsRedirected && (probe.stages?.dns != null || probe.dns_answer);
  const fixed = probe?.resolution === "fixed lab destination";
  $("path-dns").textContent = fixed ? "Fixed lab destination" : probe?.dns_answer || "Looks up the selected site";
  $("path-dns-state").replaceChildren(badge(fixed ? "Not applicable" : dnsFailed ? "Failed" : dnsRedirected ? "Redirected" : resolved ?
    "Resolved" : probe ? "Unconfirmed" : "Pending", dnsFailed ? "failed" : dnsRedirected ? "blocked" : resolved ? "ok" : ""));
  $("gateway-path-row").hidden = site === "domestic";
  const gatewayNotReached = dnsFailed || dnsRedirected;
  const pastGateway = probe && !gatewayNotReached && (outcome === "ok" ||
    ["tls-failed", "http-rejected", "http-redirected", "http-failed"].includes(outcome) ||
    probe.stages?.tcp != null);
  $("path-gateway-state").replaceChildren(badge(gatewayNotReached ? "Never reached" :
    pastGateway ? "On path" : probe ? "Unconfirmed" : "Pending", pastGateway ? "ok" : ""));
  $("path-target").textContent = topology.sites[site] || "Selected destination";
  $("path-outside").textContent = protocol + " · " + (site === "domestic" ? "Local branch" : "Outside site");
  $("path-result").replaceChildren(badge(gatewayNotReached ? "Never reached" : reachLabel(outcome),
    gatewayNotReached ? "" : severity(outcome)));
  const trace = $("path-trace");
  trace.hidden = !probe;
  if (probe) {
    const previous = trace.firstElementChild;
    const show = button("Open request trace", () => openTrace(activeRun, probe), "table-link");
    trace.replaceChildren(show);
    if (previous === document.activeElement) show.focus({preventScroll: true});
  }
  if (changes) {
    $("changes").textContent = changes.length ?
      time(changes[0].time_ms) + " · " + stepLabel(changes[0].step_id, changes[0].phase) + " · revision " + changes[0].revision :
      "Waiting for an experiment.";
  }
}

function configuredSteps(config = effectiveConfig()) {
  return (config?.steps || []).map((step, index) => ({
    ...step, step_id: step.step_id || step.id || "step-" + (index + 1),
  }));
}

function stepLabel(id, phase) {
  const explicit = configuredSteps().find(step => step.step_id === id)?.label ||
    savedChanges.find(change => change.step_id === id && change.step_label)?.step_label;
  return explicit || titleCase(clean(id || phase));
}

function bindPhase(filters, chosen) {
  if (!chosen) return;
  if (chosen.startsWith("step-")) filters.set("step_id", chosen);
  else filters.set("phase", chosen);
}

function updateStepOptions(summary) {
  const select = $("matrix-phase");
  const chosen = select.value;
  const planned = configuredSteps().map(step => step.step_id);
  const extra = new Set();
  for (const record of [...(summary?.probes || []), ...savedChanges]) {
    if (record.step_id?.startsWith("step-") && !planned.includes(record.step_id)) extra.add(record.step_id);
  }
  const steps = [...planned, ...[...extra].sort((a, b) => a.localeCompare(b, undefined, {numeric: true}))];
  const options = [["", "Latest"], ["baseline", "Baseline"], ["experiment", steps.length ? "Every change" : "Experiment"],
    ...steps.map(id => [id, stepLabel(id)]), ["recovery", "Recovery"]];
  const previous = [...select.options].map(item => [item.value, item.textContent]);
  if (JSON.stringify(previous) !== JSON.stringify(options)) optionList(select, options, chosen);
}

function matchesStep(event, filter) {
  return !filter || event.phase === filter || event.step_id === filter;
}

function renderProfileEvidence(config, view, probes) {
  const field = config.profile_evidence;
  const step = config.steps[0];
  const rows = field.observations.map(row => {
    const clients = new Set(view.clients.filter(client => client.provider_id === row.provider).map(client => client.name));
    const method = view.methods.find(entry => entry.id === row.method);
    const local = new Map();
    const attempts = probes.filter(probe => probe.step_id === step.id && clients.has(probe.client) &&
      probe.site === field.local_site && probe.protocol === field.protocol);
    for (const probe of attempts) {
      const label = clean(probe.outcome);
      local.set(label, (local.get(label) || 0) + probe.count);
    }
    const measured = [...local].map(([value, count]) => value + " (" + count + ")").join(", ");
    const name = Object.values(view.providers).find(provider => provider.id === row.provider)?.name;
    return [name || row.provider_name || titleCase(row.provider),
      [row.stage, row.outcome, row.sample_date].filter(Boolean).join(" · "),
      clients.size ? method?.label : "Provider absent",
      measured ? measured + " · " + attempts.reduce((count, item) => count + item.count, 0) + " total" : "No samples"];
  });
  const source = element("a", field.publication.title);
  source.href = field.publication.url; source.target = "_blank"; source.rel = "noopener noreferrer";
  const scroll = element("div", undefined, "table-scroll");
  scroll.append(table(["Provider", "Published observation", "Planned lab rule", "Recorded experiment outcomes"], rows, ""));
  const section = element("div", undefined, "guide-section");
  section.append(element("h3", "Research example and lab results"),
    element("p", field.destination + " · " + field.from + " to " + field.to), scroll, source);
  return section;
}

function renderStepEvidence(summary) {
  const panel = $("step-evidence");
  if (!activeRun) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  const chosen = $("matrix-phase").value || (status?.state.run === activeRun ? status.state.step_id : "");
  const site = $("matrix-site").value;
  const protocol = $("matrix-protocol").value;
  const config = effectiveConfig();
  const planned = configuredSteps(config);
  const rules = status?.state.run === activeRun && chosen === status.state.step_id ?
    (status.state.rules || []) :
    planned.filter(step => !chosen || chosen === "experiment" || step.step_id === chosen).flatMap(step => step.rules || []);
  const requestRows = summary.probes.filter(row => matchesStep(row, chosen) && row.site === site && row.protocol === protocol);
  const requests = requestRows.reduce((count, row) => count + row.count, 0);
  const succeeded = requestRows.filter(row => row.outcome === "ok").reduce((count, row) => count + row.count, 0);
  const outcomes = new Set(requestRows.filter(row => row.outcome !== "ok").map(row => row.client));
  const decisions = summary.decisions.filter(item => matchesStep(item, chosen) || !item.phase && !item.step_id);
  const observedMethods = new Set(decisions.map(row => row.rule_id || row.method).filter(Boolean));
  const show = chosen ? stepLabel(chosen) : "Entire recording";
  $("step-evidence-note").textContent = [show, topology.sites[site], protocol].filter(Boolean).join(" · ");
  const slot = $("step-evidence-content");
  const configuredOpen = Boolean(slot.querySelector("[data-configured][open]"));
  const configuredFocused = slot.querySelector("[data-configured] summary") === document.activeElement;
  const totals = element("dl", undefined, "step-totals");
  const counts = [[new Set(rules.map(rule => rule.id)).size, "Configured methods"], [observedMethods.size, "Methods with a recorded decision"],
    [requests, "Recorded requests"], [succeeded, "Reached destination"], [outcomes.size, "Clients with an unsuccessful request"]];
  for (const [value, label] of counts) {
    const cell = element("div");
    cell.append(element("dt", label), element("dd", formatNumber(value)));
    totals.append(cell);
  }
  const warning = element("p", "Request totals apply to the selected destination and protocol. A method may remain unobserved when an earlier stage stops the request.", "step-limit");
  slot.replaceChildren(totals, warning);
  const view = effectiveTopology();
  if (config?.profile_evidence && config.steps?.length) {
    slot.append(renderProfileEvidence(config, view, summary.probes));
  } else if (config?.reference) {
    slot.append(element("p", "Results below come from the lab. Open the historical source for the measured coverage."));
  }
  if (requests) {
    const counts = new Map();
    for (const row of requestRows) {
      const key = row.client;
      if (!counts.has(key)) counts.set(key, {attempts: 0, success: 0, failures: new Map()});
      const group = counts.get(key);
      group.attempts += row.count;
      group.success += row.outcome === "ok" ? row.count : 0;
      if (row.outcome !== "ok") {
        const label = [clean(row.outcome), clean(row.reason)].filter(Boolean).join(" · ");
        group.failures.set(label, (group.failures.get(label) || 0) + row.count);
      }
    }
    const moments = summary.timeline || [];
    const selected = moments.findLastIndex(row => matchesStep(row, chosen));
    const before = chosen ? moments[selected + 1]?.time_ms : null;
    const joins = status?.state.run === activeRun ? status.joins : config?.topology_changes;
    const byClient = view.clients.map(client => {
      const item = counts.get(client.name);
      const later = selected >= 0 && before && joins?.some(row =>
        row.time_ms >= before && row.added.includes(client.name));
      return [clientLabel(client, view), item ? item.attempts : later ? "Joined after this phase" : "No samples",
        item ? item.success : "—", item ? [...item.failures].map(([label, count]) => label + " (" + count + ")").join(", ") || "—" : "—"];
    });
    const wrapper = element("details", undefined, "configured-conditions");
    const scrolling = element("div", undefined, "table-scroll");
    scrolling.append(table(["Client", "Requests", "Reached", "Other outcomes"], byClient, ""));
    wrapper.append(element("summary", "Outcomes by provider and location"), scrolling);
    wrapper.open = !!slot.dataset.showClients;
    wrapper.addEventListener("toggle", () => { slot.dataset.showClients = wrapper.open ? "1" : ""; });
    slot.append(wrapper);
  }
  if (config?.sequence) {
    const recorded = new Map((summary.sessions || []).map(row => [row.session_index, row]));
    const selected = config.sequence.snapshot == null ? config.sequence.outcomes.keys() : [config.sequence.snapshot];
    const rows = [...selected].map(index => {
      const row = recorded.get(index);
      const planned = config.sequence.outcomes[index];
      return [index + 1, window.LabProviders.outcomeLabels[planned] || clean(planned),
        row ? [clean(row.outcome), clean(row.reason)].filter(Boolean).join(" · ") : "No sample",
        row ? button("Open trace", () => openTrace(activeRun, row)) : "—"];
    });
    const wrapper = element("div", undefined, "table-scroll");
    wrapper.append(table(["Session", "Planned outcome", "Recorded result", "Evidence"], rows, ""));
    slot.append(wrapper);
  }
  const joins = (status?.state.run === activeRun ? status?.joins :
    savedRun === activeRun && savedRecord?.config?.topology_changes) || [];
  if (joins.length) {
    slot.append(element("p", joins.map(join => time(join.time_ms) + " · " +
      join.added.map(name => clientLabel(view.clients.find(c => c.name === name), view)).join(", ")).join(" / ")));
  }
  if (rules.length) {
    const configured = element("details", undefined, "configured-conditions");
    configured.dataset.configured = "";
    configured.append(element("summary", "Inspect configured settings"));
    const listing = element("div", undefined, "table-scroll");
    listing.append(table(["Method", "Destination", "Clients", "Setting"], rules.map(rule => {
      const details = topology.methods.find(method => method.id === rule.id);
      return [details?.label || clean(rule.id), topology.sites[rule.site] || titleCase(rule.site),
        rule.clients.length, rule.value == null ? "—" : rule.value + " " + (details?.parameter?.unit || "")];
    }), ""));
    configured.append(listing);
    configured.open = configuredOpen;
    slot.append(configured);
    if (configuredFocused) configured.querySelector("summary").focus({preventScroll: true});
  }
  if (!decisions.length) return;
  const observed = element("div", undefined, "table-scroll");
  observed.append(table(["Recorded decision", "Method", "Protocol", "Events"], decisions.map(row => [
    row.method, topology.methods?.find(method => method.id === row.rule_id)?.label || "—", row.protocol,
    formatNumber(row.count),
  ]), ""));
  slot.append(observed);
}

function drawSummary(summary, probes) {
  currentSummary = summary;
  const gateway = summary.packets.filter(row => row.node === "gateway");
  const observed = gateway.reduce((sum, row) => sum + row.packets, 0);
  const decisions = summary.decisions.reduce((sum, row) => sum + row.count, 0);
  $("metric-packets").textContent = formatNumber(observed);
  $("metric-decisions").textContent = formatNumber(decisions);
  $("metric-method").textContent = summary.decisions.length ?
    [...new Set(summary.decisions.map(item => item.method))].join(", ") : "Logged blocks in this run";
  $("metric-forwarded").textContent = gateway.length ?
    gateway.map(row => row.protocol).join(" · ") + " at the gateway" : "Gateway capture observations";
  const next = new Map();
  for (const row of [...probes].sort((a, b) => b.time_ms - a.time_ms)) {
    const key = row.client + "/" + row.site + "/" + row.protocol;
    if (!next.has(key)) next.set(key, row);
  }
  matrixState = next;
  renderMatrix();
  renderPath();
  renderStepEvidence(summary);
}

function eventLabel(event) {
  if (event.kind === "packet") return event.stage || "Packet";
  if (event.kind === "decision") return event.method || "Filter decision";
  if (event.kind === "probe") return event.protocol + " visit";
  if (event.kind === "tunnel") return event.path === "direct" ? "Direct HTTP check" : event.protocol + " tunnel check";
  if (event.kind === "transfer") return "Download";
  return titleCase(clean(event.kind));
}

function selectedFilters() {
  const data = new URLSearchParams({limit: "50"});
  if ($("filter-client").value) data.set("client", $("filter-client").value);
  if ($("filter-protocol").value) data.set("protocol", $("filter-protocol").value);
  if ($("filter-site").value) data.set("site", $("filter-site").value);
  bindPhase(data, $("matrix-phase").value);
  if ($("filter-kind").value === "visible") data.set("visible", "1");
  else data.set("kind", $("filter-kind").value);
  return data;
}

async function loadTraffic() {
  const run = activeRun;
  if (!run) {
    $("traffic").replaceChildren(element("p", "Packets and decisions will appear when an experiment begins.", "empty"));
    return;
  }
  const filters = selectedFilters().toString();
  const rows = await api("/api/runs/" + run + "/events?" + filters);
  if (run !== activeRun || filters !== selectedFilters().toString()) return;
  const ingest = currentSummary?.ingest_p95_ms;
  $("traffic-note").textContent = ingest == null ?
    "Choose a request to follow DNS, connection setup, and observed packets." :
    "95% of recent events reach the controller within " + ingest + " ms.";
  const focused = document.activeElement?.dataset?.eventId;
  const records = rows.sort((a, b) => b.time_ms - a.time_ms || b.id - a.id).map(row => {
    const select = button(eventLabel(row), () => openTrace(run, row));
    select.dataset.eventId = String(row.id);
    const client = effectiveTopology().clients.find(c => c.name === row.client);
    const value = row.outcome || row.stage || row.direction || "observed";
    return [time(row.time_ms), client ? clientLabel(client) : row.node, select,
      titleCase(row.site) || "—", badge(clean(value), severity(value)),
      row.elapsed_ms !== undefined ? row.elapsed_ms + " ms" : row.bps ? formatNumber(row.bps) + " bit/s" : "—",
      row.step_label || stepLabel(row.step_id, row.phase)];
  });
  $("traffic").replaceChildren(table(["Time", "Client or node", "Observation", "Destination", "Result", "Measurement", "Step"], records, "No events match the selected filters."));
  if (status?.state.run === run) recordDisplayTimes(run, rows);
  if (focused) $("traffic").querySelector('[data-event-id="' + focused + '"]')?.focus({preventScroll: true});
}

function recordDisplayTimes(run, rows) {
  const now = Date.now();
  if (run !== displayRun) {
    displayRun = run;
    displaySince = now;
    displaySamples.clear();
  }
  for (const row of rows) {
    if (row.kind === "probe" && row.received_ms >= displaySince && !displaySamples.has(row.id)) {
      if (displaySamples.size >= 4096) displaySamples.delete(displaySamples.keys().next().value);
      displaySamples.set(row.id, {run, id: row.id, ms: now - row.time_ms});
    }
  }
}

async function openTrace(run, event) {
  const selection = ++traceSequence;
  $("trace-title").textContent = eventLabel(event);
  $("trace-meta").textContent = [
    event.client_label || clientLabel(effectiveTopology().clients.find(c => c.name === event.client)), event.site ? topology.sites[event.site] : "",
    event.step_label || stepLabel(event.step_id, event.phase), time(event.time_ms),
  ].filter(value => value && value !== "—").join(" · ");
  $("trace-events").replaceChildren(element("p", "Loading packet and decision references…"));
  if (!$("trace").open) $("trace").showModal();
  let details = [event];
  if (event.flow || event.dns_flow || event.request) {
    const query = new URLSearchParams();
    for (const key of ["flow", "dns_flow", "request"]) if (event[key]) query.set(key, event[key]);
    if (["probe", "tunnel"].includes(event.kind) && event.started_ms) {
      query.set("since_ms", event.started_ms - 800);
      query.set("until_ms", event.time_ms + 1200);
    }
    try {
      const related = await api("/api/runs/" + run + "/trace?" + query);
      details = related.length ? related : details;
      if (details.some(row=>row.trace_quality==="ambiguous")) {
        $("trace-meta").textContent += " · Overlapping requests. Packet attribution is uncertain.";
      }
    } catch (error) {
      message(error.message, true);
    }
  }
  if (selection !== traceSequence || !$("trace").open) return;
  const stages = event.kind === "probe" || (event.kind === "tunnel" && event.path === "direct") ?
    connectionStages(event) : null;
  const evidence = details.map(item => {
    const row = element("div", undefined, "trace-item");
    row.append(element("strong", (item.node || "Lab") + " · " + eventLabel(item)));
    row.append(element("small", [
      time(item.time_ms), item.step_label || stepLabel(item.step_id, item.phase), item.revision ? "Revision " + item.revision : "",
      item.interface, item.direction, item.file ? item.file + " · frame " + item.frame : "",
    ].filter(Boolean).join(" · ")));
    const fragments = [item.outcome, item.detail, item.field, item.qname, item.dns_answer, item.tls,
      event.kind === "tunnel" ? item.flow : "",
      item.kind === "tunnel" ? item.elapsed_ms + " ms · " + item.resolution : "",
      item.wire_bytes != null ? item.wire_bytes + " bytes on the wire" : ""];
    if (item.stages) for (const [name, ms] of Object.entries(item.stages)) fragments.push(clean(name).toUpperCase() + " " + ms + " ms");
    if (item.end_revision && item.end_revision !== item.revision) fragments.push("Request overlapped a control change");
    row.append(element("p", fragments.filter(Boolean).join(" · ")));
    return row;
  });
  if (stages) evidence.unshift(stages);
  if (event.kind === "tunnel") {
    const overview = element("section", undefined, "tunnel-evidence");
    const route = event.path === "direct" ? "Direct HTTP with domestic DNS" :
      event.protocol + " to allowed-web on TCP " + event.relay_port + ", then HTTP to restricted.test";
    overview.append(element("strong", route),
      element("p", event.outcome === "ok" ? "The destination returned HTTP 200 and the matching response token." :
        "Client outcome · " + clean(event.outcome) + (event.reason ? " · " + event.reason : "")));
    if (event.relay_port) overview.append(element("p",
      "Relay packets are matched by client, port and probe time. The request token identifies the destination exchange."));
    evidence.unshift(overview);
  }
  $("trace-events").replaceChildren(...evidence);
}

function connectionStages(event) {
  const fragment = element("section", undefined, "trace-stages");
  fragment.append(element("h3", "Connection stages"));
  const datagram = ["UDP", "QUIC model", "IPv6 model"].includes(event.protocol);
  const order = [["dns", "DNS"], ["tcp", "TCP"], ["tls", "TLS"], ["first_response", "HTTP reply"]];
  if (datagram) order.splice(1, 3, ["udp", "Datagram"]);
  if (event.protocol === "DNS TCP") order.splice(0, 4, ["resolver_tcp", "TCP to resolver"], ["dns", "DNS reply"]);
  if (["DoT", "DoH"].includes(event.protocol)) {
    order.splice(order.length - 1, 1, ["encrypted_dns", "Encrypted DNS"]);
  }
  if (event.protocol === "Protocol") order.splice(2);
  const httpError = ["http-rejected", "http-redirected", "http-failed", "http-error"];
  const earlier = {dns: ["dns-failed", "dns-redirected"], tcp: ["tcp-failed"], tls: ["tls-failed"],
    udp: ["udp-failed"], first_response: httpError, encrypted_dns: [...httpError, "encrypted_dns-failed"]};
  let stopped = false;
  const list = element("ol");
  for (const [key, label] of order) {
    const timing = event.stages?.[key];
    const failed = earlier[key]?.includes(event.outcome);
    const applicable = !(key === "tls" && ["HTTP", "HTTP path"].includes(event.protocol)) && !(key === "dns" && datagram);
    let [status, tone] = ["Unknown", ""];
    if (!applicable) status = "Not applicable";
    else if (stopped) status = "Never reached";
    else if (failed) [status, tone] = [reachLabel(event.outcome), severity(event.outcome)];
    else if (timing != null) [status, tone] = [timing + " ms", "ok"];
    if (failed) stopped = true;
    const entry = element("li");
    entry.append(element("strong", label), badge(status, tone));
    list.append(entry);
  }
  fragment.append(list);
  return fragment;
}

async function loadRuns() {
  runList = await api("/api/runs");
  const records = runList.map(run => {
    const select = button(runName(run.config), () => showPage(run.config.tunnel ? "tunnels" : "live", {key: run.id}));
    const actions = element("div");
    if (run.status !== "active") {
      const link = element("a", "Export ZIP");
      link.href = "/api/runs/" + run.id + "/export";
      actions.append(link, document.createTextNode("  ·  "), button("Remove", () => {
        removal = run.id;
        $("remove-dialog").showModal();
      }));
    }
    const scope = run.config.tunnel?.client || (run.config.topology?.scopes || {})[run.config.scope] || (run.config.steps?.length ? "Assigned per method" : run.config.scope);
    return [timestamp(run.start_ms), select, scope,
      badge(run.status, severity(run.status)), run.note || "—", actions];
  });
  $("saved").replaceChildren(table(["Started", "Scenario", "Scope", "Recording", "Notes", "Actions"], records, "No experiments saved yet."));
  const options = [["", "Choose a recording"], ...runList.filter(run => run.status !== "active")
    .map(run => [run.id, runName(run.config) + " · " + timestamp(run.start_ms)])];
  optionList($("compare-a"), options);
  optionList($("compare-b"), options);
}

function identityKey(client, view) {
  const identity = client.provider_id || view.providers?.[client.provider]?.id ||
    "legacy-" + providerName(client.provider, view);
  return identity + "/" + (client.location || client.region);
}

async function compare() {
  const revision = ++comparisonRevision;
  const ids = [$("compare-a").value, $("compare-b").value];
  const target = $("comparison");
  if (!ids[0] || !ids[1] || ids[0] === ids[1]) {
    target.replaceChildren(element("p", "Select two different saved experiments.", "empty"));
    return;
  }
  target.replaceChildren(element("p", "Comparing matching samples…", "empty"));
  const sources = await Promise.all(ids.map(async id => {
    const [manifest, summary] = await Promise.all([api("/api/runs/" + id + "/manifest"),
      api("/api/runs/" + id + "/summary")]);
    const clients = new Map(manifest.topology.clients.map(client => [identityKey(client, manifest.topology), client]));
    const all = summary.timeline || [];
    const moments = all.filter(item => ["baseline", "experiment", "recovery"].includes(item.phase));
    const steps = new Map(moments.map(item => {
      const ending = all.find(next => next.time_ms > item.time_ms)?.time_ms || manifest.run.end_ms;
      return [item.phase + "/" + item.step_id, [item.time_ms, ending]];
    }));
    return {manifest, clients, steps};
  }));
  if (page !== "runs" || revision !== comparisonRevision) return;
  const common = [...sources[0].clients.keys()].filter(key => sources[1].clients.has(key));
  optionList($("compare-client"), [["", "All matching clients"], ...common.map(key => [
    key, clientLabel(sources[0].clients.get(key), sources[0].manifest.topology),
  ])]);
  const selected = $("compare-client").value;
  const keys = selected ? [selected] : common;
  if (!keys.length) {
    target.replaceChildren(element("p", "No matching provider and location across the chosen recordings.", "empty"));
    return;
  }
  const protocol = $("compare-protocol").value;
  const site = $("compare-site").value;
  const rows = [];
  for (const [stepKey, first] of sources[0].steps) {
    const second = sources[1].steps.get(stepKey);
    if (!second) continue;
    const windows = [first, second];
    const duration = Math.min(...windows.map(([start, end]) => end - start));
    const joinOffsets = sources.map(({manifest, clients}, i) => {
      const joins = manifest.topology_changes || [];
      return Math.max(0, ...keys.map(key => {
        const node = clients.get(key).name;
        return (joins.find(change => change.added?.includes(node))?.time_ms || windows[i][0]) - windows[i][0];
      }));
    });
    const overlap = Math.max(...joinOffsets);
    const stepLabel = stepKey.split("/").map(value => titleCase(clean(value))).filter((value, i, all) =>
      i === 0 || value !== all[0]).join(" · ");
    if (overlap >= duration) {
      rows.push([stepLabel, "No shared observation window", "—", "—"]);
      continue;
    }
    const parts = await Promise.all(ids.map((id, i) => api("/api/runs/" + id + "/summary?" +
      new URLSearchParams({since_ms: windows[i][0] + overlap, until_ms: windows[i][0] + duration}))));
    if (page !== "runs" || revision !== comparisonRevision) return;
    const step = stepKey.split("/")[1];
    const measured = parts.map((part, i) => {
      const clientNames = new Set(keys.map(key => sources[i].clients.get(key).name));
      const samples = part.probes.filter(row => row.step_id === step && row.site === site &&
        row.protocol === protocol && clientNames.has(row.client));
      const attempted = samples.reduce((sum, row) => sum + row.count, 0);
      const successes = samples.filter(row => row.outcome === "ok").reduce((sum, row) => sum + row.count, 0);
      return attempted ? successes + " / " + attempted + " reached" : "No samples";
    });
    rows.push([stepLabel, Math.round((duration - overlap) / 100) / 10 + " s of shared observation", ...measured]);
  }
  const incomplete = sources.some(value => value.manifest.run.status !== "complete");
  target.replaceChildren(element("p", keys.length + " matched client" + (keys.length === 1 ? "" : "s") +
    " · " + protocol + " · " + topology.sites[site] + (incomplete ? " · At least one recording is incomplete" : "")),
  table(["Phase or step", "Coverage", "First run", "Second run"], rows, "No matching phases."));
}

async function renderReferences(offset) {
  const limit = 80;
  const payload = await api("/api/references?limit=" + limit + "&offset=" + offset);
  if (page !== "evidence" || offset !== referenceOffset) return;
  const references = Array.isArray(payload) ? payload.slice(offset, offset + limit) : (payload.references || payload.items || []);
  const total = Array.isArray(payload) ? payload.length : payload.total || references.length;
  referenceOffset = offset + references.length;
  $("reference-pages").hidden = total <= limit;
  $("reference-next").disabled = referenceOffset >= total;
  $("reference-count").textContent = referenceOffset + " of " + total + " shown";
  if (!references.length) {
    $("reference-list").replaceChildren(element("div", "No public or authorized reference observations have been imported.", "panel reference"));
    return;
  }
  const cards = references.map(ref => {
    const panel = element("article", undefined, "panel reference");
    panel.append(element("h2", ref.title), element("small", [
      ref.origin === "public" ? "Public research" : "Authorized capture",
      ref.observed_at, ref.vantage,
    ].filter(Boolean).join(" · ")));
    panel.append(element("p", ref.scope));
    const points = element("ul");
    for (const observation of ref.observations) points.append(element("li", observation));
    panel.append(points, element("p", ref.limitations));
    if (ref.citation?.startsWith("https://")) {
      const link = element("a", "Research source");
      link.href = ref.citation;
      link.rel = "noopener noreferrer";
      link.target = "_blank";
      panel.append(link);
    }
    return panel;
  });
  if (offset) $("reference-list").append(...cards);
  else $("reference-list").replaceChildren(...cards);
}

function refreshReferences(more = false) {
  if (!more) {
    referenceOffset = 0;
    $("reference-list").replaceChildren(element("p", "Loading research evidence…", "empty"));
  }
  $("reference-next").disabled = true;
  renderReferences(referenceOffset).catch(error => {
    const warning = element("p", error.message, "notice error");
    if (more) {
      $("reference-list").append(warning);
      $("reference-next").disabled = false;
    } else $("reference-list").replaceChildren(warning);
  });
}

async function refresh() {
  if (!topology || requestPending || refreshing) return;
  refreshing = true;
  const version = ++generation;
  try {
    const info = await api("/api/status");
    if (version !== generation) return;
    status = info;
    if (info.topology_version !== undefined && info.topology_version !== topology.version) {
      const updated = await api("/api/topology");
      if (version !== generation) return;
      Object.assign(topology, updated);
      optionList($("scope"), Object.entries(topology.scopes));
      refreshClients(effectiveTopology());
    }
    renderConnection(info);
    $("metric-roster").textContent = Object.keys(topology.providers || {}).length + " providers";
    $("show-session-builder").disabled = !!info.state.run || !!info.review_busy;
    if (page === "providers") {
      await window.LabProviders?.refresh(status);
      return;
    }
    if (page === "tunnels") {
      await window.LabTunnels.refresh(info);
      return;
    }
    if (page !== "live") return;
    if (!manualRun && !info.state.run && !info.last_run && !runList.length) {
      runList = await api("/api/runs");
    }
    activeRun = manualRun || info.state.run || info.last_run || runList[0]?.id || "";
    renderControl();
    if (activeRun) {
      const run = activeRun;
      const phase = $("matrix-phase").value;
      const liveStep = info.state.run === run && ["baseline", "experiment", "recovery"].includes(info.state.phase) ?
        info.state.step_id || info.state.phase : "";
      const probeFilters = new URLSearchParams({site: $("matrix-site").value,
        protocol: $("matrix-protocol").value});
      bindPhase(probeFilters, phase || liveStep);
      const saved = info.state.run === run || savedRun === run ? null : api("/api/runs/" + run + "/manifest");
      const [summary, probes, changes, runRecord] = await Promise.all([
        api("/api/runs/" + run + "/summary"),
        api("/api/runs/" + run + "/latest?" + probeFilters),
        api("/api/runs/" + run + "/events?kind=change&limit=24"),
        saved,
      ]);
      if (version !== generation || run !== activeRun || page !== "live" || phase !== $("matrix-phase").value) return;
      savedChanges = changes.slice().sort((a, b) => b.time_ms - a.time_ms);
      if (runRecord?.run) {
        savedRun = run;
        savedRecord = runRecord.run;
        savedTopology = runRecord.topology;
      }
      const view = effectiveTopology();
      if ($("filter-client").dataset.view !== run + ":" + view.version) {
        refreshClients(view);
        $("filter-client").dataset.view = run + ":" + view.version;
      }
      updateStepOptions(summary);
      drawSummary(summary, probes);
      renderPath(savedChanges);
      renderFeedbackRecording(summary);
    } else {
      matrixState.clear();
      savedChanges = [];
      currentSummary = null;
      updateStepOptions(null);
      renderMatrix();
      renderPath([]);
      $("step-evidence").hidden = true;
      renderFeedbackRecording(null);
    }
    await loadTraffic();
  } catch (error) {
    $("online").textContent = "Controller unavailable";
    document.querySelector(".online .dot").classList.remove("ok");
    if (page === "live") message(error.message, true);
    if (page === "tunnels") window.LabTunnels.error(error.message);
  } finally {
    refreshing = false;
  }
}

async function command(path, config, {report = true} = {}) {
  if (requestPending) {
    if (!report) throw new Error("Another control change is in progress.");
    return;
  }
  requestPending = true;
  generation += 1;
  if (path === "/api/diagnostics") $("feedback-recording").hidden = true;
  if (status) renderControl();
  try {
    const result = await api(path, config);
    if (path === "/api/runs" || path === "/api/diagnostics") $("matrix-phase").value = "";
    manualRun = "";
    runList = [];
    message("");
    return result;
  } catch (error) {
    if (!report) throw error;
    message(error.message, true);
  } finally {
    requestPending = false;
    if (page === "live") refresh();
    if (page === "runs") loadRuns().catch(error => message(error.message, true));
  }
}

function prepareExperiment(idea) {
  showPage("live");
  const rule = idea.steps?.flatMap(step => step.rules || [])[0];
  const method = topology.methods?.find(item => item.id === rule?.id);
  if (method) {
    const site = rule.site || method.default_site;
    $("matrix-site").value = topology.sites[site] ? site : "allowed";
    const protocol = {"dns-tcp": "DNS TCP", "dns-dot": "DoT", "dns-doh": "DoH", "udp-drop": "UDP",
      "protocol-policy": "Protocol", "quic-example": "QUIC model", "ipv6-example": "IPv6 model",
      "http-path": "HTTP path"};
    $("matrix-protocol").value = protocol[method.id] || (method.stage === "HTTP" ? "HTTP" : "HTTPS");
    renderMatrix();
    renderPath();
  }
  window.LabExperiments.open(idea);
}

async function initialize() {
  topology = await api("/api/topology");
  $("show-feedback-review").hidden = !topology.feedback_review;
  optionList($("scenario"), Object.entries(topology.scenarios), "http");
  optionList($("scope"), Object.entries(topology.scopes), "region:north");
  const siteOptions = Object.entries(topology.sites);
  optionList($("matrix-site"), siteOptions, "allowed");
  optionList($("filter-site"), [["", "All locations"], ...siteOptions]);
  const protocols = ["HTTP", "HTTPS", "DNS TCP", "DoT", "DoH", "HTTP path", "TLS name", "UDP", "Protocol", "QUIC model", "IPv6 model"];
  optionList($("matrix-protocol"), (topology.methods?.length ? protocols : protocols.slice(0, 2)).map(p => [p, p]), "HTTP");
  refreshClients(topology);
  optionList($("filter-protocol"), [["", "All protocols"], ...[...protocols, "DNS", "IP", "TLS", "TCP", "ICMP",
    ...(topology.tunnels || []).map(p => p.label)].map(p => [p, p])]);
  selectedClient = topology.clients[0].name;
  const context = {$, api, badge, button, clean, clientLabel, locationName, providerName, element, message, optionList, table, titleCase, topology,
    navigate: showPage, activePage: () => page, getStatus: () => status,
    command: (path, data) => command(path, data, {report: false}),
    build: prepareExperiment, renderEstimate, openTrace};
  window.LabGuide?.init(context);
  window.LabAccess.init(context);
  window.LabTunnels.init(context);
  window.LabProviders?.init(context);
  window.LabExperiments?.init(context);
  if (topology.feedback_review) window.LabFeedback?.init(context);
  $("generate-feedback").addEventListener("click", () => command("/api/diagnostics", {}));
  $("find-methods").addEventListener("click", () => showPage("methods", {focus: true}));
  $("manage-providers").addEventListener("click", () => showPage("providers", {focus: true}));
  $("manage-live-providers").addEventListener("click", () => showPage("providers", {focus: true}));
  $("revise").addEventListener("click", () => window.LabExperiments?.revise(status.state));
  for (const id of ["matrix-site", "matrix-protocol"]) $(id).addEventListener("change", () => {
    renderMatrix();
    renderPath();
    if (currentSummary) renderStepEvidence(currentSummary);
    refresh();
  });
  $("matrix-phase").addEventListener("change", refresh);
  $("experiment").addEventListener("submit", event => {
    event.preventDefault();
    command("/api/runs", {scenario: $("scenario").value, scope: $("scope").value,
      seconds: Number($("seconds").value), auto: $("automatic").checked});
  });
  $("seconds").addEventListener("input", renderQuickEstimate);
  $("scenario").addEventListener("change", () => {
    if ($("scenario").value === "shutdown") $("scope").value = "all";
    if ($("scenario").value === "regional" && $("scope").value === "all") $("scope").value = "region:north";
    $("scope").disabled = $("scenario").value === "shutdown";
  });
  for (const node of document.querySelectorAll("[data-action]")) node.addEventListener("click",
    () => command("/api/action", {action: node.dataset.action, revision: status.state.revision}));
  for (const node of document.querySelectorAll("nav [data-page]")) node.addEventListener("click", () =>
    showPage(node.dataset.page, {focus: true}));
  window.addEventListener("hashchange", readLocation);
  for (const id of ["filter-client", "filter-kind", "filter-protocol", "filter-site"]) $(id).addEventListener("change", () =>
    loadTraffic().catch(error => message(error.message, true)));
  $("reference-next").addEventListener("click", () => refreshReferences(true));
  $("close-trace").addEventListener("click", () => $("trace").close());
  $("compare").addEventListener("click", () => compare().catch(error => message(error.message, true)));
  for (const id of ["compare-client", "compare-site", "compare-protocol"]) {
    $(id).addEventListener("change", () => compare().catch(error => message(error.message, true)));
  }
  for (const node of document.querySelectorAll("[data-close-remove]")) node.addEventListener("click", () => $("remove-dialog").close());
  $("confirm-remove").addEventListener("click", () => {
    $("remove-dialog").close();
    command("/api/remove", {run: removal});
  });
  readLocation();
  setInterval(refresh, 720);
  window.labDisplaySamples = () => [...displaySamples.values()];
}

initialize().catch(error => message(error.message, true));
