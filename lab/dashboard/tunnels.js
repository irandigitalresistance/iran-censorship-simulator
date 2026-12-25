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

  let previewTimer, previewKey="", previewId=0, historyOffset=0, panels=[];
  function settings() {
    const paths = Array.from($("tunnel-paths").querySelectorAll(":checked"), c => c.value);
    const tunnel = {client:$("tunnel-client").value, condition:$("tunnel-condition").value,
      trials:Number($("tunnel-trials").value),paths};
    const parallel = $("tunnel-parallel").value;
    if (parallel) tunnel.parallel = Number(parallel);
    return {seconds:Number($("tunnel-seconds").value),tunnel};
  }

  function estimate() {
    const config = settings();
    const signature = JSON.stringify([config,topology.version]);
    if (previewKey === signature) return;
    previewKey = signature;
    const seq = ++previewId;
    const stages = config.tunnel.condition === "all" ? 6 + topology.tunnels.length : 3;
    $("tunnel-duration").textContent = stages + " stages · " + (config.seconds * stages) + " s minimum per group";
    clearTimeout(previewTimer);
    $("tunnel-estimate").textContent = "Checking capacity…";
    previewTimer = setTimeout(async () => {
      try {
        const view = await ctx.api("/api/comparisons/preview",config);
        if (seq!==previewId) return;
        const mib = bytes=>Math.ceil(bytes/1048576)+" MiB";
        $("tunnel-estimate").textContent = view.planned+" checks · "+view.batches+" batch"+(view.batches===1?"":"es")+
          " · up to "+view.estimated_seconds+" s planned · ~"+mib(view.estimated_bytes)+" recording · "+
          view.capacity.memory_mib+" MiB allocated / "+view.capacity.cpu_cores+" CPUs"+
          (view.estimated_bytes>view.free_bytes ? " · Storage may pause this comparison" : "");
      } catch(reason) {
        if(seq===previewId) $("tunnel-estimate").textContent=reason.message;
      }
    },180);
  }

  function init(context) {
    ctx = context;
    ({$, topology} = ctx);
    ctx.optionList($("tunnel-condition"), [
      ["all", "All conditions"], ["dns", "False DNS answer"], ["direct", "Block destination address"],
      ["relay", "Block relay address"], ...(topology.tunnels || []).map(p => [p.id, "Drop TCP " + p.port + " · " + p.label]),
      ["shutdown", "Withdraw outside routes"],
    ]);
    for (const [i,path] of topology.tunnels.entries()) {
      const label=ctx.element("label");
      const check=ctx.element("input");
      check.type="checkbox";
      check.checked=true;
      check.value=path.id;
      check.onchange=estimate;
      label.append(check,document.createTextNode(path.label));
      $("tunnel-paths").append(label);
      $("tunnel-parallel").add(new Option(String(i+1),String(i+1)));
    }
    $("tunnel-trials").oninput=$("tunnel-parallel").onchange=estimate;
    $("tunnel-resume").onclick=async () => {
      try {
        const state=await ctx.command("/api/comparisons/resume",{run:selected},{report:false});
        ctx.navigate("tunnels",{key:state.run});
      } catch(reason) {error(reason.message);}
    };
    for(const [id,delta] of [["older",30],["newer",-30]]) $("tunnel-"+id).onclick=()=>{
      historyOffset=Math.max(0,historyOffset+delta);
      selected=listKey=viewKey="";
      ctx.navigate("tunnels");
    };
    ctx.api("/api/extensions").then(v=>{panels=v.panels; lastRender=viewKey="";}).catch(()=>{});
    $("tunnel-seconds").oninput = estimate;
    $("tunnel-condition").onchange = estimate;
    $("tunnel-client").onchange = () => {
      $("ssh-node").value = $("tunnel-client").value;
      ssh();
      estimate();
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
        await ctx.command("/api/action", {action: "stop", run: ctx.getStatus().state.run, revision: ctx.getStatus().state.revision});
      } else {
        historyOffset=0;
        const state = await ctx.command("/api/runs", settings());
        if (state && ctx.activePage() === "tunnels") ctx.navigate("tunnels", {key: state.run});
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
    for (const id of ["tunnel-client", "tunnel-condition", "tunnel-seconds", "tunnel-trials", "tunnel-parallel", "tunnel-paths"]) $(id).disabled = running || pending;
    if (running) {
      $("tunnel-client").value = state.tunnel.client;
      $("tunnel-condition").value = state.tunnel.condition;
      $("tunnel-seconds").value = state.seconds;
      const selection = state.comparison?.definition.tunnel || state.tunnel;
      $("tunnel-trials").value = selection.trials || 1;
      $("tunnel-parallel").value = selection.parallel || "";
      for (const box of $("tunnel-paths").querySelectorAll("input")) {
        box.checked = !selection.paths || selection.paths.includes(box.value);
      }
    }
    estimate();
  }

  async function refresh(info) {
    const current=revision;
    roster(info);
    syncControls(info);
    const list=[info.state.run || "idle",info.last_run,historyOffset].join("/");
    if (list!==listKey) {
      const page=await ctx.api("/api/comparisons?offset="+historyOffset);
      if (current!==revision) return;
      recordings=page.items;
      listKey=list;
      viewKey="";
      $("tunnel-older").disabled=!page.more;
      $("tunnel-newer").disabled=historyOffset===0;
      $("tunnel-older").hidden=$("tunnel-newer").hidden=!page.more && !historyOffset;
      if (selected && !recordings.some(r=>r.id===selected)) {
        const deep=await ctx.api("/api/runs/"+selected+"/comparison").catch(()=>null);
        if (current!==revision) return;
        if (deep) recordings.unshift(deep.record);
      }
      if (!recordings.some(r=>r.id===selected)) selected=recordings[0]?.id || "";
      ctx.optionList($("tunnel-record"),recordings.map(run=>{
        const date=new Date(run.start_ms).toLocaleString();
        const c=run.config.comparison;
        return [run.id,date+" · "+run.config.tunnel.client+(c?" · Batch "+(c.index+1)+"/"+c.count:"")+" · "+run.status];
      }),selected);
      $("tunnel-record").hidden=!recordings.length;
    }
    const record=recordings.find(r=>r.id===selected);
    const live=!!record && record.id===info.state.run;
    if (!live && viewKey===(selected||"empty")) return;
    const result=record ? await ctx.api("/api/runs/"+record.id+"/comparison") : null;
    if(current!==revision) return;
    viewKey=selected||"empty";
    const summary=result?.summary;
    const signature=[viewKey,result?.record.status,summary?.valid,summary?.excluded,
      summary?.runs.length,live && info.state.step_id,info.state.run||"",info.comparison_notice].join("/");
    if(signature===lastRender) return;
    lastRender=signature;
    render(result?.record,summary,live?info.state:null);
    const group=record?.config.comparison;
    const done=new Set(summary?.runs.filter(r=>r.status==="complete").map(r=>r.index));
    $("tunnel-resume").hidden=!group || !!info.state.run || done.size>=group.count;
    $("tunnel-notice").textContent=info.comparison_notice || "";
    const meta=$("tunnel-batch");
    meta.replaceChildren();
    if(group) {
      meta.append(ctx.element("span",group.engine.engine+" "+group.engine.build+" · Batch "+(group.index+1)+
        " of "+group.count+" · "+done.size+" complete · "+record.config.tunnel.trials+" trials per cell"));
      if(summary.runs.length>1) {
        const history=ctx.element("details");
        history.append(ctx.element("summary","Batch recordings and attempts"));
        for(const attempt of summary.runs) {
          const link=ctx.element("a","Batch "+(attempt.index+1)+" · "+attempt.status+" · "+attempt.id);
          link.href="#tunnels/"+attempt.id;
          history.append(link);
        }
        const totals=ctx.element("p","Expand to see the combined experimental results.");
        history.querySelector("summary").after(totals);
        history.ontoggle=async ()=>{
          if (!history.open) return;
          try {
            const series=await ctx.api("/api/runs/"+record.id+"/series");
            totals.textContent=series.passed+" passed · "+series.failed+" failed · "+series.excluded+" excluded · "+
              series.missing+" missing across "+series.planned+" experimental trials. Direct and baseline or recovery checks are counted in individual recordings.";
          } catch(e) { totals.textContent=e.message; }
        };
        meta.append(history);
      }
    }
    const holder=$("tunnel-panels");
    holder.replaceChildren();
    if(record && !live) for(const panel of panels) {
      const frame=ctx.element("iframe");
      frame.title=panel.title;
      frame.setAttribute("sandbox","allow-scripts");
      frame.src="/api/runs/"+record.id+"/panels/"+panel.id;
      holder.append(ctx.element("h3",panel.title+" · successful trials"),frame);
    }
  }

  async function openCell(record,step,path,client,count) {
    const id=record.id;
    let after=0;
    const rows=[];
    while(true) {
      const page=await ctx.api("/api/runs/"+id+"/events?kind=tunnel&step_id="+encodeURIComponent(step.id)+"&limit=400&after="+after);
      if(id!==selected) return;
      rows.push(...page.filter(c=>c.path===path.id));
      if(page.length<400)break;
      after=page[page.length-1].id;
    }
    const box=$("tunnel-attempts");
    box.replaceChildren();
    if(!rows.length) return;
    if(count===1 && rows.length===1) {
      ctx.openTrace(id,{...rows[0],step_label:step.label,client_label:client});
      return;
    }
    box.append(ctx.element("strong",step.label+" · "+path.label),ctx.element("p","Open a trial to inspect its packet trace."));
    for (const c of rows) {
      const ok=c.outcome==="ok", excluded=c.end_revision!==c.revision;
      const title="Trial "+(c.repetition||1)+" · "+(excluded?"Excluded":ok?"Passed":ctx.clean(c.outcome))+" · "+c.elapsed_ms.toFixed(1)+" ms";
      const b=ctx.button(title,()=>ctx.openTrace(id,{...c,step_label:step.label,client_label:client}),
        "trial-button "+(excluded?"overlap":ok?"passed":"failed"));
      box.append(b);
    }
    box.scrollIntoView({block:"nearest"});
  }

  function result(record,step,path,cell,client) {
    if(!cell) return ctx.element("span","Prior attempt","tunnel-missing");
    const measured=cell.passed+cell.failed, total=measured+cell.excluded+cell.missing;
    if(!measured && !cell.excluded) return ctx.element("span",record.status==="active"?"Waiting":"No check","tunnel-missing");
    const tone=cell.outcome==="unmeasured"?"overlap":cell.outcome;
    const label={passed:"Passed",failed:"Failed",mixed:"Mixed",overlap:"Excluded"}[tone];
    const node=ctx.button(label,()=>openCell(record,step,path,client,total).catch(e=>error(e.message)),"tunnel-check "+tone);
    const detail=(measured?cell.passed+"/"+measured:"")+(cell.excluded?" · "+cell.excluded+" excluded":"")+
      (cell.missing?" · "+cell.missing+(record.status==="active"?" pending":" missing"):"");
    node.append(ctx.element("small",detail));
    node.title=step.label+" · "+path.label+" · "+(cell.rate===null?"No valid trials":(100*cell.rate).toFixed(1)+"% passed")+" · View trials";
    node.setAttribute("aria-label",node.title);
    return node;
  }

  function render(record, summary, state) {
    const config = record?.config;
    const network = config?.topology || topology;
    const paths = [{id: "direct", label: "Direct HTTP", port: 80}, ...network.tunnels.filter(p=>!config?.tunnel.paths || config.tunnel.paths.includes(p.id))];
    const client = config ? ctx.clientLabel(network.clients.find(c => c.name === config.tunnel.client), network) : "";
    const counts=summary||{};
    $("tunnel-attempts").replaceChildren();
    $("tunnel-subtitle").textContent = record ? [client, counts.passed + " passed", (counts.valid-counts.passed)+" failed",
      (counts.excluded+counts.missing)+" unmeasured",record.status,...counts.warnings].join(" · ") :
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
        const check = summary?.cells.find(item => item.step_id === step.id && item.path === path.id);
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
