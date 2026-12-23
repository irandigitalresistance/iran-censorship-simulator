"use strict";

window.LabTunnels = (() => {
  let ctx, $, topology, selected = "", recordings = [], pending = false;
  let revision = 0, listKey = "", viewKey = "", lastRender = "", rosterKey = "";
  const sshHelp = "Local Docker opens a key-only SSH session on demand. No SSH port is published.";

  function error(text) {
    $("tunnel-error").hidden = !text;
    $("tunnel-error").textContent = text;
  }

  function show(key) {
    revision++;
    selected = /^[a-f0-9]{16}$/.test(key) ? key : "";
    listKey = viewKey = lastRender = "";
    error("");
  }

  function ssh() {
    const node = $("ssh-node").value;
    $("ssh-command").textContent = node ? "python3 -m lab ssh --port " + (location.port || "80") + " " + node : "";
    $("ssh-status").textContent = sshHelp;
  }

  function roster(info) {
    const signature = topology.version + "/" + info.nodes.join();
    if (signature === rosterKey) return;
    rosterKey = signature;
    const nodes = [...info.nodes, "controller"];
    ctx.optionList($("tunnel-client"), topology.clients.map(c => [c.name, ctx.clientLabel(c, topology)]));
    ctx.optionList($("ssh-node"), nodes.map(node => [node, node]), $("ssh-node").value || $("tunnel-client").value);
    $("ssh-count").textContent = nodes.length + " online";
    ssh();
  }

  function estimate() {
    const stages = $("tunnel-condition").value === "all" ? 6 + topology.tunnels.length : 3;
    const seconds = Number($("tunnel-seconds").value);
    $("tunnel-duration").textContent = stages + " stages · " + (seconds * stages) + " s plus setup and capture";
    ctx.renderEstimate("tunnel-estimate", Array(stages).fill(seconds));
  }

  function init(context) {
    ctx = context;
    ({$, topology} = ctx);
    ctx.optionList($("tunnel-condition"), [
      ["all", "All conditions"], ["dns", "False DNS answer"], ["direct", "Block destination address"],
      ["relay", "Block relay address"], ...(topology.tunnels || []).map(p => [p.id, "Drop TCP " + p.port + " · " + p.label]),
      ["shutdown", "Withdraw outside routes"],
    ]);
    $("tunnel-seconds").oninput = estimate;
    $("tunnel-condition").onchange = estimate;
    $("tunnel-client").onchange = () => {
      $("ssh-node").value = $("tunnel-client").value;
      ssh();
    };
    $("ssh-node").onchange = ssh;
    $("tunnel-shell-link").onclick = () => {
      $("tunnel-shell").scrollIntoView({block: "center"});
      $("ssh-node").focus({preventScroll: true});
    };
    $("ssh-copy").onclick = async () => {
      try {
        await navigator.clipboard.writeText($("ssh-command").textContent);
        $("ssh-status").textContent = "Copied. Paste the command in your local terminal.";
      } catch {
        const range = document.createRange();
        range.selectNodeContents($("ssh-command"));
        window.getSelection().removeAllRanges();
        window.getSelection().addRange(range);
        $("ssh-status").textContent = "The command is selected. Copy it to your terminal.";
      }
    };
    $("tunnel-record").onchange = () => ctx.navigate("tunnels", {key: $("tunnel-record").value});
    $("tunnel-stop").onclick = () => submit(true);
    $("tunnel-form").onsubmit = event => {
      event.preventDefault();
      submit(false);
    };
  }

  async function submit(stop) {
    if (pending) return;
    pending = true;
    error("");
    $("tunnel-start").disabled = $("tunnel-stop").disabled = true;
    try {
      if (stop) {
        await ctx.command("/api/action", {action: "stop", revision: ctx.getStatus().state.revision});
      } else {
        const state = await ctx.command("/api/runs", {seconds: Number($("tunnel-seconds").value),
          tunnel: {client: $("tunnel-client").value, condition: $("tunnel-condition").value}});
        if (ctx.activePage() === "tunnels") ctx.navigate("tunnels", {key: state.run});
      }
    } catch (reason) {
      error(reason.message);
    } finally {
      pending = false;
    }
  }

  function syncControls(info) {
    const state = info.state;
    const ready = info.nodes.length === topology.nodes.length;
    const running = !!state.tunnel;
    $("tunnel-state").textContent = running ? state.step_label : state.run || info.review_busy ?
      "Another experiment is active" : ready ? "Ready" : "Waiting for nodes";
    $("tunnel-state").className = "pill " + (state.run ? "active" : ready ? "ok" : "");
    $("tunnel-start").disabled = pending || !ready || !!state.run || info.review_busy;
    $("tunnel-start").hidden = running;
    $("tunnel-stop").hidden = !running;
    $("tunnel-stop").disabled = pending || ["draining", "finalizing"].includes(state.phase);
    for (const id of ["tunnel-client", "tunnel-condition", "tunnel-seconds"]) $(id).disabled = running || pending;
    if (running) {
      $("tunnel-client").value = state.tunnel.client;
      $("tunnel-condition").value = state.tunnel.condition;
      $("tunnel-seconds").value = state.seconds;
    }
    estimate();
  }

  async function refresh(info) {
    const current = revision;
    roster(info);
    syncControls(info);
    const list = [info.state.run || "idle", info.last_run].join("/");
    if (list !== listKey) {
      const all = await ctx.api("/api/runs");
      if (current !== revision) return;
      recordings = all.filter(run => run.config.tunnel);
      listKey = list;
      viewKey = "";
      if (!recordings.some(run => run.id === selected)) selected = recordings[0]?.id || "";
      ctx.optionList($("tunnel-record"), recordings.map(run => {
        const date = new Date(run.start_ms).toLocaleString();
        return [run.id, date + " · " + run.config.tunnel.client + " · " + run.status];
      }), selected);
      $("tunnel-record").hidden = !recordings.length;
    }
    const record = recordings.find(run => run.id === selected);
    const live = !!record && record.id === info.state.run;
    if (!live && viewKey === (selected || "empty")) return;
    const checks = record ? await ctx.api("/api/runs/" + record.id + "/events?kind=tunnel") : [];
    if (current !== revision) return;
    viewKey = selected || "empty";
    const signature = [viewKey, record?.status, checks[0]?.id, checks.length, live && info.state.step_id].join("/");
    if (signature === lastRender) return;
    lastRender = signature;
    render(record, checks, live ? info.state : null);
  }

  function result(record, step, path, check, client) {
    if (!check) return ctx.element("span", record.status === "active" ? "Waiting" : "No check", "tunnel-missing");
    const changed = check.end_revision !== check.revision;
    const ok = check.outcome === "ok";
    const label = changed ? "Overlap" : ok ? "Passed" : ({
      timeout: "Timeout", "dns-failed": "DNS failed", "tcp-failed": "TCP failed",
      "body-mismatch": "Mismatch", "connection-failed": "Closed",
    })[check.outcome] || "Failed";
    const tone = changed ? "overlap" : ok ? "passed" : "failed";
    const node = ctx.button(label, () => ctx.openTrace(record.id, {...check, step_label: step.label, client_label: client}),
      "tunnel-check " + tone);
    const ms = Number(check.elapsed_ms.toFixed(1)) + " ms";
    node.append(ctx.element("small", ms));
    node.title = check.detail || (ok ? "HTTP 200 and matching response token" : ctx.clean(check.outcome));
    node.setAttribute("aria-label", [step.label, path.label, label, ms, "Open trace"].join(", "));
    return node;
  }

  function render(record, checks, state) {
    const config = record?.config;
    const network = config?.topology || topology;
    const paths = [{id: "direct", label: "Direct HTTP", port: 80}, ...network.tunnels];
    const client = config ? ctx.clientLabel(network.clients.find(c => c.name === config.tunnel.client), network) : "";
    const measured = checks.filter(check => check.revision === check.end_revision);
    const passed = measured.filter(check => check.outcome === "ok").length;
    $("tunnel-subtitle").textContent = record ? [client, passed + " passed", (measured.length - passed) + " failed",
      (config.plan.length * paths.length - measured.length) + " unmeasured", record.status].join(" · ") :
      "Run a comparison to see which paths reach restricted.test. No measurements yet.";
    const grid = ctx.element("table");
    const head = grid.createTHead().insertRow();
    head.append(ctx.element("th", "Network stage"));
    for (const path of paths) {
      const th = ctx.element("th", path.label);
      th.scope = "col";
      th.append(ctx.element("small", "TCP " + path.port));
      head.append(th);
    }
    const body = grid.createTBody();
    for (const step of config?.plan || [{id: "preview", label: "Healthy baseline"}]) {
      const row = body.insertRow();
      const title = ctx.element("th", step.label);
      title.scope = "row";
      if (state?.step_id === step.id) row.setAttribute("aria-current", "step");
      row.append(title);
      for (const path of paths) {
        const check = checks.find(item => item.step_id === step.id && item.path === path.id);
        row.insertCell().append(record ? result(record, step, path, check, client) : "—");
      }
    }
    $("tunnel-matrix").replaceChildren(grid);
    $("tunnel-note").hidden = !record?.note;
    $("tunnel-note").textContent = record?.note || "";
    $("tunnel-links").hidden = !record;
    if (record) {
      $("tunnel-live").href = "#live/" + record.id;
      $("tunnel-export").hidden = !!state;
      $("tunnel-export").href = "/api/runs/" + record.id + "/export";
    }
  }

  return {init, show, refresh, error};
})();
