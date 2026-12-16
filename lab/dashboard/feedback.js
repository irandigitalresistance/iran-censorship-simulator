"use strict";

window.LabFeedback = (() => {
  let ui, refreshing = false, busy = false, previous = "", timer;
  const statusLabels = {
    queued: ["Queued for the lab", ""],
    testing: ["Running a local test", "active"],
    ready: ["Ready for review", "ok"],
    approved: ["Approved revision", "ok"],
    rejected: ["Rejected", ""],
    inconclusive: ["Inconclusive", "blocked"],
    expired: ["Source details expired", ""],
  };
  const verificationLabels = {
    consistent: "Consistent with Iran",
    different: "Different network indicated",
    unavailable: "Lookup unavailable",
    skipped: "Lookup skipped",
  };

  function notice(value, error = false) {
    const field = ui.$("feedback-notice");
    field.textContent = value;
    field.classList.toggle("error", error);
    field.hidden = !value;
  }

  function expiry(value) {
    if (!value) return "—";
    const date = new Date(value);
    return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleDateString();
  }

  function figure(value, unit) {
    if (typeof value !== "number") return "—";
    return new Intl.NumberFormat(undefined, {maximumFractionDigits: 2}).format(value) + (unit ? " " + unit : "");
  }

  function reportTitle(report) {
    return [report.observed_date, report.provider, report.region].filter(Boolean).join(" · ") ||
      "Volunteer report";
  }

  function renderJob(job) {
    const item = ui.element("article", undefined, "feedback-job");
    const head = ui.element("header");
    const labels = statusLabels[job.status] || [ui.titleCase(ui.clean(job.status)), ""];
    const meta = ui.element("div", undefined, "guide-meta");
    meta.append(ui.badge(...labels));
    if (job.version) meta.append(ui.element("small", "Revision " + job.version));
    head.append(ui.element("h3", job.metric || "Scenario comparison"), meta);
    item.append(head);
    if (job.reason) item.append(ui.element("p", job.reason));
    if (job.observations) {
      const {samples, low, high} = job.observations;
      const count = samples === 1 ? "1 comparable volunteer report" : samples + " comparable volunteer reports";
      const spread = low === high ? figure(low, job.unit) : figure(low) + "–" + figure(high, job.unit);
      item.append(ui.element("p", count + " · Range of report medians " + spread + ".", "source-limit"));
    }
    if ([job.observed, job.current, job.candidate].some(value => typeof value === "number")) {
      const card = ui.element("dl", undefined, "trial-values");
      for (const [label, value] of [["Volunteer observation", job.observed],
        ["Current simulation", job.current], ["Tested proposal", job.candidate]]) {
        const cell = ui.element("div");
        cell.append(ui.element("dt", label), ui.element("dd", figure(value, job.unit)));
        card.append(cell);
      }
      item.append(card);
    }
    if (job.measurements?.current && job.measurements?.candidate) {
      const {current, candidate, tolerance} = job.measurements;
      item.append(ui.element("p", "Current run " + figure(current.low) + "–" + figure(current.high, job.unit) +
        " across " + current.samples + " samples. Proposed run " + figure(candidate.low) + "–" +
        figure(candidate.high, job.unit) + " across " + candidate.samples + " samples. Required improvement " +
        figure(tolerance, job.unit) + ".", "source-limit"));
    }
    if (job.current_steps?.length || job.proposed_steps?.length) item.append(trialSettings(job));
    const actions = ui.element("div", undefined, "guide-meta");
    for (const [index, run] of (job.run_ids || []).entries()) {
      if (typeof run !== "string") continue;
      const label = job.run_ids.length === 2 ? (index === 0 ? "Open current run" : "Open proposed run") : "Open test recording";
      actions.append(ui.button(label, () => ui.navigate("live", {key: run}), "table-link"));
    }
    if (job.status === "ready") {
      if (job.eligible_for_approval) actions.append(decisionButton("Approve tested revision", "approve", job.id, "primary"));
      else item.append(ui.element("p", "Experimental result. Approval requires three comparable sessions or independent corroboration."));
      actions.append(decisionButton("Reject proposal", "reject", job.id, "text-action"));
    }
    if (actions.children.length) item.append(actions);
    return item;
  }

  function trialSettings(job) {
    const section = ui.element("details", undefined, "trial-settings");
    section.dataset.comparison = job.id;
    section.append(ui.element("summary", "View settings applied in both trials"));
    const columns = ui.element("div", undefined, "provider-comparison");
    for (const [label, steps] of [["Current", job.current_steps || []], ["Proposed", job.proposed_steps || []]]) {
      const column = ui.element("section");
      column.append(ui.element("h4", label));
      const list = ui.element("ol");
      for (const step of steps) {
        const row = ui.element("li");
        row.append(ui.element("strong", step.label + " · " + step.seconds + " s"));
        const rules = ui.element("ul");
        for (const rule of step.rules || []) {
          const setting = ui.topology.methods?.find(method => method.id === rule.id);
          const clients = (rule.clients || []).map(client => {
            const match = ui.topology.clients.find(row => row.name === client);
            return match ? ui.clientLabel(match) : ui.topology.scopes[client] || client;
          });
          const content = [setting?.label || ui.clean(rule.id), ui.topology.sites[rule.site] || rule.site,
            rule.value !== undefined ? figure(rule.value, setting?.parameter?.unit) : "",
            clients.join(", ")].filter(Boolean).join(" · ");
          rules.append(ui.element("li", content));
        }
        if (rules.children.length) row.append(rules);
        list.append(row);
      }
      column.append(list);
      columns.append(column);
    }
    section.append(columns);
    return section;
  }

  function decisionButton(label, action, id, style) {
    const node = ui.button(label, () => runAction("/api/feedback/decision", {job: id, action},
      action === "approve" ? "The tested revision is available for future runs." : "Proposal rejected."), style);
    node.dataset.feedbackKey = action + "-" + id;
    node.disabled = busy;
    return node;
  }

  function renderReport(report, comparisons) {
    const details = ui.element("details", undefined, "feedback-report");
    details.dataset.report = report.report_id;
    const summary = ui.element("summary");
    const headings = ui.element("div");
    headings.append(ui.element("strong", reportTitle(report)),
      ui.element("small", (verificationLabels[report.verification] || "Network verification unspecified") +
        (report.expires_at ? " · Expires " + expiry(report.expires_at) : "")));
    summary.append(headings, ui.element("span", typeof report.attempt_count === "number" ?
      report.attempt_count + " attempts" : "Details", "pill"));
    const panel = ui.element("div", undefined, "report-details");
    panel.append(ui.element("p", ["Diagnostic profile " + (report.profile || "unspecified"),
      report.provider_source ? "Provider " + ui.clean(report.provider_source) : ""].filter(Boolean).join(" · ")));
    const records = comparisons.filter(row => row.report_id === report.report_id);
    const events = ui.element("div", undefined, "session-events");
    const showEvents = ui.button("View session events", async () => {
      showEvents.disabled = true;
      try {
        const result = await ui.api("/api/feedback/report?id=" + encodeURIComponent(report.report_id));
        events.replaceChildren(sessionEvents(result.report?.attempts || []));
      } catch (error) {
        events.replaceChildren(ui.element("p", error.message));
      } finally {
        showEvents.disabled = false;
      }
    }, "table-link");
    panel.append(comparisonTable(records), showEvents, events);
    details.append(summary, panel);
    return details;
  }

  function comparisonTable(records) {
    const table = ui.element("div", undefined, "table-scroll");
    const stages = counts => Object.entries(counts || {}).map(([key, count]) => key.toUpperCase() + " " + count).join(" · ") || "—";
    table.append(ui.table(["Check", "Attempted", "Passed", "Failed", "Not run", "Stopped early", "Median time", "Rate", "Stage outcomes", "Recent lab requests"],
      records.map(row => [ui.titleCase(ui.clean(row.check)) + " " + row.kind, row.attempts, row.successes, row.failures,
        row.not_run, row.interrupted, figure(row.median_ms, "ms"), figure(row.typical_kbps, "kbit/s"), stages(row.stage_counts),
        row.lab?.attempts ? row.lab.successes + " / " + row.lab.attempts + " passed · " +
          figure(row.lab.median_ms, "ms") + " median · " + stages(row.lab.stage_counts) : "—"]),
      "No comparable outcomes for this report."));
    return table;
  }

  function sessionEvents(attempts) {
    const holder = ui.element("div", undefined, "table-scroll");
    const rows = attempts.flatMap(attempt => (attempt.events || []).map(event => [
      ui.titleCase(attempt.check), ui.titleCase(attempt.kind), figure(event.offset_ms, "ms"),
      ui.titleCase(ui.clean(event.event)), ui.titleCase(ui.clean(attempt.outcome)),
    ]));
    holder.append(ui.table(["Check", "Test", "Elapsed in this attempt", "Event", "Final outcome"], rows,
      "No event sequence was recorded for this session."));
    return holder;
  }

  function renderPreset(preset) {
    const wrap = ui.element("article", undefined, "feedback-job");
    wrap.append(ui.element("h3", preset.title));
    const versions = ui.element("ul", undefined, "version-list");
    for (const version of preset.versions || []) {
      const row = ui.element("li");
      let caption = version.version ? "Revision " + version.version : "Original preset";
      const displayDate = expiry(version.created_at);
      if (displayDate !== "—") caption += " · " + displayDate;
      row.append(ui.element("span", caption));
      if (version.version === preset.active_version) row.append(ui.badge("Current", "ok"));
      else {
        const restore = ui.button("Use this revision", () => runAction("/api/feedback/rollback",
          {preset: preset.id, version: version.version}, "Selected revision restored for future experiments."), "text-action");
        restore.dataset.feedbackKey = "rollback-" + preset.id + "-" + version.version;
        restore.disabled = busy;
        row.append(restore);
      }
      versions.append(row);
    }
    wrap.append(versions);
    return wrap;
  }

  function render(data) {
    const jobs = ui.$("feedback-jobs");
    const reports = ui.$("feedback-reports");
    const presets = ui.$("feedback-presets");
    const expanded = new Set([...reports.querySelectorAll("details[open]")].map(node => node.dataset.report));
    const history = new Set([...jobs.querySelectorAll(".trial-settings[open]")].map(node => node.dataset.comparison));
    const focus = document.activeElement?.dataset?.feedbackKey;
    jobs.replaceChildren(...(data.jobs?.length ? data.jobs.map(renderJob) : [
      ui.element("p", "Eligible reports will appear here with their tests and results.", "empty"),
    ]));
    for (const row of jobs.querySelectorAll(".trial-settings")) row.open = history.has(row.dataset.comparison);
    reports.replaceChildren(...(data.reports?.length ? data.reports.map(report => {
      const row = renderReport(report, data.comparisons || []);
      row.open = expanded.has(report.report_id);
      return row;
    }) : [ui.element("p", "No volunteer observations are currently available.", "empty")]));
    if (data.aggregate?.length) {
      const aggregate = ui.element("div", undefined, "report-aggregate table-scroll");
      aggregate.append(ui.element("h3", "Retained totals"),
        ui.table(["Check", "Submissions", "Attempts", "Succeeded"], data.aggregate.map(row =>
          [ui.titleCase(ui.clean(row.service)), row.submissions, row.attempts, row.successes]), ""));
      reports.append(aggregate);
    }
    presets.replaceChildren(...(data.presets?.length ? data.presets.map(renderPreset) : [
      ui.element("p", "No changes have been approved yet.", "empty"),
    ]));
    if (data.audit?.length) {
      const audit = ui.element("div", undefined, "report-aggregate table-scroll");
      audit.append(ui.element("h3", "Decision history"), ui.table(["Date", "Measure", "Decision", "Revision"],
        data.audit.map(row => [expiry(row.time_ms), ui.titleCase(row.metric), ui.titleCase(row.action), row.version]), ""));
      presets.append(audit);
    }
    if (focus) [...document.querySelectorAll("[data-feedback-key]")]
      .find(node => node.dataset.feedbackKey === focus)?.focus({preventScroll: true});
  }

  async function refresh() {
    if (refreshing || busy || ui.activePage() !== "feedback") return;
    refreshing = true;
    try {
      const result = await ui.api("/api/feedback");
      if (busy || ui.activePage() !== "feedback") return;
      const updated = JSON.stringify(result);
      if (updated !== previous) {
        render(result);
        previous = updated;
      }
    } catch (error) {
      notice(error.message, true);
    } finally {
      refreshing = false;
    }
  }

  async function mutate(task, complete) {
    if (busy) return;
    busy = true;
    const oldControls = document.querySelectorAll("[data-feedback-key], #feedback-import");
    for (const control of oldControls) control.disabled = true;
    notice("");
    try {
      const result = await task();
      complete(result);
    } catch (error) {
      notice(error.message, true);
    } finally {
      busy = false;
      for (const control of oldControls) control.disabled = false;
      refresh();
    }
  }

  function runAction(path, data, success) {
    mutate(() => ui.api(path, data), () => notice(success));
  }

  function submit(event) {
    event.preventDefault();
    const input = ui.$("feedback-zip");
    const file = input.files[0];
    if (!file) return;
    mutate(async () => {
      const response = await fetch("/api/feedback/import", {method: "POST",
        headers: {"Content-Type": "application/zip"}, body: file});
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || "The ZIP could not be imported.");
      return result;
    }, result => {
      input.value = "";
      if (result.expired) notice("This report has expired. Its original retention date still applies.");
      else if (result.duplicate) notice("This report is already recorded.");
      else if (result.queued?.length) notice("Report imported. A comparison test is in the queue.");
      else notice("Report imported and available for review.");
    });
  }

  function init(context) {
    ui = context;
    ui.$("feedback-import-form").addEventListener("submit", submit);
  }

  function show() {
    refresh();
    timer ||= window.setInterval(refresh, 1600);
  }

  return {init, show};
})();
