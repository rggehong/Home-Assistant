(() => {
  "use strict";
  const pages=window.AdminPages;
  const dt=t=>t&&Number.isFinite(Date.parse(t))?new Date(t).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false}):"—";
  const clean=s=>String(s??"—").replace(/(?:https?|rtsp):\/\/\S+|(?:\d{1,3}\.){3}\d{1,3}/gi,"[已隐藏]");
  function status(ctx,key){
    const type={
      ok:["已执行","green"],success:["成功","green"],completed:["已完成","green"],executed:["已执行","green"],
      confirmed:["已确认","green"],unconfirmed:["未确认","amber"],running:["运行中","blue"],pending:["等待中","blue"],
      error:["异常","red"],failed:["失败","red"],skipped:["已跳过"],exited:["已退出","blue"],cancelled:["已取消"],
      waiting_delay:["等待延时","amber"],warning:["预警","amber"],active:["活跃","green"],partial_success:["部分成功","amber"],offline:["设备离线","amber"],timeout:["超时","red"]
    };
    return ctx.badge(...(Object.hasOwn(type,key)?type[key]:["未记录"]));
  }
  const facts=(ctx,values)=>`<div class="pc-facts">${values.map(([k,v])=>`<div class="pc-box"><span class="pc-muted">${k}</span><strong>${ctx.esc(v??"—")}</strong></div>`).join("")}</div>`;
  function grid(ctx,title,headers,rows,options={}){
    const {esc:e,root}=ctx;
    root.innerHTML=`<div class="pc-stack">${options.before||""}<section class="pc-box pc-stack">
      <div class="pc-toolbar"><h2>${title}</h2><input aria-label="搜索" placeholder="搜索名称或内容" type="search">
        <select aria-label="筛选"><option value="">全部${options.filter||"状态"}</option>
        ${[...new Set(rows.map(x=>x.tag).filter(Boolean))].map(k=>`<option>${e(k)}</option>`).join("")}</select>${options.actions||""}
        <button class="pc-btn" data-clear>重置</button></div>
      <div class="pc-scroll"><table><thead><tr>${headers.map(x=>`<th>${x}</th>`).join("")}</tr></thead><tbody></tbody></table></div>
      <div class="pc-toolbar" data-pagination></div></section></div>`;
    const $=s=>root.querySelector(s);
    let page=1;
    function draw(){
      const key=$("input").value.trim().toLowerCase(),tag=$("select").value;
      const filtered=rows.filter(x=>(!tag||tag===x.tag)&&(!options.match||options.match(x,$))&&
        [x.search,...x.cells].join(" ").replace(/<[^>]*>/g,"").toLowerCase().includes(key));
      const size=10,pages=Math.max(1,Math.ceil(filtered.length/size));
      const visible=filtered.slice((page-1)*size,page*size);
      $("tbody").innerHTML=visible.map(x=>`<tr>${x.cells.map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")||
        `<tr><td colspan="${headers.length}"><div class="pc-empty">${rows.length?"无匹配记录":options.empty||"暂无记录"}</div></td></tr>`;
      const bar=$("[data-pagination]");
      const samples=filtered.map(x=>x.elapsed).filter(Number.isFinite);
      const metric=samples.length?" · 平均耗时 "+Math.round(samples.reduce((n,x)=>n+x,0)/samples.length)+" ms（"+samples.length+" 条有记录）":"";
      bar.innerHTML=`<span class="pc-push pc-muted">共 ${filtered.length} 条${metric}</span><button class="pc-btn" ${page===1?"disabled":""}>上一页</button>
        ${page} / ${pages}<button class="pc-btn" ${page>=pages?"disabled":""}>下一页</button>`;
      bar.querySelector("button").onclick=()=>{page--;draw()};
      bar.lastElementChild.onclick=()=>{page++;draw()};
    }
    const reset=()=>{page=1;draw()};
    $("input").oninput=reset;
    root.querySelectorAll("select").forEach(el=>el.onchange=reset);
    $("[data-clear]").onclick=()=>{$("input").value="";root.querySelectorAll("select").forEach(el=>el.selectedIndex=0);reset()};
    draw();
    return draw;
  }
  function elapsed(r){
    if(!r)return null;
    const value=r.duration_ms??(Date.parse(r.finished_at)-Date.parse(r.started_at||r.executed_at));
    return Number.isFinite(value)&&value>=0?value:null;
  }
  const duration=r=>elapsed(r)==null?"未记录":elapsed(r)+" ms";
  const outcome=r=>r?`已处理 ${r.ok_count} · 跳过 ${r.skipped_count} · 失败 ${r.failed_count}`:"未执行";
  pages.scenes=async ctx=>{
    const {root,esc:e,get,send,confirm,toast}=ctx;
    const all=await get("/api/scenes");
    const rulesAllowed=ctx.can("automation.manage"),timersAllowed=ctx.can("timer.manage");
    const selected=ctx.query.get("device");
    const scenes=selected?all.filter(s=>s.device_ids?.includes(selected)):all;
    const targets=s=>[...new Set((s.last_run?.results||[]).map(x=>x.target).filter(Boolean))];
    const sceneRow=(s,i)=>({
      tag:s.last_run?s.last_run.failed_count?"有失败":"有记录":"未执行",
      targets:targets(s),search:targets(s).join(" "),elapsed:elapsed(s.last_run),
      cells:[`<strong>${e(s.name)}</strong>`,e(s.description),dt(s.last_run?.executed_at),e(outcome(s.last_run)),duration(s.last_run),
        `<div class="pc-toolbar" data-scene="${i}"><button>详情</button>${rulesAllowed||timersAllowed?"<button>关联</button>":""}${ctx.can("device.control")?"<button>执行</button>":""}</div>`]
    });
    function render(){
      const options=[...new Set(scenes.flatMap(targets))];
      grid(ctx,"内置场景",["场景名称","联动说明","上次执行","最近结果","耗时","操作"],scenes.map(sceneRow),{
        actions:'<select aria-label="最近动作目标" id="targetFilter"><option value="">全部最近动作目标</option>'+options.map(x=>"<option>"+e(clean(x))+"</option>").join("")+"</select>",
        match:(r,$)=>!$("#targetFilter").selectedIndex||r.targets.includes(options[$("#targetFilter").selectedIndex-1]),
        before:facts(ctx,[["内置方案",scenes.length],["有执行记录",scenes.filter(s=>s.last_run).length],["上次包含失败",scenes.filter(s=>s.last_run?.failed_count).length]])});
    }
    render();
    async function relations(s){
      const [rules,timers]=await Promise.all([rulesAllowed?get("/api/automations"):[],timersAllowed?get("/api/timers"):[]]);
      if(!ctx.current())return;
      const refs=items=>items.filter(x=>window.pcPlanner.references(x,"scene_id",s.id));
      const link=(x,key,id)=>`<a class="pc-link" href="/admin/${key}/${encodeURIComponent(id)}">${e(x.name)} · ${x.enabled?"已启用":"已停用"}</a>`;
      ctx.panel("关联 · "+s.name,`<div class="pc-stack"><h3>最近一次动作目标</h3><p>${e(clean(targets(s).join("、")||"无执行记录"))}</p>
        <h3>授权范围内引用此场景的规则与任务</h3>${refs(rules).map(x=>link(x,"rules",x.automation_id)).join("")+refs(timers).map(x=>link(x,x.workflow_nodes?.length?"workflows":"schedules",x.id)).join("")||"无直接引用"}</div>`);
    }
    function details(s){
      const r=s.last_run;
      ctx.panel(s.name,`<div class="pc-stack"><p>${e(s.description)}</p><p class="pc-muted">${e(s.note)}</p>
        <h3>最近一次 · ${dt(r?.executed_at)}</h3><p>${e(outcome(r))} · 耗时 ${duration(r)}</p>
        <small class="pc-muted">下方按返回顺序列出动作；处理完成不代表每台设备均已回读确认。</small>
        ${(r?.results||[]).map(x=>`<div class="pc-box"><div class="pc-toolbar"><strong class="pc-push">${e(x.target)} · ${e(x.action)}</strong>${status(ctx,x.status)}</div><p>${e(clean(x.detail))}</p></div>`).join("")}</div>`,{wide:true});
    }
    root.onclick=async ev=>{
      const b=ev.target.closest("[data-scene] button");if(!b)return;
      const s=scenes[b.parentNode.dataset.scene];
      if(b.textContent==="详情")return details(s);
      if(b.textContent==="关联"){
        b.disabled=true;
        try{await relations(s)}catch(err){toast(err.message,true)}finally{b.disabled=false}
        return;
      }
      if(b.textContent!=="执行"||!ctx.can("device.control")||!await confirm(s.confirm||"执行该场景？"))return;
      b.disabled=true;
      toast("正在提交场景，请等待执行结果");
      try{
        const record=await send("/api/scenes/"+encodeURIComponent(s.id)+"/run");
        if(!ctx.current())return;
        s.last_run=record;
        render();
        details(s);
      }catch(err){toast(err.message,true)}
      finally{b.disabled=false}
    };
  };
  pages.executions=async ctx=>{
    const {get,esc:e}=ctx;
    const [rules,timers,scenes]=await Promise.all([get("/api/automations/activity"),get("/api/timers/runs?limit=200"),ctx.can("scene.run")?get("/api/scenes"):[]]);
    const rows=[];
    function add(tag,name,r,detail){
      rows.push({tag,time:Date.parse(r.started_at||r.executed_at),elapsed:elapsed(r),state:r.status,cells:[tag,e(name),dt(r.started_at||r.executed_at),
        duration(r),status(ctx,r.status),e(clean(detail))]});
    }
    for(const r of rules.recent)add("自动化",r.name,r,"按执行批次统计");
    for(const r of timers)add("定时任务",r.timer_name,r,r.error||(r.confirmed?"已确认":"未提供确认"));
    for(const s of scenes)if(s.last_run)add("场景",s.name,{...s.last_run,status:s.last_run.failed_count?"failed":s.last_run.ok_count?"ok":"skipped"},outcome(s.last_run));
    grid(ctx,"最近执行",["来源","名称","执行时间","耗时","状态","说明"],rows.sort((a,b)=>b.time-a.time),{
      filter:"来源",actions:'<select aria-label="执行状态" id="executionState"><option value="">全部状态</option><option value="failed">失败</option><option value="partial_success">部分成功</option><option value="skipped">跳过</option><option value="waiting_delay">延时中</option><option value="done">完成</option></select>',
      match:(r,$)=>{const s=$("#executionState").value;return !s||s===r.state||s==="done"&&["ok","success","completed"].includes(r.state)},
      before:'<div class="pc-muted">最近 12 条自动化、200 条定时任务'+(ctx.can("scene.run")?"和每个内置场景的最后一次结果":"")+'。</div>'});
  };
  window.AdminGrid={grid,facts,status,clean,dt,elapsed,duration};
})();
