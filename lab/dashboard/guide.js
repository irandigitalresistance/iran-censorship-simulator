"use strict";

window.LabGuide = (() => {
  let ui, catalog, pending;
  let methodId = "", incidentId = "";
  const openFamilies = new Set();

  const confidence = {
    observed: ["Measured", "The cited observation supports the reported effect.", "ok"],
    inferred: ["Inferred", "Researchers drew an explanation from indirect evidence.", "active"],
    hypothesis: ["Hypothesis", "The evidence leaves this explanation open.", "blocked"],
  };
  const models = {
    packet: ["Recorded lab traffic", "The lab generates packets and applies a local network change."],
    fixture: ["Simulated by a test service", "An owned service recreates what the client sees."],
    illustration: ["Illustrative model", "The experiment uses a simplified model of this behavior."],
  };
  const path = [
    ["Access", "Reach the provider"],
    ["DNS", "Find the server address"],
    ["IP", "Route to the address"],
    ["Transport", "Start the connection"],
    ["TLS", "Set up encryption"],
    ["HTTP", "Request the page"],
    ["Performance", "Transfer the data"],
  ];
  const asList = value => Array.isArray(value) ? value : value ? [value] : [];
  const asText = value => asList(value).join(" ");

  function dateLabel(date) {
    if (!date || !/^\d{4}-\d{2}(-\d{2})?$/.test(date)) return date || "";
    const parts = date.split("-");
    const stamp = new Date(date + (parts.length === 2 ? "-01" : "") + "T00:00:00Z");
    if (Number.isNaN(stamp.valueOf())) return date;
    const options = {month: "short", year: "numeric", timeZone: "UTC"};
    if (parts.length === 3) options.day = "numeric";
    return new Intl.DateTimeFormat("en-GB", options).format(stamp);
  }

  function period(item) {
    if (item.period) return item.period;
    return [dateLabel(item.from), item.to !== item.from ? dateLabel(item.to) : ""].filter(Boolean).join(" to ") ||
      "Measurement dates unspecified";
  }

  function sourceLink(source) {
    const link = ui.element("a", source.title);
    try {
      const url = new URL(source.url);
      if (url.protocol !== "https:" || url.username || url.password) return ui.element("strong", source.title);
      link.href = url.href;
      link.rel = "noopener noreferrer";
      link.target = "_blank";
      return link;
    } catch {
      return ui.element("strong", source.title);
    }
  }

  function sourcesFor(ids) {
    const known = new Set(asList(ids));
    return catalog.sources.filter(source => known.has(source.id));
  }

  function sourceList(ids) {
    const wrapper = ui.element("ul", undefined, "guide-sources");
    const entries = sourcesFor(ids);
    for (const source of entries) {
      const item = ui.element("li");
      item.append(sourceLink(source));
      const scope = [period(source), asList(source.providers).join(", ") || "Provider unspecified"].join(" · ");
      item.append(ui.element("small", scope));
      if (source.description) item.append(ui.element("p", asText(source.description)));
      if (source.limitations) item.append(ui.element("p", asText(source.limitations), "source-limit"));
      wrapper.append(item);
    }
    return wrapper.children.length ? wrapper : ui.element("p", "No direct source attached to this entry.");
  }

  function section(title, content) {
    const section = ui.element("section", undefined, "guide-section");
    section.append(ui.element("h3", title));
    if (content instanceof Node) section.append(content);
    else if (content) section.append(ui.element("p", asText(content)));
    return section;
  }

  function stepsFor(method) {
    const id = method.demo?.id;
    if (id === "dns-dot" || id === "dns-doh") {
      return [path[0], ["DNS", "Find the resolver"], path[2], path[3], path[4],
        id === "dns-doh" ? ["HTTP", "Ask over HTTPS"] : ["Answer", "Read the DNS answer"]];
    }
    if (id === "dns-tcp") {
      return [path[0], ["IP", "Route to the resolver"], ["Transport", "Connect to the resolver"],
        ["DNS", "Ask for the address over TCP"], ["Reply", "Read the DNS answer"]];
    }
    if (["udp-drop", "quic-example", "ipv6-example"].includes(id)) {
      return [path[0], path[1], path[2], ["Transport", "Send a datagram"], ["Reply", "Receive a datagram"]];
    }
    if (id === "protocol-policy") {
      return [path[0], path[1], path[2], ["Transport", "Send the test protocol"], ["Reply", "Receive a response"]];
    }
    return path;
  }

  function flow(method, affected) {
    const list = ui.element("ol", undefined, "flow-track");
    list.setAttribute("aria-label", affected ? "Affected connection" : "Normal connection");
    const steps = stepsFor(method);
    const stageIndex = steps.findIndex(([label]) => label.toLowerCase() === String(method.stage).toLowerCase());
    const plain = /^(http|http-path|http-redirect)$/.test(method.demo?.id);
    const outcome = stageIndex >= 0 ? steps[stageIndex][0] : "";
    const label = ui.element("h3", affected ? "Affected connection" : "Normal connection");
    steps.forEach(([name, detail], index) => {
      const node = ui.element("li", undefined, "flow-node");
      const changed = affected && index === stageIndex;
      const plainTls = plain && name === "TLS";
      node.dataset.state = changed ? "changed" : plainTls ? "outside" :
        affected && index > stageIndex && stageIndex >= 0 ? "pending" : "passed";
      node.append(ui.element("span", name === "IP" ? "Routing" : name));
      let note = detail;
      if (changed) note = "Change occurs";
      else if (plainTls) note = "Plain HTTP";
      else if (node.dataset.state === "pending") note = "Depends on " + outcome;
      node.append(ui.element("small", note));
      list.append(node);
    });
    const group = ui.element("div", undefined, "guide-flow");
    group.append(label, list, ui.element("p", asText(affected ? method.affected : method.normal)));
    return group;
  }

  function methodsMatching() {
    const term = ui.$("method-query").value.trim().toLocaleLowerCase();
    const family = ui.$("method-family").value;
    const evidence = ui.$("method-confidence").value;
    const year = ui.$("method-year").value;
    const provider = ui.$("method-provider").value;
    const byId = new Map(catalog.behaviors.map(item => [item.id, item.title]));
    return catalog.methods.filter(method => {
      if (family && method.family !== family) return false;
      if (evidence && method.confidence !== evidence) return false;
      if ((year || provider) && !sourcesFor(method.sources).some(source =>
        (!year || eventYears(source).includes(year)) && (!provider || covers(source, provider)))) return false;
      const search = [method.title, method.description, method.stage, method.signal, method.affected,
        ...asList(method.behaviors).map(id => byId.get(id))].join(" ").toLocaleLowerCase();
      return !term || term.split(/\s+/).every(word => search.includes(word));
    });
  }

  function renderCounts(methods) {
    const families = new Set(methods.map(method => method.family));
    const behaviors = new Set(methods.flatMap(method => asList(method.behaviors)));
    const counts = [[families.size, "Families", "Where restrictions act"],
      [methods.length, "Methods", "Distinct catalog entries"],
      [behaviors.size, "Observable behaviors", "What a user or trace can show"]];
    ui.$("catalog-counts").replaceChildren(...counts.map(([count, label, detail]) => {
      const card = ui.element("div", undefined, "catalog-count");
      card.append(ui.element("div", String(count), "count-number"), ui.element("strong", label), ui.element("small", detail));
      return card;
    }));
    const stages = [["observed", "measured"], ["inferred", "inferred"], ["hypothesis", "hypotheses"]];
    ui.$("catalog-confidence").textContent = stages.map(([key, label]) =>
      methods.filter(method => method.confidence === key).length + " " + label).join(" · ");
  }

  function renderMethods(key = methodId) {
    const methods = methodsMatching();
    const chosen = methods.find(method => method.id === key) || methods[0];
    methodId = chosen?.id || "";
    renderCounts(methods);
    ui.optionList(ui.$("method-picker"), methods.map(method => [method.id, method.title]), methodId);
    ui.$("method-picker").disabled = !chosen;
    const tree = ui.$("method-tree");
    const focused = document.activeElement?.dataset?.method;
    const groups = catalog.families.flatMap(family => {
      const children = methods.filter(method => method.family === family.id);
      if (!children.length) return [];
      const group = ui.element("details", undefined, "family-group");
      group.open = openFamilies.has(family.id) || chosen?.family === family.id;
      const heading = ui.element("summary", family.title);
      heading.append(ui.element("span", String(children.length), "family-count"));
      group.append(heading);
      for (const method of children) {
        const item = ui.button(method.title, () => {
          openFamilies.add(family.id);
          ui.navigate("methods", {key: method.id});
        }, "method-link");
        item.dataset.method = method.id;
        if (method.id === methodId) item.setAttribute("aria-current", "true");
        group.append(item);
      }
      heading.addEventListener("click", () => {
        if (group.open) openFamilies.delete(family.id);
        else openFamilies.add(family.id);
      });
      return [group];
    });
    tree.replaceChildren(...groups);
    if (focused) [...tree.querySelectorAll("[data-method]")]
      .find(node => node.dataset.method === focused)?.focus({preventScroll: true});
    if (!groups.length) tree.append(ui.element("p", "No matching methods.", "empty"));
    renderMethod(chosen);
  }

  function renderMethod(method) {
    const detail = ui.$("method-detail");
    if (!method) {
      detail.replaceChildren(ui.element("p", "Clear a filter or try a different search.", "empty"));
      return;
    }
    const family = catalog.families.find(item => item.id === method.family);
    const [level, explanation, tone] = confidence[method.confidence] || ["Unrated", "", ""];
    const [model, fidelity] = models[method.model] || ["Lab model", ""];
    const lede = ui.element("header", undefined, "guide-lede");
    const meta = ui.element("div", undefined, "guide-meta");
    meta.append(ui.badge(level, tone), ui.badge(model), ui.element("span", family?.title || method.stage));
    lede.append(meta, ui.element("h2", method.title), ui.element("p", asText(method.description)));
    const diagram = ui.element("div", undefined, "connection-diagram");
    diagram.append(flow(method, false), flow(method, true));
    const observed = ui.element("ul", undefined, "behavior-list");
    for (const item of catalog.behaviors.filter(item => asList(method.behaviors).includes(item.id))) {
      const row = ui.element("li");
      row.append(ui.element("strong", item.title));
      if (item.description) row.append(ui.element("p", asText(item.description)));
      const related = catalog.methods.filter(candidate => candidate.id !== method.id &&
        asList(candidate.behaviors).includes(item.id));
      if (related.length) {
        const links = ui.element("div", undefined, "related-behaviors");
        links.append(ui.element("small", "Other explanations or settings with this behavior"));
        for (const candidate of related) links.append(ui.button(candidate.title, () => {
          if (!methodsMatching().some(entry => entry.id === candidate.id)) {
            ui.$("method-query").value = "";
            ui.$("method-family").value = "";
            ui.$("method-confidence").value = "";
            ui.$("method-year").value = "";
            ui.$("method-provider").value = "";
          }
          ui.navigate("methods", {key: candidate.id});
        }, "table-link"));
        row.append(links);
      }
      observed.append(row);
    }
    const foot = ui.element("section", undefined, "demo-callout");
    const actions = ui.element("div", undefined, "guide-meta");
    const configured = ui.topology.methods?.some(item => item.id === method.demo?.id);
    if (configured) actions.append(ui.button("Prepare lab demonstration", () => {
      const rule = {...method.demo, clients: method.demo.clients || [method.demo.id === "shutdown" ? "all" : "region:north"]};
      const demoMethod = ui.topology.methods.find(item => item.id === method.demo.id);
      const target = rule.site || demoMethod.default_site;
      ui.build({title: method.title, transfer_site: ui.topology.sites[target] ? target : "allowed",
        steps: [{label: "Apply the method", seconds: 8, rules: [rule]}]});
    }, "primary"));
    if (method.id === "https" && ui.topology.methods.some(item => item.id === "tls-timeout")) {
      actions.append(ui.button("Prepare handshake timeout", () => ui.build({
        title: "TLS handshake timeout", steps: [{label: "Withhold the fixture reply", seconds: 8,
          rules: [{id: "tls-timeout", clients: ["region:north"]}]}],
      })));
    }
    const packetEvidence = ui.button("Open packet evidence", () => ui.navigate("evidence"), "table-link");
    actions.append(packetEvidence);
    foot.append(ui.element("h3", "From an observation to a test"), ui.element("p", fidelity), actions);
    const notes = ui.element("div", undefined, "guide-notes");
    notes.append(section("What to look for in a trace", method.signal),
      section("What the evidence can establish", [explanation, asText(method.limits)].filter(Boolean)));
    detail.replaceChildren(lede, diagram,
      section("Observable behaviors", observed.children.length ? observed : "No distinct behavior recorded."),
      notes, section("Sources and measurement scope", sourceList(method.sources)), foot);
  }

  function eventYears(incident) {
    const first = Number(String(incident.from || "").slice(0, 4));
    const last = Number(String(incident.to || incident.from || "").slice(0, 4));
    if (!first || !last || last - first > 40 || last < first) return [];
    return Array.from({length: last - first + 1}, (_, index) => String(first + index));
  }

  function covers(event, provider) {
    return asList(event.providers).includes(provider);
  }

  function renderComparison(events, provider, other) {
    const box = ui.$("history-comparison");
    box.hidden = !other;
    if (!other) return;
    if (!provider || provider === other) {
      box.replaceChildren(ui.element("p", "Select two different providers to compare their evidence."));
      return;
    }
    const columns = ui.element("div", undefined, "provider-comparison");
    for (const name of [provider, other].filter(Boolean)) {
      const column = ui.element("section");
      const matching = events.filter(incident => covers(incident, name));
      column.append(ui.element("h3", name));
      if (matching.length) {
        const list = ui.element("ul");
        for (const event of matching) {
          const row = ui.element("li");
          row.append(ui.button(event.title, () => ui.navigate("history", {key: event.id}), "table-link"));
          row.append(ui.element("small", period(event)));
          const scoped = sourcesFor(event.sources).find(source => covers(source, name));
          if (scoped?.description) row.append(ui.element("p", asText(scoped.description), "source-limit"));
          if (scoped) row.append(sourceLink(scoped));
          list.append(row);
        }
        column.append(list);
      } else column.append(ui.element("p", "No comparable evidence for this provider in the selected period."));
      columns.append(column);
    }
    const shared = provider && provider !== other && events.some(event => covers(event, provider) && covers(event, other));
    box.replaceChildren(columns, ui.element("p", shared ?
      "The timeline includes a report that names both providers. Check its measurement scope before comparing the results." :
      "These entries provide no matched measurement for both providers in this period.", "comparison-limit"));
  }

  function renderHistory(key = incidentId) {
    const year = ui.$("history-year").value;
    const provider = ui.$("history-provider").value;
    const other = ui.$("history-compare").value;
    const events = catalog.incidents.filter(event => !year || eventYears(event).includes(year))
      .slice().sort((a, b) => String(b.from || "").localeCompare(String(a.from || "")));
    renderComparison(events, provider, other);
    const visible = events.filter(event => !provider || covers(event, provider) || (other && covers(event, other)));
    const selected = visible.find(event => event.id === key) || visible[0];
    incidentId = selected?.id || "";
    ui.optionList(ui.$("history-picker"), visible.map(event => [event.id, period(event) + " · " + event.title]), incidentId);
    ui.$("history-picker").disabled = !selected;
    const timeline = ui.$("history-timeline");
    const focused = document.activeElement?.dataset?.incident;
    const list = ui.element("ol", undefined, "timeline-list");
    for (const event of visible) {
      const row = ui.element("li");
      const item = ui.button("", () => ui.navigate("history", {key: event.id}), "timeline-card");
      item.dataset.incident = event.id;
      if (event.id === incidentId) item.setAttribute("aria-current", "true");
      item.append(ui.element("small", period(event)), ui.element("strong", event.title));
      row.append(item);
      list.append(row);
    }
    timeline.replaceChildren(ui.element("h2", "Research timeline"), visible.length ? list :
      ui.element("p", "No matching observations."));
    if (focused) [...timeline.querySelectorAll("[data-incident]")]
      .find(node => node.dataset.incident === focused)?.focus({preventScroll: true});
    renderIncident(selected);
  }

  function renderIncident(event) {
    const detail = ui.$("history-detail");
    if (!event) {
      detail.replaceChildren(ui.element("p", "No comparable evidence for this selection.", "empty"));
      return;
    }
    const header = ui.element("header", undefined, "guide-lede");
    header.append(ui.element("small", period(event)), ui.element("h2", event.title),
      ui.element("p", asText(event.description)));
    const sourceScope = asList(event.providers).join(", ") || "The sources leave the provider unspecified.";
    const panels = [header, section("Observed networks", sourceScope),
      section("Coverage and uncertainty", event.limits),
      section("Historical sources", sourceList(event.sources))];
    if (event.evidence_mode === "documented-scope") {
      function providerLabel(id) {
        return Object.values(ui.topology.providers || {}).find(provider => provider.id === id)?.name ||
          ({mci: "MCI", irancell: "Irancell", "pars-online": "Pars Online", rightel: "RighTel", tci: "TCI"})[id] || id;
      }
      const providers = [...new Set([...event.steps.flatMap(step => [
        ...(step.observed_providers || []), ...(step.comparison_providers || []),
      ]), ...Object.values(ui.topology.providers || {}).map(value => value.id).filter(Boolean)])];
      const rows = providers.map(provider => [providerLabel(provider), ...event.steps.map(step =>
        step.observed_providers?.includes(provider) ? "Disrupted" :
          step.comparison_providers?.includes(provider) ?
            (event.id === "messaging-2018" ? "Accessible in test" : "Comparison network") :
            "No matching result")]);
      const wrap = ui.element("div", undefined, "table-scroll");
      wrap.append(ui.table(["Provider", ...event.steps.map(step => step.observed_date || step.label)], rows, ""));
      panels.push(section("Reported outcomes", wrap));
    }
    if (event.steps?.length) panels.push(playbackPreview(event));
    else panels.push(section("Lab playback", "The evidence describes this event without a runnable preset."));
    detail.replaceChildren(...panels);
  }

  function playbackPreview(event) {
    const preview = ui.element("section", undefined, "demo-callout history-preview");
    const modes = ui.element("div", undefined, "guide-meta");
    let snapshot = false;
    const continuous = ui.button("Continuous playback", () => selectMode(false), "mode-button");
    const individual = ui.button("Independent snapshot", () => selectMode(true), "mode-button");
    modes.append(continuous, individual);
    const description = ui.element("p");
    const field = ui.element("label", "Condition to study");
    const select = ui.element("select");
    select.setAttribute("aria-label", "Condition to study");
    ui.optionList(select, event.steps.map((step, index) => [String(index), step.label]));
    field.append(select);
    const list = ui.element("ol", undefined, "playback-steps");
    const open = ui.button("Prepare lab recording", () => {
      const steps = snapshot ? [event.steps[Number(select.value)]] : event.steps;
      ui.build({title: event.title, preset: event.id, description: event.limits,
        reference: event.id, steps, snapshot: snapshot ? Number(select.value) : null});
    }, "primary");
    const hypothetical = event.variant_steps?.length ? ui.button("Prepare hypothetical variant", () => {
      const stepIndex = snapshot ? Number(select.value) : null;
      const title = event.title + " · Hypothetical";
      ui.build({title, preset: event.id + "-variant", description: "Local example assignments for gaps in the evidence.",
        reference: event.id, steps: stepIndex == null ? event.variant_steps : [event.variant_steps[stepIndex]],
        snapshot: stepIndex});
    }) : null;
    function selectMode(next) {
      snapshot = next;
      continuous.setAttribute("aria-pressed", String(!snapshot));
      individual.setAttribute("aria-pressed", String(snapshot));
      description.textContent = snapshot ?
        "Start a fresh lab recording around a single simulated condition. The transfer starts within this recording." :
        "The same lab clients run across all stages. A transfer can continue, stall or reconnect as conditions change.";
      field.hidden = !snapshot;
      list.hidden = snapshot;
    }
    for (const step of event.steps) {
      const item = ui.element("li");
      item.append(ui.element("strong", step.label), ui.element("small", [
        step.observed_date, step.seconds + " s of lab time",
      ].filter(Boolean).join(" · ")));
      list.append(item);
    }
    selectMode(false);
    preview.append(ui.element("h3", "Explore this event in the lab"), modes, description, field, list, open,
      ui.element("small", "Historical dates describe the source. The durations here apply to the local simulation."));
    if (hypothetical) preview.append(hypothetical);
    return preview;
  }

  async function load() {
    if (catalog) return;
    pending ||= ui.api("/api/catalog").finally(() => { pending = null; });
    const result = await pending;
    if (catalog) return;
    catalog = result;
    const synopsis = ui.$("catalog-date");
    synopsis.replaceChildren(ui.element("strong", "Reviewed " + dateLabel(catalog.reviewed_at)));
    if (catalog.summary) synopsis.append(ui.element("p", asText(catalog.summary)));
    ui.optionList(ui.$("method-family"), [["", "All families"], ...catalog.families.map(item => [item.id, item.title])]);
    const sourceYears = [...new Set(catalog.sources.flatMap(eventYears))].sort().reverse();
    const sourceProviders = [...new Set(catalog.sources.flatMap(source => asList(source.providers)))].sort();
    ui.optionList(ui.$("method-year"), [["", "All years"], ...sourceYears.map(year => [year, year])]);
    ui.optionList(ui.$("method-provider"), [["", "All providers"], ...sourceProviders.map(provider => [provider, provider])]);
    const years = [...new Set(catalog.incidents.flatMap(eventYears))].sort().reverse();
    ui.optionList(ui.$("history-year"), [["", "All years"], ...years.map(year => [year, year])]);
    const providers = [...new Set(catalog.incidents.flatMap(event => asList(event.providers)))].sort();
    const options = providers.map(name => [name, name]);
    ui.optionList(ui.$("history-provider"), [["", "All providers"], ...options]);
    ui.optionList(ui.$("history-compare"), [["", "Choose a provider"], ...options]);
  }

  function init(context) {
    ui = context;
    ui.$("method-picker").addEventListener("change", () => ui.navigate("methods", {key: ui.$("method-picker").value}));
    ui.$("history-picker").addEventListener("change", () => ui.navigate("history", {key: ui.$("history-picker").value}));
    for (const id of ["method-query", "method-family", "method-confidence", "method-year", "method-provider"]) {
      ui.$(id).addEventListener(id === "method-query" ? "input" : "change", () => catalog && renderMethods());
    }
    for (const id of ["history-year", "history-provider", "history-compare"]) {
      ui.$(id).addEventListener("change", () => catalog && renderHistory());
    }
  }

  async function show(page, key) {
    const detail = ui.$(page === "methods" ? "method-detail" : "history-detail");
    if (!catalog) detail.replaceChildren(ui.element("p", "Loading research…", "empty"));
    try {
      await load();
      if (ui.activePage() !== page) return;
      if (page === "methods") renderMethods(key || methodId);
      else renderHistory(key || incidentId);
    } catch (error) {
      detail.replaceChildren(ui.element("p", error.message, "empty"));
    }
  }

  return {init, show};
})();
