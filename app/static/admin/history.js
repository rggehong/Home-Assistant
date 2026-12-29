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
      waiting_delay:["等待延时","amber"],warning:["预警","amber"],active:["活跃","green"]
    };
    return ctx.badge(...(Object.hasOwn(type,key)?type[key]:["未记录"]));
  }
  const facts=(ctx,values)=>`<div class="pc-facts">${values.map(([k,v])=>`<div class="pc-box"><span class="pc-muted">${k}</span><strong>${ctx.esc(v??"—")}</strong></div>`).join("")}</div>`;
  function grid(ctx,title,headers,rows,options={}){
    const {esc:e,root}=ctx;
    root.innerHTML=`<div class="pc-stack">${options.before||""}<section class="pc-box pc-stack">
      <div class="pc-toolbar"><h2>${title}</h2><input aria-label="搜索" placeholder="搜索名称或内容" type="search">
        <select aria-label="筛选"><option value="">全部${options.filter||"状态"}</option>
        ${[...new Set(rows.map(x=>x.tag).filter(Boolean))].map(k=>`<option>${e(k)}</option>`).join("")}</select>${options.actions||""}</div>
      <div class="pc-scroll"><table><thead><tr>${headers.map(x=>`<th>${x}</th>`).join("")}</tr></thead><tbody></tbody></table></div>
      <div class="pc-toolbar" data-pagination></div></section></div>`;
    const $=s=>root.querySelector(s);
    let page=1;
    function draw(){
      const key=$("input").value.trim().toLowerCase(),tag=$("select").value;
      const filtered=rows.filter(x=>(!tag||tag===x.tag)&&x.cells.join(" ").replace(/<[^>]*>/g,"").toLowerCase().includes(key));
      const size=10,pages=Math.max(1,Math.ceil(filtered.length/size));
      const visible=filtered.slice((page-1)*size,page*size);
      $("tbody").innerHTML=visible.map(x=>`<tr>${x.cells.map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")||
        `<tr><td colspan="${headers.length}"><div class="pc-empty">${rows.length?"无匹配记录":options.empty||"暂无记录"}</div></td></tr>`;
      const bar=$("[data-pagination]");
      bar.innerHTML=`<span class="pc-push pc-muted">共 ${filtered.length} 条</span><button class="pc-btn" ${page===1?"disabled":""}>上一页</button>
        ${page} / ${pages}<button class="pc-btn" ${page>=pages?"disabled":""}>下一页</button>`;
      bar.querySelector("button").onclick=()=>{page--;draw()};
      bar.lastElementChild.onclick=()=>{page++;draw()};
    }
    $("input").oninput=$("select").onchange=()=>{page=1;draw()};draw();
  }
  const outcome=r=>r?`已执行 ${r.ok_count} · 跳过 ${r.skipped_count} · 失败 ${r.failed_count}`:"未执行";
  pages.scenes=async ctx=>{
    const {root,esc:e,get,send,confirm,toast}=ctx;
    const scenes=await get("/api/scenes");
    grid(ctx,"内置场景",["场景名称","联动说明","上次执行","最近结果","操作"],scenes.map((s,i)=>({
      tag:s.last_run?s.last_run.failed_count?"有失败":"有记录":"未执行",
      cells:[`<strong style="white-space:nowrap">${e(s.name)}</strong>`,e(s.description),dt(s.last_run?.executed_at),e(outcome(s.last_run)),
        `<div class="pc-toolbar" data-scene="${i}"><button>详情</button><button>执行</button></div>`]
    })),{before:facts(ctx,[["内置方案",scenes.length],["有执行记录",scenes.filter(s=>s.last_run).length],["上次包含失败",scenes.filter(s=>s.last_run?.failed_count).length]])});
    function details(s){
      const r=s.last_run;
      ctx.panel(s.name,`<div class="pc-stack"><p>${e(s.description)}</p><p class="pc-muted">${e(s.note)}</p>
        <h3>最近一次 · ${dt(r?.executed_at)}</h3><p>${e(outcome(r))}</p>
        ${(r?.results||[]).map(x=>`<div class="pc-box"><div class="pc-toolbar"><strong class="pc-push">${e(x.target)} · ${e(x.action)}</strong>${status(ctx,x.status)}</div><p>${e(clean(x.detail))}</p></div>`).join("")}</div>`,{wide:true});
    }
    root.onclick=async ev=>{
      const b=ev.target.closest("[data-scene] button");if(!b)return;
      const s=scenes[b.parentNode.dataset.scene];
      if(b.textContent==="详情")return details(s);
      if(!await confirm(s.confirm||"执行该场景？"))return;
      b.disabled=true;
      try{
        const record=await send("/api/scenes/"+encodeURIComponent(s.id)+"/run");
        if(!ctx.current())return;
        s.last_run=record;
        const row=b.closest("tr");
        row.cells[2].textContent=dt(record.executed_at);
        row.cells[3].textContent=outcome(record);
        details(s);
      }catch(err){toast(err.message,true)}
      finally{b.disabled=false}
    };
  };
  pages.executions=async ctx=>{
    const {get,esc:e}=ctx;
    const [rules,timers,scenes]=await Promise.all([get("/api/automations/activity"),get("/api/timers/runs?limit=200"),get("/api/scenes")]);
    const rows=[];
    function add(tag,name,r,detail){
      rows.push({tag,time:Date.parse(r.started_at||r.executed_at),cells:[tag,e(name),dt(r.started_at||r.executed_at),
        r.duration_ms!=null?e(r.duration_ms)+" ms":"—",status(ctx,r.status),e(clean(detail))]});
    }
    for(const r of rules.recent)add("自动化",r.name,r,"按执行批次统计");
    for(const r of timers)add("定时任务",r.timer_name,r,r.error||(r.confirmed?"已确认":"未提供确认"));
    for(const s of scenes)if(s.last_run)add("场景",s.name,{...s.last_run,status:s.last_run.failed_count?"failed":s.last_run.ok_count?"ok":"skipped"},outcome(s.last_run));
    grid(ctx,"最近执行",["来源","名称","执行时间","耗时","状态","说明"],rows.sort((a,b)=>b.time-a.time),{
      filter:"来源",before:'<div class="pc-muted">最近 12 条自动化、200 条定时任务和每个内置场景的最后一次结果。</div>'});
  };
  window.AdminGrid={grid,facts,status,clean,dt};
})();
