// Run with Playwright installed and LAB_BROWSER_URL pointed at the local lab.
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {chromium} = require("playwright");

const base = process.env.LAB_BROWSER_URL || "http://127.0.0.1:8090";
const artifacts = process.env.LAB_BROWSER_ARTIFACTS;
const sourceAssets = process.env.LAB_BROWSER_SOURCE_ASSETS;

async function screenshot(page, name) {
  if (!artifacts) return;
  fs.mkdirSync(artifacts, {recursive: true});
  await page.screenshot({path: path.join(artifacts, name)});
}

async function checkLayout(page, width) {
  await page.setViewportSize({width, height: 900});
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    "Page exceeds viewport width at " + width + " px on " + page.url());
}

async function exerciseControls(page) {
  const topology = await fetch(base + "/api/topology").then(response => response.json());
  topology.feedback_review = true;
  const requests = [];
  const runId = "0123456789abcdef";
  const idle = {run: null, phase: "idle", revision: 0};
  let state = {...idle};
  let jobStatus = "ready";
  let expectedStep = 0;
  const jobId = "test-job";
  let activeVersion = 1;
  const capture = {packets: [], decisions: [], probes: []};
  function applyStep(phase, index, step) {
    const labels = {baseline: "Healthy baseline", recovery: "Recovery", experiment: "Apply settings"};
    state = {...state, phase, step_id: phase === "experiment" ? "step-" + index : phase,
      step_index: index, step_label: step?.label || labels[phase], rules: step?.rules || [],
      revision: state.revision + 1};
  }
  const apiRoutes = async route => {
    const request = route.request();
    const target = new URL(request.url());
    const send = json => route.fulfill({json});
    const url = target.pathname;
    if (request.method() === "POST") {
      const body = url === "/api/feedback/import" ? request.postDataBuffer() : request.postDataJSON();
      requests.push([url, body]);
      if (url === "/api/runs") {
        state = {...body, run: runId, phase: "baseline", revision: 1, step_id: "baseline", step_index: 0,
          step_label: "Healthy baseline", rules: [], total_steps: body.steps.length + 2};
        return send(state);
      }
      if (url === "/api/action") {
        if (body.action === "apply") applyStep("experiment", ++expectedStep, state.steps[0]);
        else if (body.action === "revise") applyStep("experiment", ++expectedStep, body);
        else if (body.action === "restore") applyStep("recovery", expectedStep + 1);
        return send(state);
      }
      if (url === "/api/feedback/import") return send({report_id: "a".repeat(32), queued: [jobId]});
      if (url === "/api/feedback/decision") {
        jobStatus = body.action === "approve" ? "approved" : "rejected";
        return send({status: jobStatus});
      }
      if (url === "/api/feedback/rollback") {
        activeVersion = body.version;
        return send({active_version: activeVersion});
      }
      throw new Error("Unexpected browser write " + url);
    }
    if (url === "/api/topology") return send(topology);
    if (url === "/api/status") return send({state, nodes: topology.nodes,
      acks: topology.nodes.map(node => ({node})), recorders: topology.capture_nodes,
      notes: [], free_bytes: 2000000000, quota_bytes: 2147483648});
    if (url.endsWith("/summary")) return send(capture);
    if (url.endsWith("/events") || url === "/api/runs") return send([]);
    if (url === "/api/feedback") return send({
      jobs: [{id: jobId, status: jobStatus, metric: "Latency", unit: "ms", observed: 350, current: 100,
        candidate: 325, version: 1, run_ids: [], current_steps: [], proposed_steps: []}],
      reports: [], comparisons: [], aggregate: [],
      presets: [{id: "reviewed-latency", title: "Latency", active_version: activeVersion,
        versions: [{version: 1}, {version: 0}]}],
    });
    return route.fallback();
  };
  await page.route(base + "/api/**", apiRoutes);
  try {
    await page.goto(base + "/?browser-controls=1#live");
    await page.getByRole("button", {name: "Build an experiment", exact: true}).click();
    const builder = page.locator("#builder");
    await builder.getByRole("checkbox", {name: "Auto advance"}).uncheck();
    await builder.getByRole("button", {name: "Add a method", exact: true}).click();
    await builder.locator(".rule-card").nth(1).getByLabel("Method", {exact: true}).selectOption("https");
    await builder.getByRole("button", {name: "Start combined recording"}).click();
    await page.locator("#apply").click();
    await page.locator("#revise").click();
    await builder.getByRole("button", {name: "Remove method"}).first().click();
    await builder.getByRole("button", {name: "Apply settings", exact: true}).click();
    await page.locator("#restore").click();
    assert.deepEqual(requests[0][1].steps[0].rules.map(rule => rule.id), ["dns", "https"]);
    assert.equal(requests[0][1].auto, false);
    assert.deepEqual(requests[2][1].rules.map(rule => rule.id), ["https"]);
    assert.equal(requests[2][1].action, "revise");
    assert.equal(requests[3][1].action, "restore");

    await page.getByRole("button", {name: "Volunteer feedback", exact: true}).click();
    await page.locator("#feedback-zip").setInputFiles({
      name: "example.zip", mimeType: "application/zip", buffer: Buffer.from("PK browser-only fixture"),
    });
    await page.getByRole("button", {name: "Import ZIP"}).click();
    await page.getByText("Report imported. A comparison test is in the queue.").waitFor();
    await page.getByRole("button", {name: "Approve tested revision"}).click();
    await page.getByText("Approved revision", {exact: true}).waitFor();
    await page.getByRole("button", {name: "Use this revision"}).click();
    await page.getByText("Selected revision restored for future experiments.").waitFor();
    assert.equal(requests[4][1].toString(), "PK browser-only fixture");
    assert.deepEqual(requests[5][1], {job: jobId, action: "approve"});
    assert.deepEqual(requests[6][1], {preset: "reviewed-latency", version: 0});
  } finally {
    await page.unroute(base + "/api/**", apiRoutes);
  }
}

