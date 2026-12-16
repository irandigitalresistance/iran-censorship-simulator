"use strict";

window.LabExperiments = (() => {
  let ui, draft, presets = [], openedPreset = null, reviseState = null;
  let loadingPresets;

  function method(id) {
    return ui.topology.methods.find(item => item.id === id);
  }

  function matches(client, selector) {
    return ["all", client.name, "provider:" + client.provider, "isp:" + client.provider_id,
      "region:" + client.region, "province:" + client.location,
      "pair:" + client.provider_id + ":" + client.location].includes(selector);
  }

  function selectedClients(selectors, exclusions = []) {
    return ui.topology.clients.filter(client => selectors.some(key => matches(client, key)) &&
      !exclusions.some(key => matches(client, key))).map(client => client.name);
  }

  function newRule(id = ui.topology.methods[0].id) {
    const spec = method(id);
    const rule = {id, site: spec.default_site, clients: ["region:north"]};
    if (!selectedClients(rule.clients).length) rule.clients = ["all"];
    if (id === "shutdown") rule.clients = ["all"];
    if (spec.parameter) rule.value = spec.parameter.default;
    return rule;
  }

  function newStep(label = "Apply settings", rules = [newRule()]) {
    return {label, seconds: 8, rules};
  }

  function normalizeStep(raw) {
    const rules = (raw.rules || []).map(item => {
      return {
        ...newRule(item.id), site: item.site || method(item.id).default_site,
        ...(item.value == null ? {} : {value: item.value}),
        clients: [...(item.selectors || item.clients || [])],
        ...(item.except?.length ? {except: [...item.except]} : {}),
      };
    });
    return {label: raw.label, seconds: raw.seconds, rules};
  }

  function field(label, input) {
    const wrap = ui.element("label", label);
    input.setAttribute("aria-label", label);
    wrap.append(input);
    return wrap;
  }

  function fieldInput(type, value) {
    const node = ui.element("input");
    node.type = type;
    node.value = value;
    node.required = true;
    return node;
  }

  function scopeGrid(rule, updateStepCount) {
    const selection = new Set(rule.clients);
    const exceptions = new Set(rule.except || []);
    const matrix = ui.element("fieldset", undefined, "scope-grid");
    const count = ui.element("small");
    const legend = ui.element("legend", "Apply to clients");
    legend.append(count);
    const shortcuts = ui.element("div", undefined, "scope-shortcuts");
    const selectors = [["all", "All"], ...Object.entries(ui.topology.scopes).filter(([id]) => id !== "all")];
    const checks = new Map(), toggles = new Map();

    function update() {
      rule.clients = [...selection];
      if (exceptions.size) rule.except = [...exceptions];
      else delete rule.except;
      const selected = new Set(selectedClients(rule.clients, rule.except));
      for (const [key, input] of checks) input.checked = selected.has(key);
      for (const [key, toggle] of toggles) toggle.setAttribute("aria-pressed", String(selection.has(key)));
      count.textContent = selected.size + " running clients selected";
      updateStepCount();
    }

    for (const [selector, label] of selectors) {
      if (!selectedClients([selector]).length) continue;
      const toggle = ui.button(label, () => {
        if (selection.has(selector)) selection.delete(selector);
        else selection.add(selector);
        update();
      }, "scope-shortcut");
      toggles.set(selector, toggle);
      shortcuts.append(toggle);
    }
    const table = ui.element("table", undefined, "client-selection");
    table.setAttribute("aria-label", "Select clients by provider and region");
    const providers = [...new Set(ui.topology.clients.map(client => client.provider))];
    const regions = [...new Set(ui.topology.clients.map(client => client.location || client.region))];
    const header = table.createTHead().insertRow();
    for (const name of ["Location", ...providers.map(slot => ui.providerName(slot, ui.topology))]) {
      const th = ui.element("th", name);
      th.scope = "col";
      header.append(th);
    }
    const body = table.createTBody();
    for (const region of regions) {
      const row = body.insertRow();
      const th = ui.element("th", ui.topology.locations?.[region]?.en || ui.titleCase(region));
      th.scope = "row";
      row.append(th);
      for (const provider of providers) {
        const cell = row.insertCell();
        const client = ui.topology.clients.find(item => (item.location || item.region) === region && item.provider === provider);
        if (!client) continue;
        const toggle = ui.element("input");
        const label = ui.element("label", undefined, "client-toggle");
        toggle.type = "checkbox";
        toggle.setAttribute("aria-label", ui.clientLabel(client, ui.topology));
        toggle.addEventListener("change", () => {
          const pair = "pair:" + client.provider_id + ":" + client.location;
          if (toggle.checked) {
            exceptions.delete(client.name);
            exceptions.delete(pair);
            if (!selectedClients([...selection], [...exceptions]).includes(client.name)) selection.add(pair);
          } else {
            selection.delete(client.name);
            selection.delete(pair);
            if (selectedClients([...selection], [...exceptions]).includes(client.name)) exceptions.add(pair);
          }
          update();
        });
        checks.set(client.name, toggle);
        label.append(toggle);
        cell.append(label);
      }
    }
    matrix.append(legend, shortcuts, table);
    update();
    return matrix;
  }

  function renderRule(step, rule, index, updateStepCount) {
    const block = ui.element("div", undefined, "rule-card");
    const spec = method(rule.id);
    const methodField = ui.element("select");
    ui.optionList(methodField, ui.topology.methods.map(item => [item.id, item.label]), rule.id);
    methodField.addEventListener("change", () => {
      const replacement = newRule(methodField.value);
      replacement.clients = rule.clients;
      if (rule.except) replacement.except = rule.except;
      step.rules[index] = replacement;
      render();
      ruleField(step, index, "method")?.focus();
    });
    methodField.dataset.control = "method";
    const siteField = ui.element("select");
    const sites = spec.sites || [];
    const labels = sites.map(id => [id, ui.topology.sites[id] || ui.titleCase(id)]);
    ui.optionList(siteField, labels, rule.site);
    siteField.addEventListener("change", () => { rule.site = siteField.value; });
    const fields = ui.element("div", undefined, "rule-settings");
    fields.append(field("Method", methodField));
    if (labels.length) fields.append(field("Destination", siteField));
    if (spec.parameter) {
      const value = fieldInput("number", rule.value);
      value.min = spec.parameter.min;
      value.max = spec.parameter.max;
      value.addEventListener("input", () => { rule.value = Number(value.value); });
      const caption = spec.parameter.label || "Value";
      fields.append(field(caption + (spec.parameter.unit ? " (" + spec.parameter.unit + ")" : ""), value));
    }
    fields.append(ui.button("Remove method", () => {
      step.rules.splice(index, 1);
      render();
      (ruleField(step, Math.min(index, step.rules.length - 1), "method") ||
        stepNode(step)?.querySelector(".add-method"))?.focus();
    }, "text-action"));
    block.append(fields, scopeGrid(rule, updateStepCount));
    return block;
  }

  function stepNode(step) {
    return ui.$("builder-steps").children[draft.steps.indexOf(step)];
  }

  function ruleField(step, ruleIndex, key) {
    return stepNode(step)?.querySelectorAll(".rule-card")[ruleIndex]?.querySelector("[data-control='" + key + "']");
  }

  function moveStep(index, direction) {
    const step = draft.steps[index];
    const next = index + direction;
    [draft.steps[index], draft.steps[next]] = [draft.steps[next], step];
    render();
    stepNode(step)?.querySelector(".step-label")?.focus();
  }

  function renderStep(step, index) {
    const panel = ui.element("section", undefined, "builder-step");
    const count = ui.element("small");
    const heading = ui.element("header", undefined, "builder-step-head");
    const title = ui.element("div");
    const sequence = reviseState ? "Change settings" : "Step " + (index + 1);
    title.append(ui.element("h3", sequence), count);
    const actions = ui.element("div", undefined, "step-actions");
    if (!reviseState && draft.steps.length > 1) {
      const earlier = ui.button("Move up", () => moveStep(index, -1), "text-action");
      const later = ui.button("Move down", () => moveStep(index, 1), "text-action");
      earlier.disabled = index === 0;
      later.disabled = index === draft.steps.length - 1;
      actions.append(earlier, later, ui.button("Remove step", () => {
        draft.steps.splice(index, 1);
        render();
        const next = draft.steps[Math.min(index, draft.steps.length - 1)];
        stepNode(next)?.querySelector(".step-label")?.focus();
      }, "text-action"));
    }
    heading.append(title, actions);
    const name = fieldInput("text", step.label);
    name.maxLength = 80;
    name.className = "step-label";
    name.addEventListener("input", () => { step.label = name.value; });
    const duration = fieldInput("number", step.seconds);
    duration.min = "3";
    duration.max = "600";
    duration.addEventListener("input", () => {
      step.seconds = Number(duration.value);
      renderEstimate();
    });
    const settings = ui.element("div", undefined, "step-settings");
    settings.append(field("Step label", name), field("Duration, seconds", duration));
    panel.append(heading, settings);
    function updateStepCount() {
      const distinct = new Set(step.rules.flatMap(rule => selectedClients(rule.clients, rule.except))).size;
      count.textContent = distinct === 0 ? "Healthy condition" :
        distinct + " of " + ui.topology.clients.length + " clients selected";
    }
    for (const [ruleIndex, rule] of step.rules.entries()) panel.append(renderRule(step, rule, ruleIndex, updateStepCount));
    updateStepCount();
    panel.append(ui.button("Add a method", () => {
      step.rules.push(newRule());
      render();
      ruleField(step, step.rules.length - 1, "method")?.focus();
    }, "add-method"));
    return panel;
  }

  function render() {
    ui.$("builder-steps").replaceChildren(...draft.steps.map(renderStep));
    ui.$("builder-reference").hidden = !draft.reference && !openedPreset;
    ui.$("builder-reference").textContent = openedPreset?.description ||
      (draft.reference ? "Simulated conditions from the selected historical event." : "");
    ui.$("builder-add-step").hidden = !!reviseState;
    ui.$("builder").classList.toggle("revising", !!reviseState);
    ui.$("builder-title").textContent = reviseState ? "Change methods in this recording" : "Build an experiment";
    ui.$("builder-start").textContent = reviseState ? "Apply settings" : "Start combined recording";
    renderEstimate();
  }

  function renderEstimate() {
    if (!draft) return;
    const steps = draft.steps.map(step => step.seconds);
    const baseline = Number(ui.$("builder-seconds").value);
    const durations = reviseState ? [...steps, ...reviseState.remaining] : [baseline, ...steps, baseline];
    ui.renderEstimate("builder-estimate", durations);
  }

  function setOpen(open) {
    const builder = ui.$("builder");
    builder.hidden = !open;
    ui.$("show-builder").setAttribute("aria-expanded", String(open));
    if (open) {
      ui.$("builder-title").focus({preventScroll: true});
      builder.scrollIntoView({block: "nearest"});
    }
  }

  async function loadPresets() {
    loadingPresets ||= ui.api("/api/presets").finally(() => { loadingPresets = null; });
    try {
      const response = await loadingPresets;
      presets = response.presets;
      ui.optionList(ui.$("builder-preset"), [["", "Custom settings"], ...presets.map(p => [p.id, p.title])]);
    } catch {
      presets = [];
      ui.optionList(ui.$("builder-preset"), [["", "Presets unavailable"]]);
    }
  }

  function open(idea) {
    if (!ui.topology.methods?.length) {
      ui.message("The controller has no combined experiment settings.", true);
      return;
    }
    if (reviseState || !draft || idea) {
      reviseState = null;
      draft = {
        reference: idea?.reference || "",
        snapshot: idea?.snapshot ?? null,
        steps: idea?.steps?.length ? idea.steps.map(normalizeStep) : [newStep()],
      };
      openedPreset = idea?.preset ? {...idea, id: idea.preset, normalized: JSON.stringify(draft.steps)} : null;
      ui.$("builder-name").value = idea?.title || "Combined experiment";
      ui.$("builder-preset").value = "";
      ui.$("builder-transfer").value = idea?.transfer_site || "allowed";
      render();
    }
    loadPresets();
    setOpen(true);
  }

  function revise(state) {
    reviseState = {run: state.run, revision: state.revision,
      remaining: (state.plan || []).slice(state.step_index + 1).map(step => step.seconds)};
    openedPreset = null;
    draft = {reference: "", steps: [normalizeStep({
      label: "Apply revised settings", seconds: state.step_seconds || 8, rules: state.rules || [],
    })]};
    render();
    setOpen(true);
  }

  async function submit(event) {
    event.preventDefault();
    ui.message("");
    if (draft.steps.some(step => step.rules.some(rule => rule.clients.length === 0))) {
      ui.message("Select at least one client for each method. Remove a method to leave it inactive.", true);
      return;
    }
    try {
      if (reviseState) {
        const step = draft.steps[0];
        await ui.command("/api/action", {action: "revise", revision: reviseState.revision, ...step});
      } else {
        const options = {seconds: Number(ui.$("builder-seconds").value), auto: ui.$("builder-auto").checked,
          transfer_site: ui.$("builder-transfer").value};
        const name = ui.$("builder-name").value.trim();
        const unchanged = openedPreset && name === openedPreset.title &&
          options.transfer_site === (openedPreset.transfer_site || "allowed") &&
          JSON.stringify(draft.steps) === openedPreset.normalized;
        const request = unchanged ? {preset: openedPreset.id,
          ...(Number.isInteger(draft.snapshot) ? {snapshot: draft.snapshot} : {}), ...options} :
          {name, steps: draft.steps, ...(draft.reference ? {reference: draft.reference} : {}),
            ...(Number.isInteger(draft.snapshot) ? {snapshot: draft.snapshot} : {}), ...options};
        await ui.command("/api/runs", request);
      }
      setOpen(false);
      if (reviseState) draft = null;
      reviseState = null;
    } catch (error) {
      ui.message(error.message, true);
    }
  }

  function sync(state, ready, pending) {
    ui.$("builder-start").disabled = pending || !ready || (reviseState ?
      state.run !== reviseState.run || state.revision !== reviseState.revision : !!state.run);
    if (!ui.$("builder").hidden) renderEstimate();
  }

  function init(context) {
    ui = context;
    ui.optionList(ui.$("builder-transfer"), ["allowed", "restricted"].map(id => [id, ui.topology.sites[id]]), "allowed");
    ui.$("show-builder").addEventListener("click", () => open());
    ui.$("close-builder").addEventListener("click", () => {
      setOpen(false);
      (reviseState ? ui.$("revise") : ui.$("show-builder"))?.focus();
    });
    ui.$("builder-preset").addEventListener("change", () => {
      const preset = presets.find(item => item.id === ui.$("builder-preset").value);
      if (!preset?.steps?.length) {
        openedPreset = null;
        draft.reference = "";
        draft.snapshot = null;
        render();
        return;
      }
      draft = {reference: preset.reference || "", steps: preset.steps.map(normalizeStep)};
      openedPreset = {...preset, normalized: JSON.stringify(draft.steps)};
      ui.$("builder-name").value = preset.title;
      ui.$("builder-transfer").value = preset.transfer_site || "allowed";
      render();
    });
    ui.$("builder-add-step").addEventListener("click", () => {
      const step = newStep("Change settings");
      draft.steps.push(step);
      render();
      stepNode(step)?.querySelector(".step-label")?.focus();
    });
    ui.$("builder-seconds").addEventListener("input", renderEstimate);
    ui.$("builder-form").addEventListener("submit", submit);
  }

  return {init, open, revise, sync};
})();
