(() => {
  const plans={purifier:"净水机加热","water-heater":"热水器零冷水",oven:"蒸烤箱烹饪"};
  const repeats={once:"单次",daily:"每天",workdays:"工作日",weekends:"周末"};
  const fmt=x=>x?new Date(x).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false}):"—";
  window.AdminPages.plans=async ctx=>{
    const {root,get,esc:e,send,badge}=ctx;
    const active=ctx.query.get("device");
    const writable=ctx.principal?.id==="legacy";
    const key=Object.hasOwn(plans,active)?active:"purifier";
    const url="/api/"+key+"/schedules",oven=key==="oven";
    let rows=await get(url),detail,editor;
    if(!ctx.current())return;
    const {status,clean,duration,jobs,patch}=window.AdminGrid;
    const live=jobs(ctx,["schedule.*","device.command_updated"]);
    const note=x=>x?`<div class="pc-muted">${e(clean(x))}</div>`:"";
    const actionLabel=a=>a==="on"?"开启":a==="off"?"关闭":"—";
    function outcome(r){
      if(r.last_on_status||r.last_off_status)return ["on","off"].map(k=>{
        const value=r["last_"+k+"_status"];
        return value?`<div>${actionLabel(k)} · ${status(ctx,value)} ${e(r["last_"+k+"_date"]||"")}</div>${note(r["last_"+k+"_error"])}`:"";
      }).join("");
      return status(ctx,r.last_status)+note(r.last_error);
    }
    function summary(r){
      const events=(r.history||[]).map(x=>`<tr><td>${e(fmt(x.at))}</td><td>${actionLabel(x.action)}</td>
        <td>${status(ctx,x.status)}</td><td>${duration(x)}</td>
        <td>${x.confirmed_heating===true?"已开启":x.confirmed_heating===false?"已关闭":"未确认"}</td><td>${e(clean(x.error))}</td></tr>`).join("");
      return `<div class="pc-stack"><h3>最近结果</h3>${outcome(r)}
        ${r.conflict_note?note(r.conflict_note):""}
        ${events?`<h3>最近执行 · 加热开关回读</h3><div class="pc-scroll"><table><thead><tr><th>时间</th><th>请求</th><th>结果</th><th>耗时</th><th>开关回读</th><th>说明</th></tr></thead>
        <tbody>${events}</tbody></table></div><p class="pc-muted">回读只表示开关状态，不代表加热器正在运行。</p>`:""}
        <div class="pc-toolbar"><a class="pc-btn" href="/admin/devices/${key}">设备详情</a>
          ${ctx.can("system.manage")?`<a class="pc-btn" href="/admin/operations?device=${key}">设备操作记录</a>`:""}</div></div>`;
    }
    function inspect(r){
      const box=ctx.panel(plans[key]+" · 执行详情",summary(r),{wide:true,onClose:()=>{detail=null}});
      detail={id:r.id,box};
    }
    root.innerHTML=`<div class="pc-stack"><section class="pc-toolbar">
      ${Object.entries(plans).map(([k,l])=>`<a class="pc-btn ${key===k?"primary":""}" href="/admin/plans?device=${k}">${l}</a>`).join("")}
    </section><section class="pc-box pc-stack"><div class="pc-toolbar"><h2>${plans[key]} · 专属计划</h2><span class="pc-muted">北京时间</span>
    <select aria-label="重复周期" id="plan-repeat"><option value="">全部周期</option>${Object.entries(repeats).filter(([k])=>oven||k!=="once").map(([k,v])=>`<option value="${k}">${v}</option>`).join("")}</select>
    <select aria-label="计划状态" id="plan-state"><option value="">全部状态</option><option value="on">已启用</option><option value="off">已暂停</option><option value="alert">失败或待确认</option></select>
    <button class="pc-btn primary" id="newPlan" ${writable?"":"disabled"}>新建计划</button></div>
    ${writable?"":note("只读权限 · 现有专属计划仅原家庭管理员可维护。")}
    <div class="pc-scroll"><table><thead><tr><th>执行时段</th><th>重复</th><th>内容</th><th>状态</th><th>下次执行</th><th>最近结果</th><th>管理</th></tr></thead><tbody></tbody></table>
    <div class="pc-empty" id="plan-empty" hidden></div></div></section></div>`;
    const rowHtml=()=>rows.map((r,i)=>`<tr data-sync="${e(r.id)}"><td>${e(r.start_time||r.time)} ${r.end_time?"– "+(r.end_time<r.start_time?"次日 ":"")+e(r.end_time):""}</td><td>${e(repeats[r.repeat])}</td>
    <td>${oven?e(r.mode_name+" · "+r.temperature+"℃ / "+r.minutes+" 分钟"):e(r.action_label||plans[key])}${note(r.conflict_note)}</td><td>${r.enabled?badge("已启用","green"):badge("已暂停")}
    ${r.heating_owned?badge("持有加热保护","amber"):r.protection_pending?badge("保护待确认","amber"):""}</td>
    <td>${e(fmt(r.next_run_at))}${r.next_action?note(actionLabel(r.next_action)):""}</td><td>${outcome(r)}</td>
    <td><div class="pc-toolbar" data-plan-row="${i}"><button>编辑</button><button>${r.enabled?"暂停":"启用"}</button><button>删除</button><button>明细</button></div></td></tr>`).join("");
    const repeat=root.querySelector("#plan-repeat"),state=root.querySelector("#plan-state");
    repeat.onchange=state.onchange=()=>{
      let count=0;
      root.querySelectorAll("[data-plan-row]").forEach(node=>{
        const r=rows[node.dataset.planRow];
        const warning=[r.last_on_status,r.last_off_status,r.last_status].some(x=>["failed","unconfirmed","offline"].includes(x))||r.protection_pending;
        const show=(!repeat.value||r.repeat===repeat.value)&&(!state.value||(state.value==="alert"?warning:r.enabled===(state.value==="on")));
        node.closest("tr").hidden=!show;
        if(show)count++;
      });
      root.querySelector("#plan-empty").hidden=count>0;
      root.querySelector("#plan-empty").textContent=rows.length?"无匹配计划":"尚无专属计划";
    };
    function checkStop(item,action){
      return key==="purifier"&&(item.heating_owned||item.protection_pending)&&action!=="启用";
    }
    async function persist(item,action,data){
      if(!writable)return;
      if(item.id){
        const current=rows.find(x=>x.id===item.id);
        if(!current||changed(item,current))return ctx.toast("计划已被更新或删除，请核对后重新编辑",true);
        item=current;
      }
      const method=action==="删除"?"DELETE":item.id?"PUT":"POST";
      let stop=false;
      if(checkStop(item,action)){
        stop=await ctx.confirm("该计划持有加热保护。是否需要同时请求关闭加热？选择取消将进入仅修改计划的确认步骤。");
      }
      const prompt=oven?"蒸烤箱计划可能自动启动烹饪，请核实炉内安全。":key==="purifier"?(stop?"同时发送关闭加热请求。":"不会立即关闭加热。"):"";
      if(!await ctx.confirm(`确认${action}「${plans[key]}」计划？${prompt}`))return;
      try{
        const result=await send(url+(item.id?"/"+encodeURIComponent(item.id):"")+(stop?"?stop_heating=true":""),data,method);
        if(!ctx.current())return;
        ctx.close();
        ctx.toast(stop?(result.heating_stop?.status==="confirmed"?"已确认停止加热":"关闭加热未确认，请核查设备"):"计划已更新",stop&&result.heating_stop?.status!=="confirmed");
        await reload();
      }catch(err){ctx.toast(err.message,true)}
    }
    async function edit(item={}){
      let modes=[];
      if(oven){
        try{modes=(await get("/api/oven")).modes||[]}catch{}
        if(!modes.length)return ctx.toast("未取得设备模式，暂不能编辑烹饪计划",true);
      }
      const form=ctx.panel(item.id?"编辑计划":"新建计划",`<form class="pc-stack">
        <h2>${plans[key]}</h2><div class="pc-split">
        <label class="pc-field">开启时间<input name="start_time" required type="time" value="${e(item.start_time)}"></label>
        ${oven?"":`<label class="pc-field">关闭时间<input type="time" name="end_time" required value="${e(item.end_time)}"></label>`}
        <label class="pc-field">重复周期<select name="repeat">${Object.entries(repeats).filter(([k])=>oven||k!=="once").map(([k,v])=>`<option value="${k}" ${k===item.repeat?"selected":""}>${v}</option>`).join("")}</select></label>
        ${oven?`<label class="pc-field">模式<select name="work_model">${modes.map(m=>`<option value="${e(m.id)}" ${m.id===item.work_model?"selected":""}>${e(m.name)}</option>`).join("")}</select></label>
          <label class="pc-field">温度 ℃<input name="temperature" type="number" required></label>
          <label class="pc-field">时长（分钟）<input name="minutes" type="number" min="1" max="180" required value="${e(item.minutes??20)}"></label>`:""}
        </div><label><input name="enabled" type="checkbox" ${item.enabled?"checked":""}> 启用计划</label>
        <output data-edit-status></output><button class="pc-btn primary">保存计划</button></form>`,{wide:true,onClose:()=>{editor=null}}).querySelector("form");
      if(!form)return;
      if(item.id)editor={item,form};
      const f=form.elements;
      if(oven){
        f.work_model.onchange=()=>{
          const m=modes[f.work_model.selectedIndex];
          Object.assign(f.temperature,{min:m.min_temp,max:m.max_temp,value:m.default_temp});
        };
        f.work_model.onchange();if(item.temperature)f.temperature.value=item.temperature;
      }
      form.onsubmit=ev=>{
        ev.preventDefault();
        const data=Object.fromEntries(new FormData(form));data.enabled=f.enabled.checked;
        if(oven)for(const k of ["minutes","temperature","work_model"])data[k]=Number(data[k]);
        if(data.start_time===data.end_time)return ctx.toast("开启和关闭时间不能相同",true);
        persist(item,item.id?"编辑":"创建",data);
      };
    }
    if(writable)root.querySelector("#newPlan").onclick=()=>edit();
    const changed=(a,b)=>["start_time","end_time","repeat","work_model","temperature","minutes","enabled"].some(k=>a[k]!==b[k]);
    function draw(){
      patch(root.querySelector("tbody"),rowHtml());
      root.querySelectorAll("[data-plan-row]").forEach(node=>{
        const item=rows[node.dataset.planRow];
        const [editBtn,enable,remove,details]=node.querySelectorAll("button");
        details.onclick=()=>inspect(item);
        if(!writable){editBtn.disabled=enable.disabled=remove.disabled=true;return}
        editBtn.onclick=()=>edit(item);
        enable.onclick=()=>persist(item,enable.textContent,{enabled:!item.enabled});
        remove.onclick=()=>persist(item,"删除");
      });
      state.onchange();
      if(detail?.box.isConnected){
        const row=rows.find(x=>x.id===detail.id);
        patch(detail.box,row?summary(row):"计划已删除");
      }
      if(editor?.form.isConnected){
        const row=rows.find(x=>x.id===editor.item.id);
        editor.form.querySelector("[data-edit-status]").textContent=!row?"计划已删除，草稿已保留":changed(editor.item,row)?"计划已更新，草稿已保留，请核对后重新编辑":"";
      }
    }
    draw();
    const reload=live.watch(async(read,current,events)=>{
      if(events.length&&events.every(x=>x.event_type==="device.command_updated"&&x.resource_id&&x.resource_id!==key))return;
      const next=await read(url);
      if(current()&&JSON.stringify(next)!==JSON.stringify(rows)){rows=next;draw()}
    });
  };
})();