async function generateFeedback(page) {
  await page.goto(base + "/?generate-feedback=1#live");
  const [started] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname === "/api/diagnostics" && response.status() === 201),
    page.getByRole("button", {name: "Generate feedback", exact: true}).click(),
  ]);
  const {run} = await started.json();
  assert.match(run, /^[a-f0-9]{16}$/);
  await page.getByRole("heading", {name: "Feedback recording", exact: true}).waitFor();
  const link = page.getByRole("link", {name: "Download feedback ZIP", exact: true})
    .and(page.locator(`[href="/api/runs/${run}/export"]`));
  await link.waitFor({timeout: 45000});
  await checkLayout(page, 320);
  await screenshot(page, "feedback-recording-mobile.png");
  await checkLayout(page, 1280);
  await screenshot(page, "feedback-recording.png");
  const [file] = await Promise.all([page.waitForEvent("download"), link.click()]);
  assert.equal(file.suggestedFilename(), `filtering-feedback-${run}.zip`);
  assert.equal(await file.failure(), null);
  if (artifacts) await file.saveAs(path.join(artifacts, file.suggestedFilename()));
  await page.reload();
  await link.waitFor();
}

async function run() {
  const browser = await chromium.launch({
    headless: true, executablePath: process.env.CHROME_EXECUTABLE || undefined,
  });
  try {
    const page = await browser.newPage({viewport: {width: 1280, height: 1024}});
    page.setDefaultTimeout(12000);
    if (sourceAssets) {
      const staticFiles = new Set(["/index.html", "/app.js", "/guide.js", "/experiments.js",
        "/feedback.js", "/providers.js", "/style.css", "/research.css"]);
      await page.route(base + "/**", async route => {
        const address = new URL(route.request().url()).pathname;
        const name = address === "/" ? "/index.html" : address;
        if (staticFiles.has(name)) {
          await route.fulfill({
            path: path.resolve(sourceAssets, name.slice(1)),
            headers: {"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"},
          });
        } else await route.continue();
      });
    }
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const catalog = await fetch(base + "/api/catalog").then(response => response.json());
    const topology = await fetch(base + "/api/topology").then(response => response.json());
    const choice = catalog.methods.find(item => item.demo?.id === "dns");
    assert(choice);

    await page.goto(base + "/");
    await page.getByRole("heading", {name: "Network overview"}).waitFor();
    await page.getByText(/^Estimated recording/).waitFor();
    await page.locator("#matrix-site").selectOption("restricted");
    await page.locator("#path-target").getByText("restricted.test", {exact: true}).waitFor();
    await checkLayout(page, 320);
    await checkLayout(page, 393);
    await checkLayout(page, 1280);

    const archivedDns = process.env.LAB_BROWSER_RECORDED_DNS;
    if (archivedDns) {
      const step = process.env.LAB_BROWSER_RECORDED_STEP || "experiment";
      const filters = new URLSearchParams({site: "restricted", protocol: "HTTPS",
        [step.startsWith("step-") ? "step_id" : "phase"]: step});
      const probes = await fetch(base + "/api/runs/" + archivedDns + "/latest?" + filters).then(reply => reply.json());
      const failed = probes.find(probe => probe.outcome === "dns-failed");
      assert(failed, "A recorded DNS failure is required for the trace check");
      await page.goto(base + "/#live/" + archivedDns);
      await page.locator("#matrix-site").selectOption("restricted");
      await page.locator("#matrix-protocol").selectOption("HTTPS");
      await page.locator("#matrix-phase").selectOption(step);
      await page.getByRole("button", {name: /DNS failed$/})
        .and(page.locator(`[data-client="${failed.client}"]`)).click();
      await page.locator("#path-gateway-state").getByText("Never reached", {exact: true}).waitFor();
      await screenshot(page, "live-dns-decision.png");
      await page.getByRole("button", {name: "Open request trace"}).click();
      await page.getByRole("heading", {name: "Connection stages", exact: true}).waitFor();
      assert(await page.locator(".trace-stages").getByText("Never reached", {exact: true}).count() >= 2);
      assert(await page.locator("#trace-events").getByText(/frame [0-9]+/).count() > 0);
      await screenshot(page, "request-trace.png");
      await page.getByRole("button", {name: "Close trace", exact: true}).click();
    }

    await page.goto(base + "/#methods/" + choice.id);
    await page.getByRole("heading", {name: choice.title, exact: true}).waitFor();
    assert.equal(await page.locator("#catalog-counts .count-number").nth(1).textContent(), String(catalog.methods.length));
    await page.getByRole("heading", {name: "Affected connection", exact: true}).waitFor();
    await page.getByRole("heading", {name: "Normal connection", exact: true}).waitFor();
    await screenshot(page, "methods-desktop.png");
    await checkLayout(page, 320);
    await screenshot(page, "methods-mobile.png");
    await checkLayout(page, 393);
    const another = catalog.methods.find(item => item.id !== choice.id);
    await page.getByLabel("Method to explain").selectOption(another.id);
    await page.getByRole("heading", {name: another.title, exact: true}).waitFor();
    await checkLayout(page, 1280);
    await page.getByLabel("Find a method").fill("unknown method phrase abc123");
    await page.getByText("No matching methods.").waitFor();
    await page.getByLabel("Find a method").fill("");
    await page.getByRole("button", {name: "Prepare lab demonstration"}).click();
    await page.getByRole("heading", {name: "Build an experiment", exact: true}).waitFor();
    const estimate = page.locator("#builder-estimate");
    await estimate.waitFor();
    const currentEstimate = await estimate.textContent();
    await page.getByLabel("Duration, seconds").fill("15");
    assert.notEqual(await estimate.textContent(), currentEstimate);
    await page.getByRole("button", {name: "Add a method", exact: true}).click();
    assert.equal(await page.locator(".rule-card").count(), 2);
    const first = page.locator(".rule-card").first();
    const second = page.locator(".rule-card").nth(1);
    const north = topology.clients.find(client => (client.location || client.region) === "north");
    const northName = topology.providers[north.provider].name + " · North";
    await second.getByLabel("Method", {exact: true}).selectOption("https");
    await second.getByRole("checkbox", {name: northName, exact: true}).uncheck();
    assert(await first.getByRole("checkbox", {name: northName, exact: true}).isChecked());
    assert(!await second.getByRole("checkbox", {name: northName, exact: true}).isChecked());
    await page.getByRole("button", {name: "Add a step", exact: true}).click();
    assert.equal(await page.locator(".builder-step").count(), 2);
    await checkLayout(page, 320);
    await screenshot(page, "builder-mobile.png");
    await checkLayout(page, 393);
    await checkLayout(page, 1280);

    await page.goto(base + "/#history/mobile-2022");
    const event = catalog.incidents.find(item => item.id === "mobile-2022");
    await page.getByRole("heading", {name: event.title, exact: true}).waitFor();
    await page.evaluate(() => window.scrollTo(0, 0));
    await screenshot(page, "history-desktop.png");
    await checkLayout(page, 320);
    await checkLayout(page, 393);
    assert.equal(await page.getByLabel("Historical event").inputValue(), event.id);
    await page.getByRole("button", {name: "Independent snapshot"}).click();
    await page.getByLabel("Condition to study").selectOption("1");
    await page.getByRole("button", {name: "Prepare lab recording"}).click();
    assert.equal(await page.locator(".builder-step").count(), 1);
    assert.equal(await page.getByLabel("Step label").inputValue(), event.steps[1].label);
    if (topology.catalog_version) {
      await page.goto(base + "/#providers");
      await page.getByText("Unexpected loopback answer", {exact: true}).waitFor();
      const active = new Set(Object.values(topology.providers).map(provider => provider.id));
      const add = ["rightel", "mobinnet", "pars-online", "tci"].find(id => !active.has(id));
      if (add) {
        const search = page.getByLabel("Find a provider");
        await search.fill(add);
        await search.press("Tab");
        await page.locator('#provider-locations input[value="ir-23"]').check();
        await page.getByRole("button", {name: "Preview resources"}).click();
        await page.getByRole("row", {name: `Containers ${topology.nodes.length + 1} ${topology.nodes.length + 3}`}).waitFor();
      }
      await page.getByText("RIPE Atlas reachability context").click();
      await page.getByText("35.7 ms", {exact: true}).waitFor();
      await checkLayout(page, 320);
      await checkLayout(page, 1280);
    }
    if (topology.feedback_review) {
      await page.getByRole("button", {name: "Volunteer feedback", exact: true}).click();
      await page.getByRole("heading", {name: "Imported observations"}).waitFor();
      await checkLayout(page, 320);
      await checkLayout(page, 393);
      await checkLayout(page, 1280);
    } else {
      await page.goto(base + "/#feedback");
      await page.getByRole("heading", {name: "Network overview"}).waitFor();
      assert.equal(new URL(page.url()).hash, "#live");
      assert.equal(await page.locator("#show-feedback-review").isVisible(), false);
    }
    if (process.env.LAB_BROWSER_GENERATE_FEEDBACK === "1") await generateFeedback(page);
    if (process.env.LAB_BROWSER_MOCK_WRITES === "1") await exerciseControls(page);
    assert.deepEqual(errors, []);
    console.log("Browser checks passed for selected routes, catalog filters, independent client assignments, historical snapshots and feedback.");
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
