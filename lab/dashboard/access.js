"use strict";

window.LabAccess = (() => {
  let $, api, element, button, optionList, data, loading;
  let methodId = "3", outcome = "";
  const pageSize = 7;
  const fields = ["provider", "from", "through", "condition", "evidence", "family", "coverage", "search"];
  const outcomes = {"": "All", worked: "Worked", mixed: "Mixed", failed: "Failed",
    indirect: "Indirect", unverified: "Unverified"};
  const number = n => n.toLocaleString("en-US");
  const field = name => $("access-" + name);
  const external = provider => provider.country && provider.country !== "IR";
  const label = (name, value) => element("span", value, "access-" + name);
  const dateFormat = new Intl.DateTimeFormat("en-GB", {day: "numeric", month: "short", year: "numeric", timeZone: "UTC"});
  const day = value => dateFormat.format(new Date(value + "T00:00:00Z"));

  function period(row) {
    if (!row.start) return "Undated";
    if (row.start === row.end) return day(row.start);
    if (row.period) return row.period;
    return day(row.start) + " – " + day(row.end);
  }

  function resultBadge(value) {
    return element("span", outcomes[value], "access-badge " + value);
  }

  function sourceLinks(links) {
    const box = element("div", undefined, "access-links");
    for (const [title, href] of links) {
      const link = element("a", title + (href.startsWith("https://") ? " ↗" : ""));
      link.href = href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      box.append(link);
    }
    return box;
  }

  function providerOptions() {
    const select = field("provider");
    optionList(select, [["", "Iran · all evidence"], ["national", "National data only"],
      ["unknown", "Unspecified provider"], ["local", "Local or offline"], ["all", "All registrations"]]);
    const shortNames = {AS197207: "MCI · Hamrah-e Aval", AS58224: "TCI · Telecommunication Company of Iran"};
    const name = id => shortNames[id] || data.providers[id].name;
    const options = Object.entries(data.providers).filter(([id]) => id.startsWith("AS") || id === "starlink")
      .sort(([a], [b]) => name(a).localeCompare(name(b)));
    for (const outside of [false, true]) {
      const group = element("optgroup");
      group.label = outside ? "Other or unverified registrations" : "Providers and networks";
      for (const [id, provider] of options) {
        if (Boolean(external(provider)) !== outside) continue;
        const suffix = id === "starlink" ? "" : " · " + id + (outside ? " · " + provider.country : "");
        group.append(new Option(name(id) + suffix, id));
      }
      select.append(group);
    }
  }

  function filterResults(method, filters) {
    const {provider, from, through, condition, evidence} = filters;
    const matches = [];
    for (const row of method.results) {
      if (evidence && row.evidence !== evidence) continue;
      if ((from || through) && (!row.start || row.end < from || (through && row.start > through))) continue;
      if (!provider && row.providers.some(id => external(data.providers[id]))) continue;
      if (provider && provider !== "all" && !row.providers.includes(provider)) continue;
      // Sub-day observations partition a daily result. They must never be added to it.
      if (condition && row.windows?.length) {
        for (const part of row.windows) {
          if (part.conditions.includes(condition)) matches.push({...row, ...part, windows: []});
        }
      } else if (!condition || row.conditions.includes(condition)) {
        matches.push(row);
      }
    }
    return matches;
  }

  function summarize(rows) {
    const observed = new Set(rows.map(r => r.outcome));
    if (observed.has("mixed") || (observed.has("worked") && observed.has("failed"))) return "mixed";
    return ["worked", "failed", "indirect", "unverified"].find(key => observed.has(key));
  }

  function archiveLinks(method, row) {
    if (!row.total) return row.sources;
    const file = row.time ? "iran-event-windows.csv" : "iran-provider-results.csv";
    return [method.id === "9" ? data.sources.web : data.sources.ooni,
      [row.time ? "Event windows (CSV)" : "Provider counts (CSV)", "/research/" + file],
      ["Test definition and limitations", "/research/iran-samples.md"]];
  }

  function observation(method, row) {
    const node = element("details", undefined, "access-row");
    const head = element("summary");
    const network = element("span", undefined, "access-network");
    const providers = row.providers.map(id => data.providers[id]);
    network.append(element("strong", providers.map(p => p.name).join(", ")));
    const dates = period(row) + (row.time ? " · " + row.time + " UTC" : "");
    network.append(element("small", dates));
    const situation = element("span", undefined, "access-situation");
    const name = row.context || row.conditions.map(c => data.conditions[c]).join(" · ");
    situation.append(element("span", name), element("small", [row.evidence, row.variant,
      row.total && row.providers[0], providers.some(external) && "Non-IR or unconfirmed"].filter(Boolean).join(" · ")));
    const value = element("span", undefined, "access-value");
    value.append(resultBadge(row.outcome));
    if (row.total) value.append(element("small", number(row.yes) + " / " + number(row.total)));
    head.append(network, situation, value);
    const body = element("div", undefined, "access-record");
    if (row.total) {
      body.append(element("strong", number(row.yes) + " worked · " + number(row.total - row.yes) + " failed"),
        element("p", method.criterion + ". OONI test " + method.test + "."));
      if (row.windows.length) {
        body.append(element("h4", "Breakdown by start time (UTC)"));
        for (const part of row.windows) {
          const line = element("div", undefined, "access-window");
          line.append(element("span", part.time + " · " + part.context),
            element("strong", number(part.yes) + " / " + number(part.total)));
          body.append(line);
        }
        body.append(element("small", "These windows are part of the daily total. Unlisted hours have no records."));
      }
      if (method.id === "27") body.append(element("p",
        "The setup flag was positive but no URL or ping succeeded. The cause remains unresolved."));
      if (method.id === "37" && row.start === "2022-09-24") body.append(element("p",
        "The OONI aggregate differs from the raw bootstrap fields. These counts use the raw result."));
      if (method.id === "29" && row.variant.includes("obfs4")) body.append(element("p",
        "Of the 34 positive tests, 32 also recorded a successful URL retrieval."));
    } else {
      body.append(element("p", row.note));
      if (row.evidence === "Reported") body.append(element("small",
        "Independently unverified. Dates may refer to publication. Named providers reflect the account."));
    }
    if (providers.some(external)) body.append(element("p",
      "Tagged IR by the probe, with a foreign or unconfirmed network registration. Excluded from the default view."));
    body.append(sourceLinks(archiveLinks(method, row)));
    node.append(head, body);
    return node;
  }

  function drawRows(container, {method, rows}) {
    if (!rows.length) {
      container.append(element("h3","Historical evidence"),element("p","No matched observations in the archive. This method has no measured success rate."));
      return;
    }
    const top = element("div", undefined, "access-row-heading");
    const filter = element("select");
    filter.setAttribute("aria-label", "Show evidence results");
    const groups = {
      "All results": rows,
      "With successes": rows.filter(r => ["worked", "mixed"].includes(r.outcome)),
      "With failures": rows.filter(r => ["failed", "mixed"].includes(r.outcome)),
      "Indirect evidence": rows.filter(r => r.outcome === "indirect"),
      "Unverified": rows.filter(r => r.outcome === "unverified"),
    };
    const choices = Object.entries(groups).filter(([, group]) => group.length);
    optionList(filter, choices.map(([key, group]) => [key, key + " (" + group.length + ")"]));
    filter.hidden = choices.every(([, group]) => group.length === rows.length);
    top.append(element("h3", "Evidence"), element("small", "Open a result for details and sources"), filter);
    const section = element("div");
    container.append(top, section);
    function showResults(page) {
      const selected = groups[filter.value];
      section.replaceChildren();
      for (const row of selected.slice(page * pageSize, (page + 1) * pageSize)) {
        const details = observation(method, row);
        details.open = selected.length === 1 && !row.total;
        section.append(details);
      }
      if (selected.length <= pageSize) return;
      const footer = element("div", undefined, "access-pager");
      function move(delta) {
        showResults(page + delta);
        section.querySelector("summary").focus({preventScroll: true});
        if (container.getBoundingClientRect().top < 0) container.scrollIntoView({block: "start"});
      }
      const previous = button("Previous", () => move(-1), "text-action");
      const next = button("Next", () => move(1), "text-action");
      previous.disabled = page === 0;
      next.disabled = (page + 1) * pageSize >= selected.length;
      footer.append(element("span", (page * pageSize + 1) + "–" + Math.min((page + 1) * pageSize, selected.length) +
        " of " + selected.length + " results"), previous, next);
      section.append(footer);
    }
    filter.addEventListener("change", () => showResults(0));
    showResults(0);
  }

  function researchCard(method) {
    const box = element("section", undefined, "research-card");
    box.append(element("h3", "How the method is documented"));
    const diagram = element("div", undefined, "research-flow");
    for (const step of method.diagram) {
      if (diagram.children.length) diagram.append(element("span", "→"));
      diagram.append(element("strong", step));
    }
    box.append(diagram,element("p", method.limits), sourceLinks(method.references));
    if (method.studies?.length) {
      const reading = element("details", undefined, "source-builds study-list");
      reading.append(element("summary", "Related papers · " + method.studies.length),
        element("p", "These reading notes group related publications and preprints. They add no observations to the historical results."));
      for (const study of method.studies) {
        const row = element("div", undefined, "source-build");
        row.append(element("strong", study.title), element("small", study.kind), element("span", study.note),
          sourceLinks(study.records.map(url => [new URL(url).hostname, url])));
        reading.append(row);
      }
      box.append(reading);
    }
    const steps = extensionViews.models?.[method.id];
    if (steps) {
      const exercise = element("details",undefined,"evidence-model");
      exercise.append(element("summary","Try an evidence check · illustrative model"),
        element("p","Choose observations for one synthetic case. This checklist tests whether the observations support the described result. It runs no protocol and leaves the historical record unchanged."));
      const output = element("output");
      const choices = steps.map(text => {
        const name = element("label",text);
        const select = element("select");
        optionList(select,[["","Unknown"],["yes","Observed"],["no","Absent"]]);
        name.append(select);
        exercise.append(name);
        return select;
      });
      let requestId=0;
      const compute = async () => {
        const revision=++requestId;
        try {
          const state=await api("/api/models",{method:method.id,states:choices.map(c=>c.value)});
          if(revision===requestId) {
            output.textContent=state.outcome;
            output.title=state.model+" "+state.version+" · "+state.scope;
          }
        } catch(e) { if(revision===requestId) output.textContent=e.message; }
      };
      for (const c of choices) c.onchange = compute;
      compute();
      exercise.append(output);
      box.append(exercise);
    }
    const sample=extensionViews.examples?.[method.id];
    if (sample) {
      const timeline=element("details",undefined,"source-builds");
      timeline.append(element("summary","Synthetic delivery timeline · "+sample.results.length+" cases"),
        element("p","Example durations are illustrative. This model checks delivery order and a deadline. It does not measure a provider."));
      sample.results.forEach((result,index)=>{
        const card=element("div",undefined,"source-build");
        const inputs=sample.inputs.cases[index];
        card.append(element("strong","Case "+(index+1)+" · "+result.outcome+" · "+inputs.deadline_ms+" ms deadline"));
        for (const e of result.events) card.append(element("span",e.time_ms+" ms · "+e.stage+" · "+e.state));
        timeline.append(card);
      });
      box.append(timeline);
    }
    const projects = data.projects.filter(p => p.methods.includes(method.id));
    if (projects.length) {
      const list = element("details",undefined,"source-builds");
      list.append(element("summary",projects.length + " pinned source " + (projects.length === 1 ? "project" : "projects")));
      list.append(element("p","These are source associations. A panel and its engine require separate compatibility checks."));
      for (const p of projects) {
        const row = element("div",undefined,"source-build");
        const link = element("a",p.project + " ↗");
        link.href = "https://github.com/" + p.project + "/tree/" + p.revision;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        row.append(link,element("small",[p.role, p.language, p.license || "License unknown",p.archived && "Archived"].filter(Boolean).join(" · ")),
          element("span",[p.revision.slice(0,10),p.check,p.status].join(" · ")));
        for(const dependency of p.dependencies || []) {
          row.append(element("span","Declared dependency · "+dependency.module+" "+dependency.version));
        }
        list.append(row);
      }
      box.append(list);
    }
    return box;
  }

  let extensionViews = {};
  const levels = {network: "Network comparison", timing: "Offline timing model",
    checklist: "Evidence checklist only", reference: "Documentation only"};
  function coverage(id) {
    if (extensionViews.comparisons?.[id]) return "network";
    if (extensionViews.examples?.[id]) return "timing";
    if (extensionViews.models?.[id]) return "checklist";
    return "reference";
  }
  function sourceBrowser() {
    const section = field("library");
    const results = field("leads");
    const search = field("lead-query");
    const category = field("lead-filter");
    const stats = field("lead-stats");
    let ticket=0, timer;
    async function showPage(offset) {
      const version=++ticket;
      try {
        const args = new URLSearchParams({q:search.value,kind:category.value,offset});
        const resp = await api("/api/review-index?" + args);
        if (version !== ticket) return;
        const blocked = resp.searches.filter(s=>s.status!=="200").map(s=>s.source+" ("+s.status+")");
        stats.textContent = number(resp.unique)+" indexed records · "+resp.studies+" paper groups linked · "+
          resp.audited+" Go projects screened · "+resp.dependencies+" with a matching engine dependency. Review in progress."+
          (blocked.length ? " Search gaps include "+blocked.join(", ")+"." : "");
        results.replaceChildren();
        const head = element("div",undefined,"access-pager");
        const prev = button("Previous",()=>showPage(offset-12),"text-action");
        const next = button("Next",()=>showPage(offset+12),"text-action");
        prev.disabled = offset === 0;
        next.disabled = offset+12 >= resp.total;
        head.append(element("strong",resp.total ? (offset+1)+"–"+(offset+resp.items.length)+" of "+number(resp.total) : "No results"),prev,next);
        results.append(head);
        for (const row of resp.items) {
          const item = element("details",undefined,"lead-entry");
          const title = element("summary");
          title.append(element("span",row.title),element("small",[row.status,row.year,row.archived && "Archived"].filter(Boolean).join(" · ")));
          const queries = row.searches.map(i=>resp.searches[i]);
          item.append(title,element("p",queries.map(s=>s.source+" · "+(s.seed || s.query)+" · page "+(s.page||1)).join(" / ") || "From the curated project registry"),
            sourceLinks([["Original record",row.url]]));
          if (row.study) {
            const links = element("div", undefined, "access-links");
            for (const id of row.study.methods) {
              const method = data.methods.find(m => m.id === id);
              const link = element("a", method.name);
              link.href = "#access/" + id;
              link.onclick = () => { section.open = false; };
              links.append(link);
            }
            item.append(element("strong", row.study.kind), element("p", row.study.note), links);
          }
          if (row.module_check) {
            const audit=row.module_check;
            const label=element("p",audit.assessment+" · "+(audit.revision || "Unknown").slice(0,10));
            item.append(label);
            if(audit.dependencies) {
              for(const d of audit.dependencies) item.append(element("p",d.module+" · "+d.version+(d.indirect?" · indirect":"")));
              item.append(sourceLinks([["Pinned manifest",row.url+"/blob/"+audit.revision+"/go.mod"]]),
                element("p","A declared dependency alone cannot verify the running engine or a successful connection."));
            }
          }
          results.append(item);
        }
      } catch (reason) { stats.textContent=reason.message; }
    }
    section.ontoggle=()=>{ if(section.open) showPage(0); };
    search.oninput=()=>{clearTimeout(timer); timer=setTimeout(()=>showPage(0),160);};
    category.onchange=()=>showPage(0);
    field("library-count").textContent=data.methods.length+" methods · "+data.projects.length+" pinned projects";
  }

  function drawDetail(item) {
    const {method, rows, status} = item;
    const header = element("header", undefined, "access-heading");
    const title = element("div");
    title.append(element("h2", method.name), resultBadge(status));
    header.append(label("eyebrow", method.family + " · " + method.id.padStart(2, "0")), title,
      element("p", method.concept));
    const installed = extensionViews.comparisons?.[method.id];
    if (installed) {
      const link = element("a", "Compare " + method.name + " in the isolated lab");
      link.href = "#tunnels";
      header.append(link, element("p", "Installed engine · " + installed.engine + " " + installed.build));
    } else {
      header.append(element("p", "Lab coverage · " + levels[coverage(method.id)]));
    }
    const grades = new Set(rows.map(row => row.evidence));
    if (grades.size > 1) {
      const split = element("div", undefined, "access-grades");
      for (const grade of grades) {
        const group = element("span", grade);
        group.append(resultBadge(summarize(rows.filter(row => row.evidence === grade))));
        split.append(group);
      }
      header.append(split);
    }
    if (grades.has("Reported")) header.append(
      element("p", "Reported outcomes have no independent verification.", "access-caution"));
    if (rows.some(row => (field("from").value && row.start < field("from").value) ||
        (field("through").value && row.end > field("through").value))) header.append(
      element("p", "Some observations overlap your dates. Each covers its full published period.", "access-caution"));
    const measured = rows.filter(r => r.total);
    if (measured.length) {
      const total = measured.reduce((n, r) => n + r.total, 0);
      const yes = measured.reduce((n, r) => n + r.yes, 0);
      const stats = element("div", undefined, "access-stats");
      const strip = element("div");
      const bar = element("meter");
      bar.min = 0;
      bar.max = total;
      bar.value = yes;
      bar.setAttribute("aria-label", "Positive records in OONI samples");
      strip.append(label("positive", number(yes) + " worked"), label("negative", number(total - yes) + " failed"),
        label("denominator", number(total) + " OONI records"));
      stats.append(strip, bar, element("p", method.criterion + "."));
      header.append(stats);
    }
    const records = element("section", undefined, "access-records");
    drawRows(records, item);
    const context = element("details", undefined, "access-review");
    context.append(element("summary", "Full review and sources · all periods"),
      element("p", "Evidence of successful use · " + method.grade),
      element("p", method.scope), element("p", method.note), element("p", method.limits));
    const links = [...method.sources];
    if (method.test) links.push(method.id === "9" ? data.sources.web : data.sources.ooni);
    if (method.results.some(r => r.sources?.some(([, url]) => url === data.sources.tor[1]))) links.push(data.sources.tor);
    if (+method.id <= 54) links.push(["Original review", "/research/iran-results.md"], ["Measurement notes", "/research/iran-samples.md"]);
    context.append(sourceLinks(links));
    field("detail").replaceChildren(header, researchCard(method), records, context);
  }

  function updateAddress() {
    if (location.hash.split("/")[0] !== "#access") return;
    const params = new URLSearchParams();
    for (const key of fields) if (field(key).value) params.set(key, field(key).value);
    if (outcome) params.set("outcome", outcome);
    const suffix = params.size ? "?" + params.toString() : "";
    history.replaceState(null, "", "#access/" + methodId + suffix);
  }

  function selectMethod(items, id) {
    methodId = id;
    field("picker").value = id;
    for (const row of field("list").children) row.setAttribute("aria-pressed", row.dataset.method === id);
    drawDetail(items.find(item => item.method.id === id));
    updateAddress();
  }

  function drawList(items, invalid) {
    const list = field("list");
    const picker = field("picker");
    field("count").textContent = items.length + " of " + data.methods.length;
    picker.disabled = !items.length;
    optionList(picker, items.map(item => [item.method.id, item.method.name + " · " + outcomes[item.status]]));
    picker.onchange = () => selectMethod(items, picker.value);
    list.replaceChildren();
    if (!items.length) {
      const empty = element("div", undefined, "access-empty");
      empty.append(element("h2", invalid ? "Check the date range" : "No matching evidence"),
        element("p", invalid ? "Choose an end date on or after the start date." :
          "No records match these filters. Missing evidence does not establish a failure."),
        button("Clear all filters", reset, "text-action"));
      field("detail").replaceChildren(empty);
      updateAddress();
      return;
    }
    for (const item of items) {
      const {method, rows, status} = item;
      const row = button("", () => selectMethod(items, method.id), "access-item");
      row.dataset.method = method.id;
      const name = element("span");
      const grades = [...new Set(rows.map(r => r.evidence))];
      name.append(element("strong", method.name), element("small", grades.join(" · ") || "No observations"));
      row.append(label("index", method.id.padStart(2, "0")), name, resultBadge(status));
      list.append(row);
    }
    selectMethod(items, items.some(item => item.method.id === methodId) ? methodId : items[0].method.id);
    const selected = list.querySelector('[aria-pressed="true"]');
    if (selected.offsetTop < list.scrollTop || selected.offsetTop + selected.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = Math.max(0, selected.offsetTop - 60);
    }
  }

  function render() {
    const filters = Object.fromEntries(fields.map(key => [key, field(key).value]));
    field("day").value = filters.from === filters.through ? filters.from : "";
    if (field("day").selectedIndex === -1) field("day").selectedIndex = 0;
    const query = filters.search.trim().toLowerCase();
    const invalid = filters.from && filters.through && filters.from > filters.through;
    const items = [];
    for (const method of data.methods) {
      if (invalid || (filters.family && method.family !== filters.family)) continue;
      if (filters.coverage && coverage(method.id) !== filters.coverage) continue;
      if (query && ![method.name,...method.aliases,...method.projects].some(x => x.toLowerCase().includes(query))
          && Number(query) !== Number(method.id)) continue;
      const rows = filterResults(method, filters);
      const unknown = !method.results.length && !filters.from && !filters.through && !filters.condition &&
        (!filters.evidence || filters.evidence === "Unverified") && (!filters.provider || filters.provider === "all" ||
          (method.id === "53" && filters.provider === "local"));
      if (rows.length || unknown) items.push({method, rows, status: summarize(rows) || "unverified"});
    }
    for (const control of field("outcomes").children) {
      const key = control.dataset.outcome;
      const n = key ? items.filter(item => item.status === key).length : items.length;
      control.lastChild.textContent = n;
      control.setAttribute("aria-pressed", outcome === key);
    }
    drawList(items.filter(item => !outcome || item.status === outcome), invalid);
  }

  function reset() {
    for (const name of fields) field(name).value = "";
    outcome = "";
    render();
  }

  function setup() {
    providerOptions();
    sourceBrowser();
    const coverageOptions = [["", "All lab coverage"]];
    for (const [level, name] of Object.entries(levels)) {
      const count = data.methods.filter(m => coverage(m.id) === level).length;
      if (count) coverageOptions.push([level, name + " · " + count]);
    }
    optionList(field("coverage"), coverageOptions);
    const families = [...new Set(data.methods.map(m => m.family))];
    optionList(field("family"), [["", "All method families"], ...families.map(f => [f, f])]);
    optionList(field("condition"), [["", "All conditions"], ...Object.entries(data.conditions)]);
    const days = new Set(data.methods.flatMap(m => m.results.filter(r => r.start && r.start === r.end).map(r => r.start)));
    optionList(field("day"), [["", "Jump to a sample day"], ["reset", "Clear dates"],
      ...[...days].sort().reverse().map(d => [d, day(d)])]);
    field("day").addEventListener("change", () => {
      if (!field("day").value) return;
      field("from").value = field("through").value = field("day").value === "reset" ? "" : field("day").value;
      render();
    });
    for (const [key, name] of Object.entries(outcomes)) {
      const control = button(name, () => { outcome = key; render(); }, "access-outcome " + key);
      control.dataset.outcome = key;
      control.append(element("span"));
      field("outcomes").append(control);
    }
    for (const name of fields) field(name).addEventListener("input", render);
    field("reset").addEventListener("click", reset);
    field("status").hidden = true;
    field("controls").hidden = field("browser").hidden = false;
  }

  async function show(key) {
    try {
      if (!loading) loading = Promise.all([api("/api/access-methods"),api("/api/extensions").catch(()=>({}))])
        .then(([value,views]) => { data = value; extensionViews=views; setup(); });
      await loading;
      const [id, search] = key.split("?", 2);
      const params = new URLSearchParams(search);
      methodId = id || "3";
      outcome = params.get("outcome") || "";
      if (!Object.hasOwn(outcomes, outcome)) outcome = "";
      for (const name of fields) field(name).value = params.get(name) || "";
      render();
    } catch (error) {
      loading = null;
      field("status").hidden = false;
      field("status").replaceChildren(element("span", "Could not load access evidence. " + error.message + " "),
        button("Retry", () => show(key), "text-action"));
    }
  }

  return {init(context) { ({$, api, element, button, optionList} = context); }, show};
})();
