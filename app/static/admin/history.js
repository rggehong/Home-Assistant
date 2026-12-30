(() => {
  "use strict";
  const pages=window.AdminPages;
  const dt=t=>t&&Number.isFinite(Date.parse(t))?new Date(t).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false}):"—";
  const clean=s=>String(s??"—").replace(/(?:https?|rtsp):\/\/\S+|(?:\d{1,3}\.){3}\d{1,3}/gi,"[已隐藏]");
  function status(ctx,key){
    const type={
      ok:["已处理","blue"],success:["流程结束","blue"],completed:["流程结束","blue"],executed:["已执行","blue"],
      accepted:["已受理","blue"],waiting_state:["等待状态","amber"],unknown:["结果未知","amber"],
      confirmed:["已确认","green"],unconfirmed:["未确认","amber"],running:["运行中","blue"],pending:["等待中","blue"],
      error:["异常","red"],failed:["失败","red"],skipped:["已跳过"],exited:["已退出","blue"],cancelled:["已取消"],
      waiting_delay:["等待延时","amber"],warning:["预警","amber"],active:["活跃","green"],partial_success:["部分失败","amber"],offline:["设备离线","amber"],timeout:["超时","red"]
    };
    return ctx.badge(...(Object.hasOwn(type,key)?type[key]:["未记录"]));
  }
  const facts=(ctx,values)=>`<div class="pc-facts">${values.map(([k,v])=>`<div class="pc-box"><span class="pc-muted">${k}</span><strong>${ctx.esc(v??"—")}</strong></div>`).join("")}</div>`;
  // Patch trusted, already escaped view markup. Never replace the page, scroll
  // containers, draft fields or open details in response to a live event.
  function patch(host,html){
    const copy=host.cloneNode(false),focused=host.ownerDocument.activeElement;
    copy.innerHTML=html;
    function sync(parent,next){
      const keyed=new Map();
      for(const child of parent.children)if(child.hasAttribute("data-sync"))keyed.set(child.dataset.sync,child);
      let cursor=parent.firstChild;
      for(const item of [...next.childNodes]){
        const id=item.dataset?.sync;
        const node=id==null?cursor:keyed.get(id);
        if(!node||node.nodeName!==item.nodeName||id!==node.dataset?.sync){
          parent.insertBefore(item,cursor);continue;
        }
        if(node!==cursor)parent.insertBefore(node,cursor);
        cursor=node.nextSibling;
        if(node.isEqualNode(item))continue;
        if(node.nodeType===3){node.data=item.data;continue}
        if(node.nodeType!==1)continue;
        const keep=k=>node.tagName==="DETAILS"&&k==="open"||node.tagName==="INPUT"&&k==="value";
        for(const name of node.getAttributeNames())if(!keep(name)&&!item.hasAttribute(name))node.removeAttribute(name);
        for(const {name,value} of item.attributes)if(!keep(name)&&node.getAttribute(name)!==value)node.setAttribute(name,value);
        if(node.tagName==="INPUT")continue;
        const selected=node.tagName==="SELECT"&&!node.multiple?item.selectedIndex:null;
        sync(node,item);
        if(selected!=null&&node.selectedIndex!==selected)node.selectedIndex=selected;
      }
      while(cursor){const next=cursor.nextSibling;cursor.remove();cursor=next}
    }
    sync(host,copy);
    if(focused?.isConnected&&host.contains(focused)&&focused!==host.ownerDocument.activeElement)focused.focus({preventScroll:true});
  }
  function choices(select,items,esc){
    const previous=select.value,values=new Set(items.filter(Boolean));
    if(previous)values.add(previous);
    const html=select.options[0].outerHTML+[...values].map(v=>`<option>${esc(v)}</option>`).join("");
    if(select.innerHTML!==html){select.innerHTML=html;select.value=previous}
  }
  function grid(ctx,title,headers,rows,options={}){
    const {esc:e,root}=ctx;
    root.innerHTML=`<div class="pc-stack"><div data-before ${options.before?"":"hidden"}>${options.before||""}</div><section class="pc-box pc-stack">
      <div class="pc-toolbar"><h2>${title}</h2><input aria-label="搜索" placeholder="搜索名称或内容" type="search">
        <select aria-label="筛选"><option value="">全部${options.filter||"状态"}</option>
        ${[...new Set(rows.map(x=>x.tag).filter(Boolean))].map(k=>`<option>${e(k)}</option>`).join("")}</select>${options.actions||""}
        <button class="pc-btn" data-clear>重置</button><button class="pc-btn" data-updates hidden>有新记录 · 查看最新</button></div>
      <div class="pc-scroll"><table><thead><tr>${headers.map(x=>`<th>${x}</th>`).join("")}</tr></thead><tbody></tbody></table></div>
      <div class="pc-toolbar" data-pagination></div></section></div>`;
    const $=s=>root.querySelector(s);
    let page=1,pending=null;
    const updates=$("[data-updates]");
    function apply(next){
      rows=next;pending=null;updates.hidden=true;
      choices($("select"),rows.map(x=>x.tag),e);
    }
    function draw(){
      if(page===1&&pending)apply(pending);
      const key=$("input").value.trim().toLowerCase(),tag=$("select").value;
      const filtered=rows.filter(x=>(!tag||tag===x.tag)&&(!options.match||options.match(x,$))&&
        [x.search,...x.cells].join(" ").replace(/<[^>]*>/g,"").toLowerCase().includes(key));
      const size=10,pages=Math.max(1,Math.ceil(filtered.length/size));
      page=Math.min(page,pages);
      const visible=filtered.slice((page-1)*size,page*size);
      patch($("tbody"),visible.map((x,i)=>`<tr data-sync="${e(x.id??i)}">${x.cells.map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")||
        `<tr><td colspan="${headers.length}"><div class="pc-empty">${rows.length?"无匹配记录":options.empty||"暂无记录"}</div></td></tr>`);
      const bar=$("[data-pagination]");
      const samples=filtered.map(x=>x.elapsed).filter(Number.isFinite);
      const metric=samples.length?" · 平均耗时 "+Math.round(samples.reduce((n,x)=>n+x,0)/samples.length)+" ms（"+samples.length+" 条有记录）":"";
      patch(bar,`<span class="pc-push pc-muted">共 ${filtered.length} 条${metric}</span><button class="pc-btn" ${page===1?"disabled":""}>上一页</button>
        ${page} / ${pages}<button class="pc-btn" ${page>=pages?"disabled":""}>下一页</button>`);
      bar.querySelector("button").onclick=()=>{page--;draw()};
      bar.lastElementChild.onclick=()=>{page++;draw()};
    }
    const reset=()=>{page=1;draw()};
    updates.onclick=reset;
    draw.update=(next,before)=>{
      if(before!=null){
        const head=$("[data-before]");head.hidden=!before;patch(head,before);
      }
      if(JSON.stringify(pending||rows)===JSON.stringify(next))return;
      if(page>1&&!options.immediate){pending=next;updates.hidden=false;return}
      apply(next);draw();
    };
    $("input").oninput=reset;
    root.querySelectorAll("select").forEach(el=>el.onchange=reset);
    $("[data-clear]").onclick=()=>{$("input").value="";root.querySelectorAll("select").forEach(el=>el.selectedIndex=0);reset()};
    draw();
    return draw;
  }
  function receipt(run){
    if(!run||run.status!=="success")return run?.status;
    const effects=(run.results||[]).filter(r=>["device","device_action","scene","parallel"].includes(r.kind||r.node_type));
    if(!effects.length)return "completed";
    return run.confirmed===true&&effects.every(r=>(r.kind||r.node_type)!=="scene"&&r.ok===true&&r.confirmed===true)?"confirmed":"unconfirmed";
  }
  const stepLabels={
    device_off:"关闭设备",device_on:"开启设备",device_action:"控制设备",device_set_mode:"设置模式",device_set_value:"设置属性",
    delay:"延时",delay_fire:"延时续跑",execute_scene:"执行场景",scene:"执行场景",condition:"检查条件",parallel:"并行控制",
    notify:"通知",branch:"选择分支",action_group:"组合动作",wait_state:"等待状态",wait_until:"等待条件",cancel_task:"取消延时",
    power:"电源",mode:"模式",lighting:"灯光",preheat:"预热",heating:"加热",charge:"回充",ventilation:"通风",safe_off:"安全关闭"
  };
  // Events give immediate progress only. Terminal events and the fallback
  // interval re-read the authorised local projection, never a device endpoint.
  function jobs(ctx,topics){
    const latest=new Map();
    let serial=0,box,stream;
    const content=id=>{
      const item=latest.get(id);
      if(!item)return "";
      const {status:state,action,step}=item;
      const title=[Number.isSafeInteger(step)&&step>0?"第 "+step+" 步":"",Object.hasOwn(stepLabels,action)?stepLabels[action]:""].filter(Boolean).join(" · ");
      return (title?ctx.esc(title)+" ":"")+status(ctx,state);
    };
    const label=id=>`<small data-job="${ctx.esc(id)}" role="status">${content(id)}</small>`;
    function watch(reconcile){
      const run=async({events=[],signal,initial=false,snapshot,manual=false}={})=>{
        if(!ctx.current()||signal?.aborted)return;
        const reset=stream&&snapshot?.stream_id&&stream!==snapshot.stream_id;
        if(reset)latest.clear();
        stream=snapshot?.stream_id||stream;
        const relevant=events.filter(ev=>topics.some(p=>p===ev.event_type||p.endsWith(".*")&&ev.event_type.startsWith(p.slice(0,-1))));
        if(initial&&!manual&&!relevant.length)return;
        const now=Date.now();
        for(const [id,item] of latest)if(now>=item.expires)latest.delete(id);
        for(const event of relevant){
          const id=event.resource_id,data=event.payload;
          if(!id||!data?.status||!topics.includes(event.event_type.split(".")[0]+".*"))continue;
          if(!/\.(started|step|finished)$/.test(event.event_type))continue;
          if(event.revision!=null&&event.revision<=latest.get(id)?.revision)continue;
          const expires=now+(event.event_type.endsWith(".finished")?90000:330000);
          latest.set(id,{...data,expires,revision:event.revision});
        }
        ctx.root.querySelectorAll("[data-job]").forEach(el=>patch(el,content(el.dataset.job)));
        if(box?.isConnected)box.querySelectorAll("[data-job]").forEach(el=>patch(el,content(el.dataset.job)));
        if(!manual&&!reset&&relevant.length&&relevant.every(x=>/\.(started|step)$/.test(x.event_type)))return;
        const version=++serial;
        const read=path=>ctx.live?ctx.live.read(path,{signal}):ctx.get(path);
        await reconcile(read,()=>version===serial&&ctx.current()&&!signal?.aborted,manual||reset?[]:relevant);
      };
      ctx.live?.watch({events:topics,seconds:30,run});
      return ()=>run({signal:ctx.signal}).catch(()=>ctx.toast("已提交，暂未取到最新记录",true));
    }
    return {watch,label,content,panel:node=>{box=node}};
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
    const filter=items=>selected?items.filter(s=>s.device_ids?.includes(selected)):items;
    const progress=jobs(ctx,["scene.*"]),submitting=new Set();
    let scenes=filter(all),draw,detail;
    const targets=s=>[...new Set((s.last_run?.results||[]).map(x=>x.target).filter(Boolean).map(clean))];
    const sceneRow=s=>({
      id:s.id,
      tag:s.last_run?s.last_run.failed_count?"有失败":"有记录":"未执行",
      targets:targets(s),search:targets(s).join(" "),elapsed:elapsed(s.last_run),
      cells:[`<strong>${e(s.name)}</strong>`,e(s.description),dt(s.last_run?.executed_at),e(outcome(s.last_run))+progress.label(s.id),duration(s.last_run),
        `<div class="pc-toolbar" data-scene="${e(s.id)}"><button>详情</button>${rulesAllowed||timersAllowed?"<button>关联</button>":""}${ctx.can("device.control")?"<button "+(submitting.has(s.id)?"disabled":"")+">执行</button>":""}</div>`]
    });
    function render(){
      const options=[...new Set(scenes.flatMap(targets))];
      const before=facts(ctx,[["内置方案",scenes.length],["有执行记录",scenes.filter(s=>s.last_run).length],["上次包含失败",scenes.filter(s=>s.last_run?.failed_count).length]]);
      if(draw){
        choices(root.querySelector("#targetFilter"),options,e);
        draw.update(scenes.map(sceneRow),before);
        if(detail?.box.isConnected){
          const s=scenes.find(x=>x.id===detail.id);
          patch(detail.box,s?summary(s):"该场景已不可用");
        }
        return;
      }
      draw=grid(ctx,"内置场景",["场景名称","联动说明","上次执行","最近结果","耗时","操作"],scenes.map(sceneRow),{
        immediate:true,before,
        actions:'<select aria-label="最近动作目标" id="targetFilter"><option value="">全部最近动作目标</option>'+options.map(x=>"<option>"+e(x)+"</option>").join("")+"</select>",
        match:(r,$)=>!$("#targetFilter").value||r.targets.includes($("#targetFilter").value)});
    }
    render();
    const reload=progress.watch(async(read,current)=>{
      const data=await read("/api/scenes");
      if(current()){scenes=filter(data);render()}
    });
    async function relations(s){
      const [rules,timers]=await Promise.all([rulesAllowed?get("/api/automations"):[],timersAllowed?get("/api/timers"):[]]);
      if(!ctx.current())return;
      const refs=items=>items.filter(x=>window.pcPlanner.references(x,"scene_id",s.id));
      const link=(x,key,id)=>`<a class="pc-link" href="/admin/${key}/${encodeURIComponent(id)}">${e(x.name)} · ${x.enabled?"已启用":"已停用"}</a>`;
      ctx.panel("关联 · "+s.name,`<div class="pc-stack"><h3>最近一次动作目标</h3><p>${e(clean(targets(s).join("、")||"无执行记录"))}</p>
        <h3>授权范围内引用此场景的规则与任务</h3>${refs(rules).map(x=>link(x,"rules",x.automation_id)).join("")+refs(timers).map(x=>link(x,x.workflow_nodes?.length?"workflows":"schedules",x.id)).join("")||"无直接引用"}</div>`);
    }
    function summary(s){
      const r=s.last_run;
      return `<div class="pc-stack"><p>${e(s.description)}</p><p class="pc-muted">${e(s.note)}</p>${progress.label(s.id)}
        <h3>最近一次 · ${dt(r?.executed_at)}</h3><p>${e(outcome(r))} · 耗时 ${duration(r)}</p>
        <small class="pc-muted">下方按返回顺序列出动作；处理完成不代表每台设备均已回读确认。</small>
        ${(r?.results||[]).map(x=>`<div class="pc-box"><div class="pc-toolbar"><strong class="pc-push">${e(x.target)} · ${e(x.action)}</strong>${status(ctx,x.confirmed===false&&x.status==="ok"?"unconfirmed":x.status)}</div><p>${e(clean(x.detail))}</p></div>`).join("")}</div>`;
    }
    function details(s){
      const box=ctx.panel(s.name,summary(s),{wide:true,onClose:()=>{detail=null}});
      detail={id:s.id,box};
      progress.panel(box);
    }
    root.onclick=async ev=>{
      const b=ev.target.closest("[data-scene] button");if(!b)return;
      const s=scenes.find(x=>x.id===b.parentNode.dataset.scene);if(!s)return;
      if(b.textContent==="详情")return details(s);
      if(b.textContent==="关联"){
        b.disabled=true;
        try{await relations(s)}catch(err){toast(err.message,true)}finally{b.disabled=false}
        return;
      }
      if(b.textContent!=="执行"||!ctx.can("device.control")||!await confirm(s.confirm||"执行该场景？"))return;
      submitting.add(s.id);b.disabled=true;
      toast("正在提交场景，请等待执行结果");
      try{
        const record=await send("/api/scenes/"+encodeURIComponent(s.id)+"/run");
        if(!ctx.current())return;
        const item=scenes.find(x=>x.id===s.id);
        if(item&&!(Date.parse(item.last_run?.executed_at)>Date.parse(record.executed_at)))item.last_run=record;
        render();
        if(item&&!root.ownerDocument.querySelector("dialog[open]"))details(item);
        await reload();
      }catch(err){toast(err.message,true)}
      finally{submitting.delete(s.id);b.disabled=false;if(ctx.current())render()}
    };
  };
  pages.executions=async ctx=>{
    const {get,esc:e}=ctx;
    async function load(read){
      const [rules,timers,scenes]=await Promise.all([read("/api/automations/activity"),read("/api/timers/runs?limit=200"),ctx.can("scene.run")?read("/api/scenes"):[]]);
      const rows=[];
      function add(tag,name,r,detail){
        rows.push({tag,time:Date.parse(r.started_at||r.executed_at),elapsed:elapsed(r),state:r.status,cells:[tag,e(name),dt(r.started_at||r.executed_at),
          duration(r),status(ctx,r.status),e(clean(detail))]});
      }
      for(const r of rules.recent)add("自动化",r.name,r,"按执行批次统计");
      for(const r of timers)add("定时任务",r.timer_name,{...r,status:receipt(r)},r.error||(receipt(r)==="confirmed"?"已确认":"无完整设备回读"));
      for(const {name,last_run:r} of scenes)if(r)add("场景",name,{...r,status:r.failed_count?(r.ok_count?"partial_success":"failed"):r.ok_count?"ok":"skipped"},outcome(r));
      return rows.sort((a,b)=>b.time-a.time);
    }
    const draw=grid(ctx,"最近执行",["来源","名称","执行时间","耗时","状态","说明"],await load(get),{
      filter:"来源",actions:'<select aria-label="执行状态" id="executionState"><option value="">全部状态</option><option value="failed">失败</option><option value="partial_success">部分失败</option><option value="skipped">跳过</option><option value="waiting_delay">延时中</option><option value="unconfirmed">未确认</option><option value="done">完成</option></select>',
      match:(r,$)=>{const s=$("#executionState").value;return !s||s===r.state||s==="done"&&["ok","confirmed","completed"].includes(r.state)},
      before:'<div class="pc-muted">最近 12 条自动化、200 条定时任务'+(ctx.can("scene.run")?"和每个内置场景的最后一次结果":"")+'。</div>'});
    jobs(ctx,["automation.*","workflow.*","schedule.*","scene.*"]).watch(async(read,current)=>{
      const next=await load(read);
      if(current())draw.update(next);
    });
  };
  window.AdminGrid={grid,facts,status,clean,dt,elapsed,duration,patch,jobs,receipt};
})();
