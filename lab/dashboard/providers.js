"use strict";

window.LabProviders = (() => {
  let ui, data, evidence, preview, recentStatus, selectedCase;
  let outcomes = ["reset", "success"];
  const outcomeLabels = {
    success: "Success", reset: "TCP reset during TLS setup", "tls-close": "TLS setup closed",
    "dns-unexpected": "Unexpected DNS answer", "dns-timeout": "DNS timeout",
    "http-denied": "HTTP denial", "tcp-timeout": "TCP connection timeout",
  };

  function tell(text, error = false) {
    const node = ui.$("provider-notice");
    node.textContent = text;
    node.hidden = !text;
    node.classList.toggle("error", error);
  }

  function queueCommand(id) {
    const port = location.port ? " --port " + Number(location.port) : "";
    return "python3 -m lab providers apply " + id + port;
  }

  function drawRequests(status) {
    const serialized = JSON.stringify(status);
    if (serialized === recentStatus) return;
    recentStatus = serialized;
    ui.$("launcher-status").textContent = status.launcher ? "Local launcher connected" :
      "Local launcher offline. The dashboard will show a CLI command after you queue a change.";
    const rows = status.requests.map(job => {
      const row = ui.element("article", undefined, "provider-request");
      const key = job.selection.provider;
      const name = data.providers[key]?.en || key.toUpperCase();
      const statusText = ({queued: "Queued", provisioning: "Starting containers", staging: "Checking readiness",
        complete: "Added", failed: "Addition failed", cancelled: "Cancelled"})[job.status];
      row.append(ui.element("strong", name + " · " + statusText));
      if (job.joined_ms) row.append(ui.element("div", new Date(job.joined_ms).toLocaleString()));
      if (job.detail) row.append(ui.element("p", job.detail));
      if (["queued", "provisioning", "staging"].includes(job.status) && !status.launcher) {
        const command = queueCommand(job.id);
        row.append(ui.element("code", command), ui.button("Copy command", () => {
          navigator.clipboard.writeText(command).then(() => tell("Command copied.")).catch(() => {
            tell("Select the command text to copy it.");
          });
        }));
      }
      if (job.status === "queued") row.append(ui.button("Cancel", async () => {
        try {
          await ui.api("/api/providers/cancel", {id: job.id});
          await refresh(ui.getStatus());
        } catch (error) {
          tell(error.message, true);
        }
      }));
      return row;
    });
    ui.$("provider-requests").replaceChildren(...rows);
  }

  function locations() {
    return Object.entries(data.regions).concat(
      Object.entries(data.provinces).sort((a, b) => a[1].en.localeCompare(b[1].en)));
  }

  function chooseRows() {
    const query = ui.$("provider-search").value.trim().toLowerCase();
    const named = Object.entries(data.providers);
    const matches = named.filter(([id, value]) => [id, value.en, value.fa, ...value.aliases, ...value.asns]
      .some(text => text.toLowerCase().includes(query)));
    const knownNumbers = new Set(named.flatMap(([, value]) => value.asns));
    const asns = [...new Set([...data.registered_asns, ...(data.historic_asns || [])])];
    const numbers = query ? asns.map(value => "AS" + value).filter(value =>
      !knownNumbers.has(value) && value.toLowerCase().includes(query)).slice(0, 60) : [];
    ui.optionList(ui.$("provider-choice"), [
      ...matches.sort((a, b) => a[1].en.localeCompare(b[1].en)).map(([id, record]) => [
        id, record.en + " · " + record.asns.join(", "),
      ]), ...numbers.map(value => [value.toLowerCase(), value + (data.registered_asns.includes(Number(value.slice(2))) ?
        " · Registry only" : " · Historical study")]),
    ]);
    paintLocations();
  }

  function paintLocations() {
    const host = ui.$("provider-locations");
    const checked = new Set([...host.querySelectorAll("input:checked")].map(node => node.value));
    const assigned = ui.topology.clients.filter(c => c.provider_id === ui.$("provider-choice").value);
    const active = new Set(assigned.map(c => c.location));
    host.replaceChildren(...locations().map(([id, val]) => {
      const label = ui.element("label");
      const input = ui.element("input");
      input.type = "checkbox"; input.value = id;
      input.disabled = active.has(id);
      input.checked = !input.disabled && checked.has(id);
      label.append(input, ui.element("span", val.en + (input.disabled ? " · Running" : "")));
      return label;
    }));
    ui.$("provider-location-field").hidden = !!ui.$("provider-action").value;
    invalidate();
  }

  function renderRoster() {
    ui.optionList(ui.$("provider-action"), [["", "Add provider or locations"], ...
      Object.entries(ui.topology.providers || {}).map(([slot, data]) => [slot, "Replace " + data.name])]);
    const rows = Object.entries(ui.topology.providers || {}).map(([slot, record]) => [
      record.name, record.asns?.join(", "), record.access,
      ui.topology.clients.filter(client => client.provider === slot)
        .map(client => ui.locationName(client, ui.topology)).join(", "),
    ]);
    ui.$("provider-roster").replaceChildren(ui.table(
      ["Provider", "Network numbers", "Access", "Locations"], rows, "No providers are running."));
  }

  function drawEvidence() {
    const item = evidence.cases.find(row => row.id === ui.$("provider-case").value) || evidence.cases[0];
    selectedCase = item;
    if (!item) return;
    const source = evidence.sources[item.source];
    const rows = item.observations.map(row => {
      const provider = data.providers[row.provider];
      const count = row.count == null ? "" : " (" + row.count + " of " + row.attempts + " measurements)";
      const sample = row.sample_url ? ui.element("a", row.sample_date) : "—";
      if (row.sample_url) {
        sample.href = row.sample_url; sample.target = "_blank"; sample.rel = "noopener noreferrer";
      }
      return [provider.en, row.asn || provider.asns.join(", "), row.stage, row.outcome + count, row.cause, sample];
    });
    const recorded = new Set(item.observations.map(row => row.provider));
    for (const profile of Object.values(ui.topology.providers || {})) {
      if (!recorded.has(profile.id)) rows.push([profile.name, "—", "Unknown", "No curated result", "Unknown", "—"]);
    }
    ui.$("provider-observations").replaceChildren(ui.table(
      ["Provider", "ASN", "Stage", "Reported outcome", "Evidence about cause", "Example date"], rows, "No measured outcomes."));
    const citation = ui.element("a", source.title);
    citation.href = source.url; citation.target = "_blank"; citation.rel = "noopener noreferrer";
    const note = [item.from, item.to].filter(Boolean).join(" to ") + " · " + item.destination + " · " + item.protocol;
    ui.$("provider-case-source").replaceChildren(ui.element("p", note), ui.element("p", source.limits), citation);
  }

  let rosterVersion = -1;
  async function show() {
    if (!data) {
      [data, evidence] = await Promise.all([ui.api("/api/providers"), ui.api("/api/provider-evidence")]);
      ui.optionList(ui.$("provider-case"), evidence.cases.map(item => [item.id, item.title]));
      ui.$("provider-catalog-count").textContent = Object.keys(data.providers).length +
        " named organizations and " + data.registered_asns.length + " registered network numbers in the " +
        data.registry_date + " snapshot.";
      const atlas = evidence.atlas_context;
      if (atlas) {
        const source = ui.element("a", "RIPE Atlas measurement " + atlas.measurement);
        source.href = atlas.url;
        source.target = "_blank";
        source.rel = "noopener noreferrer";
        const scroll = ui.element("div", undefined, "table-scroll");
        scroll.append(ui.table(["Provider", "Results", "With RTT", "Probes", "Median RTT"], atlas.samples.map(row =>
          [data.providers[row.provider].en, row.results, row.with_rtt, row.probes,
            row.median_ms == null ? "No sample" : row.median_ms + " ms"]), ""));
        ui.$("provider-atlas-context").replaceChildren(ui.element("p", atlas.period + " · " + atlas.target),
          scroll, ui.element("p", atlas.description), source);
      }
      chooseRows();
    }
    await refresh(ui.getStatus());
  }

  async function refresh(status) {
    if (!data || ui.activePage() !== "providers") return;
    drawRequests(await ui.api("/api/providers/status"));
    if (rosterVersion !== ui.topology.version) {
      rosterVersion = ui.topology.version;
      renderRoster();
      paintLocations();
      drawEvidence();
    }
    const field = ui.$("provider-override-field");
    const active = status?.state?.run && ui.$("provider-timing").value === "now" && !ui.$("provider-action").value;
    field.hidden = !active;
    const candidates = [...new Set((status?.state?.rules || []).map(rule => rule.id))];
    const menu = ui.$("provider-overrides");
    const key = candidates.join(",");
    if (menu.dataset.rules !== key) {
      menu.dataset.rules = key;
      menu.replaceChildren(...["all", ...candidates].map(id => {
        const label = ui.element("label");
        const input = ui.element("input");
        input.type = "checkbox"; input.value = id;
        label.append(input, ui.element("span", id === "all" ? "All restrictions" :
          ui.topology.methods.find(method => method.id === id)?.label || id));
        return label;
      }));
      invalidate();
    }
    ui.$("run-provider-case").disabled = !!status?.state.run || !!status?.review_busy;
  }

  function selection() {
    const replace = ui.$("provider-action").value;
    const vals = id => [...ui.$(id).querySelectorAll("input:checked")].map(node => node.value);
    return {provider: ui.$("provider-choice").value, locations: replace ? [] : vals("provider-locations"),
      timing: ui.$("provider-timing").value, version: ui.topology.version,
      ...(replace ? {replace} : {}),
      skip: ui.$("provider-override-field").hidden ? [] : vals("provider-overrides")};
  }

  function invalidate() {
    preview = null;
    ui.$("provider-launch").disabled = true;
    ui.$("provider-cost").replaceChildren();
  }

  async function showPreview(event) {
    event.preventDefault();
    tell("");
    const current = selection();
    try {
      const details = await ui.api("/api/providers/preview", current);
      if (JSON.stringify(current) !== JSON.stringify(selection())) return;
      preview = current;
      const rows = [["Containers", "containers"], ["Capture points", "recorders"], ["RAM limit (MiB)", "memory_mib"],
        ["CPU limit (cores)", "cpu_cores"]].map(([label, key]) => [label, details.before[key], details.after[key]]);
      const node = ui.$("provider-cost");
      node.replaceChildren(ui.table(["Resource", "Current", "With change"], rows, ""));
      if (details.recording_bytes) node.append(ui.element("p", Math.ceil(details.recording_bytes / (1024 ** 2)) +
        " MiB estimated for the rest of the recording · " + Math.floor(details.recording_free / (1024 ** 2)) + " MiB available"));
      else if (details.example_bytes) node.append(ui.element("p", Math.ceil(details.example_bytes / (1024 ** 2)) +
        " MiB estimated for a sample recording with three 30-second phases · " +
        Math.floor(details.recording_free / (1024 ** 2)) + " MiB available"));
      if (ui.getStatus()?.state.run && current.timing === "now") {
        const rules = details.inherits.map(id => ui.topology.methods.find(method => method.id === id)?.label || id);
        node.append(ui.element("p", rules.length ? "Inherited rules · " + rules.join(", ") : "No active rules match these clients."));
      }
      ui.$("provider-launch").disabled = details.recording_bytes > details.recording_free;
    } catch (error) {
      invalidate();
      tell(error.message, true);
    }
  }

  function editSessions() {
    const protocol = ui.$("session-protocol").value;
    const compatible = ([id]) => protocol === "HTTP" ? !["reset", "tls-close"].includes(id) : id !== "http-denied";
    const choices = Object.entries(outcomeLabels).filter(compatible);
    outcomes = outcomes.map(id => compatible([id]) ? id : "success");
    ui.optionList(ui.$("session-mode"), [["", "Full sequence"], ...outcomes.map((id, i) => [
      String(i), "Snapshot " + (i + 1) + " · " + outcomeLabels[id],
    ])]);
    ui.$("session-list").replaceChildren(...outcomes.map((value, i) => {
      const line = ui.element("div", undefined, "session-outcome");
      const label = ui.element("label", "Session " + (i + 1));
      const field = ui.element("select");
      ui.optionList(field, choices, value);
      field.addEventListener("change", () => {
        outcomes[i] = field.value;
        const old = ui.$("session-mode").value;
        const choice = ui.$("session-mode").options[i + 1];
        choice.textContent = "Snapshot " + (i + 1) + " · " + outcomeLabels[field.value];
        ui.$("session-mode").value = old;
      });
      const remove = ui.button("Remove", () => {
        outcomes.splice(i, 1); editSessions();
        ui.$("session-list").querySelector("select")?.focus();
      });
      remove.disabled = outcomes.length === 1;
      label.append(field); line.append(label, remove);
      return line;
    }));
    ui.$("add-session").disabled = outcomes.length >= 16;
  }

  function init(context) {
    ui = context;
    ui.$("provider-search").addEventListener("input", chooseRows);
    ui.$("provider-choice").addEventListener("change", paintLocations);
    ui.$("provider-form").addEventListener("input", event => {
      if (event.target.id !== "provider-search") invalidate();
      ui.$("provider-location-field").hidden = !!ui.$("provider-action").value;
      refresh(ui.getStatus()).catch(error => tell(error.message, true));
    });
    ui.$("provider-form").addEventListener("submit", showPreview);
    ui.$("provider-launch").addEventListener("click", async () => {
      if (!preview) return;
      try {
        ui.$("provider-launch").disabled = true;
        await ui.api("/api/providers/request", preview);
        tell("Provider change queued.");
        invalidate();
        await refresh(ui.getStatus());
      } catch (error) {
        tell(error.message, true);
      }
    });
    ui.$("provider-case").addEventListener("change", drawEvidence);
    ui.$("run-provider-case").addEventListener("click", async () => {
      try {
        await ui.command("/api/runs", {preset: "profile-" + selectedCase.id, seconds: 8});
        ui.navigate("live", {focus: true});
      } catch (error) {
        tell(error.message, true);
      }
    });
    ui.$("show-session-builder").addEventListener("click", () => {
      ui.optionList(ui.$("session-client"), ui.topology.clients.map(c => [c.name, ui.clientLabel(c, ui.topology)]));
      ui.optionList(ui.$("session-site"), Object.entries(ui.topology.sites).filter(([id]) => id !== "domestic"), "restricted");
      editSessions();
      ui.$("session-dialog").showModal();
    });
    ui.$("close-session-builder").addEventListener("click", () => ui.$("session-dialog").close());
    ui.$("session-protocol").addEventListener("change", editSessions);
    ui.$("add-session").addEventListener("click", () => {
      outcomes.push("success"); editSessions();
      ui.$("session-list").lastElementChild.querySelector("select").focus();
    });
    ui.$("session-form").addEventListener("submit", async event => {
      event.preventDefault();
      const snapshot = ui.$("session-mode").value;
      try {
        await ui.command("/api/runs", {seconds: 6, sequence: {
          client: ui.$("session-client").value, site: ui.$("session-site").value,
          protocol: ui.$("session-protocol").value, outcomes, ...(snapshot ? {snapshot: Number(snapshot)} : {}),
        }});
        ui.$("session-dialog").close();
        ui.$("session-error").hidden = true;
      } catch (error) {
        ui.$("session-error").hidden = false;
        ui.$("session-error").textContent = error.message;
      }
    });
  }

  return {init, show, refresh, tell, outcomeLabels};
})();
