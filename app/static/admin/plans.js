(() => {
  const plans={purifier:"净水机加热","water-heater":"热水器零冷水",oven:"蒸烤箱烹饪"};
  const repeats={once:"单次",daily:"每天",workdays:"工作日",weekends:"周末"};
  const fmt=x=>x?new Date(x).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false}):"—";
  window.AdminPages.plans=async ctx=>{
    const {root,get,esc:e,send,badge}=ctx;
    const active=ctx.query.get("device");
    const key=Object.hasOwn(plans,active)?active:"purifier";
    const url="/api/"+key+"/schedules",oven=key==="oven";
    const rows=await get(url);
    root.innerHTML=`<div class="pc-stack"><section class="pc-toolbar">
      ${Object.entries(plans).map(([k,l])=>`<a class="pc-btn ${key===k?"primary":""}" href="/admin/plans?device=${k}">${l}</a>`).join("")}
    </section><section class="pc-box pc-stack"><div class="pc-toolbar"><h2>${plans[key]} · 专属计划</h2><span class="pc-muted">北京时间</span><button class="pc-btn primary" id="newPlan">新建计划</button></div>
    <div class="pc-scroll"><table><thead><tr><th>执行时段</th><th>重复</th><th>内容</th><th>状态</th><th>下次执行</th><th>最近结果</th><th>管理</th></tr></thead><tbody>
    ${rows.map((r,i)=>`<tr><td>${e(r.start_time)} ${oven?"":"– "+e(r.end_time)}</td><td>${e(repeats[r.repeat])}</td>
    <td>${oven?e(r.mode_name+" · "+r.temperature+"℃ / "+r.minutes+" 分钟"):plans[key]}</td><td>${r.enabled?badge("已启用","green"):badge("已暂停")}</td>
    <td>${e(fmt(r.next_run_at))}</td><td>${e(r.last_error||({confirmed:"已确认",unconfirmed:"未确认",ok:"已执行",failed:"失败",running:"运行中"})[r.last_status]||"—")}</td>
    <td><div class="pc-toolbar" data-plan-row="${i}"><button>编辑</button><button>${r.enabled?"暂停":"启用"}</button><button>删除</button></div></td></tr>`).join("")}</tbody></table>
    ${rows.length?"":'<div class="pc-empty">尚无专属计划</div>'}</div></section></div>`;
    function checkStop(item,action){
      return key==="purifier"&&(item.heating_owned||item.protection_pending)&&action!=="启用";
    }
    async function persist(item,action,data){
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
        ctx.refresh();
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
        <button class="pc-btn primary">保存计划</button></form>`,{wide:true}).querySelector("form");
      if(!form)return;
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
    root.querySelector("#newPlan").onclick=()=>edit();
    root.querySelectorAll("[data-plan-row]").forEach(node=>{
      const item=rows[node.dataset.planRow];
      const [editBtn,enable,remove]=node.querySelectorAll("button");
      editBtn.onclick=()=>edit(item);
      enable.onclick=()=>persist(item,enable.textContent,{enabled:!item.enabled});
      remove.onclick=()=>persist(item,"删除");
    });
  };
})();
