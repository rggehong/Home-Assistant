(() => {
  "use strict";
  const pages = window.AdminPages ||= {};
  const operators={EQ:"等于",NE:"不等于",GT:"大于",GTE:"至少",LT:"小于",LTE:"最多",IN:"属于任一",NOT_IN:"不属于",BETWEEN:"介于"};
  const events={always:"始终",on_success:"成功时",on_failure:"失败时",on_partial:"部分成功时"};
  const status={completed:"流程结束",success:"流程结束",ok:"已处理",confirmed:"已确认",executed:"已执行",failed:"失败",running:"执行中",cancelled:"已取消",pending:"待执行",partial:"部分失败",partial_success:"部分失败",skipped:"跳过",exited:"已退出",waiting_delay:"等待延时",unconfirmed:"未确认",waiting:"等待中"};
  const asList=o=>Object.entries(o).map(([value,label])=>({value,label}));
  const weekdays="一二三四五六日".split("").map((d,i)=>({value:i+1,label:"周"+d}));
  const references=(obj,key,id)=>!!obj&&typeof obj==="object"&&(obj[key]===id||Object.values(obj).some(x=>references(x,key,id)));
  const matches=(obj,id)=>!id||references(obj,"device_id",id);
  const dt=s=>s&&Number.isFinite(Date.parse(s))?new Date(s).toLocaleString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai"}):"—";
  const url=encodeURIComponent;

  // Bound to rendered nodes, not document. Only changes from user input update the draft.
  function planner(ctx,catalog){
    const {esc:e,toast,badge}=ctx, devices=catalog.devices||[], sources=catalog.condition_devices||devices;
    let bindings=[],checks=[],paint,preview,busy=false,queued=false;
    const bind=fn=>bindings.push(fn)-1;
    const message=v=>e(window.AdminGrid.clean(v));
    const result=s=>badge(status[s]||(s?"未知结果":"无记录"),s==="confirmed"?"green":s==="failed"?"red":["unconfirmed","partial_success","partial"].includes(s)?"amber":"gray");
    function render(body,summary){
      paint=(live=false)=>{
        if(!ctx.current())return;
        if(live&&busy){queued=true;return}
        const scroll=[...ctx.root.querySelectorAll("[data-plan-scroll]")].map(n=>n.scrollTop);
        bindings=[];checks=[];
        if(live)window.AdminGrid.patch(ctx.root.querySelector(".plan-root"),body());
        else ctx.root.innerHTML='<div class="plan-root pc-stack">'+body()+'</div>';
        ctx.root.querySelectorAll("[data-plan-scroll]").forEach((n,i)=>n.scrollTop=scroll[i]||0);
        ctx.root.querySelectorAll("[data-plan]").forEach(node=>{
          const cb=bindings[node.dataset.plan];
          node[node.tagName==="BUTTON"?"onclick":node.matches("input:not([type=checkbox]),textarea")?"oninput":"onchange"]=async()=>{
            if(busy)return;
            try{
              const res=cb(node);
              if(res?.then){
                busy=true;node.disabled=true;
                ctx.root.querySelector(".plan-root")?.setAttribute("inert","");
                await res;
              }
            }catch(err){if(ctx.current())toast(err.message||"操作未完成",true)}
            finally{
              if(busy){
                busy=false;node.disabled=false;
                if(ctx.current())ctx.root.querySelector(".plan-root")?.removeAttribute("inert");
                if(queued){queued=false;paint(true)}
              }
            }
          };
        });
        preview=()=>{if(summary)summary(ctx.root)};
        preview();
      };
      paint();
    }
    const button=(text,fn,css="",disabled=false)=>`<button type="button" class="pc-btn ${css}" data-plan="${bind(fn)}" ${disabled?"disabled":""}>${e(text)}</button>`;
    const field=(title,control)=>`<label class="pc-field">${e(title)}${control}</label>`;
    function input(o,key,label,type="text",attrs="",parse){
      const fn=el=>{
        o[key]=parse?parse(el.value):type==="number"?(el.value===""?null:Number(el.value)):type==="date"?(el.value||null):el.value;
        preview();
      };
      return field(label,`<input type="${type}" name="${key}" value="${e(String(o[key]??""))}" data-plan="${bind(fn)}" ${attrs}>`);
    }
    const number=(o,k,l,min,max)=>input(o,k,l,"number",`required min="${min}" max="${max}"`);
    function select(o,k,label,items,change,multiple=false){
      const opts=Array.isArray(items)?items:asList(items);
      const vals=multiple?(Array.isArray(o[k])?o[k]:[]):[o[k]];
      const selected=opts.some(x=>vals.includes(x.value));
      const fn=el=>{
        o[k]=multiple?Array.from(el.selectedOptions,n=>opts[n.value].value):opts[el.value]?.value;
        if(change)change(o[k]);
        if(multiple)preview();else paint();
      };
      return field(label,`<select name="${k}" data-plan="${bind(fn)}" ${multiple?'multiple size="3" required':"required"}>
        ${!multiple&&!selected?'<option value="">请选择</option>':""}
        ${opts.map((x,i)=>`<option value="${i}" ${vals.includes(x.value)?"selected":""}>${e(x.label)}</option>`).join("")}</select>`);
    }
    const check=(o,key,label,change)=>`<label class="plan-check"><input type="checkbox" name="${key}" ${o[key]?"checked":""} data-plan="${bind(n=>{o[key]=n.checked;change?.(n.checked);paint()})}">${e(label)}</label>`;
    const fields=(...items)=>'<div class="plan-fields">'+items.join("")+'</div>';
    const block=(title,body,buttons="")=>`<section class="pc-box"><div class="plan-head"><h2>${e(title)}</h2>${buttons}</div>${body}</section>`;
    const row=(cells,id)=>`<tr${id==null?"":' data-sync="'+e(id)+'"'}>${cells.map(x=>`<td>${x}</td>`).join("")}</tr>`;
    const table=(labels,rows)=>`<div class="pc-scroll"><table><thead><tr>${labels.map(t=>`<th>${t}</th>`).join("")}</tr></thead>
      <tbody>${rows.join("")||`<tr><td colspan="${labels.length}" class="plan-empty">暂无符合条件的记录</td></tr>`}</tbody></table></div>`;
    function reorder(list,i,min=0){
      const move=d=>()=>{list.splice(i+d,0,list.splice(i,1)[0]);paint()};
      return '<div class="plan-ops">'+button("上移",move(-1),"",!i)+button("下移",move(1),"",i===list.length-1)
        +button("移除",()=>{list.splice(i,1);paint()},"danger",list.length<=min)+'</div>';
    }
    function days(o,zero=false){
      const preset=(title,set)=>button(title,()=>{o.weekdays=zero?set.map(n=>n-1):set;paint()});
      return '<div class="plan-days"><div class="plan-ops">'+
        preset("每天",[1,2,3,4,5,6,7])+preset("工作日",[1,2,3,4,5])+preset("周末",[6,7])+
        (zero?"":"<small>不选则每天</small>")+"</div>"+weekdays.map(({label,value})=>{
        const v=zero?value-1:value;
        return `<label><input type="checkbox" ${o.weekdays?.includes(v)?"checked":""} data-plan="${bind(n=>{
          o.weekdays=n.checked?[...(o.weekdays||[]),v]:o.weekdays.filter(d=>d!==v);preview();
        })}">${label}</label>`;
      }).join("")+'</div>';
    }
    const props=(d,mode)=>(d?.properties||[]).filter(p=>!["unsupported","unverified"].includes(p.availability)
      &&(mode==="write"?p.writable&&p.action_supported!==false&&p.unattended_safe!==false:mode==="trigger"?p.trigger_supported!==false:p.condition_supported!==false));
    const available=mode=>(mode==="write"?devices:sources).filter(d=>props(d,mode).length);
    const name=id=>[...devices,...sources].find(x=>x.device_id===id)?.name||"未识别设备";
    const known=[...new Map([...sources,...devices].map(d=>[d.device_id,d])).values()];
    const linked=obj=>known.filter(d=>matches(obj,d.device_id));
    const links=obj=>linked(obj).map(d=>`<div class="pc-toolbar"><a class="pc-link" href="/admin/devices/${url(d.device_id)}">${e(d.name)}</a><a class="pc-link" href="/admin/operations?device=${url(d.device_id)}">设备操作记录</a></div>`).join("")||'<span class="pc-muted">未关联目录中的具体设备</span>';
    const property=o=>[...devices,...sources].filter(x=>x.device_id===o.device_id).flatMap(x=>x.properties||[]).find(p=>p.key===o.property);
    const options=p=>p?.options?.length?p.options:["bool","boolean"].includes(p?.type)?[{value:true,label:"开启"},{value:false,label:"关闭"}]:[];
    const display=o=>{
      const p=property(o);
      const one=v=>options(p).find(x=>x.value===v)?.label??(typeof v==="boolean"?(v?"开启":"关闭"):v??"未选择");
      return name(o.device_id)+" · "+(p?.label||"状态")+" "+(operators[o.operator]||"")+" "+(Array.isArray(o.value)?o.value.map(one).join("、"):one(o.value));
    };
    function describe(o){
      if(!o)return "";
      const phrase=window.SceneEditor?.booleanText(o,catalog);
      if(phrase)return phrase;
      const seq=xs=>(xs||[]).map(describe).join(" → ");
      const days=w=>!w?.length||w.length===7?"每天":w.join()==="1,2,3,4,5"?"工作日":w.join()==="6,7"?"周末":w.map(n=>weekdays[n-1]?.label).join("、");
      const kind=o.action_type||o.type;
      if(o.operator==="TIME_RANGE")return (o.time_windows?.length?o.time_windows:[o]).map(w=>w.enabled===false?"时段已停用":
        days(w.weekdays)+" "+(w.start_time===w.end_time?"全天":w.start_time+" 至 "+(w.start_time>w.end_time?"次日 ":"")+w.end_time)).join(" 或 ");
      if(["AND","OR","NOT"].includes(o.operator)){
        const items=o.children||o.items||[];
        return items.length?(o.operator==="NOT"?"不满足 ":"")+"（"+items.map(describe).join(o.operator==="OR"?" 或 ":" 且 ")+"）":"";
      }
      if(o.at_time)return days(o.weekdays)+" "+o.at_time;
      if(kind==="delay")return "等待 "+(o.delay_seconds!=null||o.seconds!=null?(o.delay_seconds??o.seconds)+" 秒":(o.amount??"待填写")+" "+({hours:"小时",minutes:"分钟",seconds:"秒"}[o.unit]||"分钟"))+(o.then_actions?.length?" 后 "+seq(o.then_actions):"");
      if(kind==="parallel"||kind==="action_group")return (kind==="parallel"?"并行":"依次")+"（"+seq(o.actions)+"）";
      if(kind==="notify")return "通知："+(o.title||"未命名");
      if(kind==="wait_state")return "等待 "+display(o)+"（最长 "+(o.timeout_seconds||30)+" 秒）";
      if(["condition","branch","wait_until"].includes(kind)){
        const yes=seq(o.then_nodes||o.then_actions),no=seq(o.else_nodes||o.else_actions);
        return (kind==="wait_until"?"等待 ":"若 ")+describe(o.wait_condition||o.condition)+(yes?" 则 "+yes:"")+
          (no?"，否则 "+no:o.on_false==="stop"?"，否则停止":"");
      }
      if(kind==="execute_scene"||kind==="scene"||o.kind==="scene")return "执行「"+((catalog.scenes||[]).find(s=>s.id===o.scene_id)?.name||"待选场景")+"」";
      if(kind==="cancel_task")return "取消延时任务";
      if(kind==="device_online"||kind==="device_offline")return name(o.device_id)+(kind==="device_online"?"上线":"离线");
      if(kind==="device_on"||kind==="device_off")return (kind==="device_on"?"开启":"关闭")+name(o.device_id)+(o.device_id==="purifier"?"加热":"");
      return display(o)+(o.operator==="STATE_DURATION"?" 持续 "+(o.duration_seconds||0)+" 秒":"");
    }
    function target(o,mode,deviceOnly=false,comparing=false){
      const action=o.action_type||o.type;
      const ds=available(mode).filter(x=>mode!=="write"||!deviceOnly||
        (x.device_id!=="purifier"&&(!x.actions?.length||x.actions.includes(action))&&
          (props(x,mode).some(p=>["on","power"].includes(p.key))||action==="device_off"))),d=ds.find(x=>x.device_id===o.device_id);
      const menu=select(o,"device_id","设备",ds.map(x=>({value:x.device_id,label:x.name})),()=>{o.property=null;o.value=null;if(comparing)o.operator="EQ"});
      if(deviceOnly)return menu+(mode==="write"&&o.device_id==="purifier"?"<small>请改用「设置属性 → 加热」，核对后再保存。</small>":"");
      const ps=props(d,mode).filter(p=>![o.type,o.action_type].includes("device_set_mode")||p.key==="mode"),p=ps.find(x=>x.key===o.property);
      if(comparing)o.operator??="EQ";
      const multi=["IN","NOT_IN","BETWEEN"].includes(o.operator);
      const ops=asList(comparing===true?operators:comparing||{}).filter(x=>p?.type==="number"||["EQ","NE","IN","NOT_IN","STATE_DURATION",o.operator].includes(x.value));
      const opts=options(p);
      if(multi)checks.push(()=>{
        if(!Array.isArray(o.value)||!o.value.length||o.value.some(v=>v===""||Number.isNaN(v)))throw Error("请正确填写多个目标值，以逗号分隔");
        if(o.operator==="BETWEEN"&&(o.value.length!==2||o.value[0]>o.value[1]))throw Error("区间需填写下限与上限两项，且下限不得大于上限");
      });
      let value;
      if(opts.length)value=select(o,"value",multi?"目标值（多选）":"目标值",opts,null,multi);
      else if(multi)value=input(o,"value",o.operator==="BETWEEN"?"下限、上限（逗号分隔）":"目标值（逗号分隔）","text","required",v=>v.split(/[,，]/).map(x=>p?.type==="number"&&x.trim()?Number(x):x.trim()));
      else value=input(o,"value",p?.unit?"数值 · "+p.unit:"目标值",p?.type==="number"?"number":"text","required "+
        ["min","max","step"].filter(k=>Number.isFinite(p?.[k])).map(k=>k+'="'+p[k]+'"').join(" ")+(p?.step?"":' step="any"'));
      return menu+select(o,"property",mode==="write"?"控制属性":"状态属性",ps.map(x=>({value:x.key,label:x.label})),()=>{o.value=null;if(comparing)o.operator="EQ"})
        +(comparing?select(o,"operator","比较方式",ops,()=>o.value=null):"")+value;
    }
    const scene=o=>select(o,"scene_id","智能场景",(catalog.scenes||[]).map(s=>({value:s.id,label:s.name})));
    const notify=(o,key)=>fields(input(o,"title","通知标题","text","required maxlength=60"),select(o,key,"发送时机",events))+input(o,"message","内容","text","maxlength=300");
    const valid=()=>{
      if(![...ctx.root.querySelectorAll("input,select,textarea")].every(el=>el.reportValidity()))return false;
      checks.forEach(check=>check());
      return true;
    };
    return {bind,button,block,table,row,input,number,fields,check,days,select,render,target,name,scene,notify,display,reorder,result,message,valid,props,known,linked,links,describe,paint:()=>paint(),sync:()=>paint(true)};
  }
  window.pcPlanner={planner,matches,references,dt,url};

  pages.rules=async ctx=>{
    const {get,send,root,go,esc:e,confirm,toast,panel,id,query}=ctx;
    const api="/api/automations";
    const editor=window.SceneEditor;
    let [rules,cap]=await Promise.all([get(api),get(api+"/capabilities")]);
    if(!ctx.current())return;
    const {bind,button:b,table,row,input,number,fields,check,days,select,render,target,name,scene,notify,describe:say,links,reorder,result,message,valid,props,paint,block,sync}=planner(ctx,cap);
    const progress=window.AdminGrid.jobs(ctx,["automation.*"]);
    let reload;
    const device=query.get("device"), ids=new Set();
    const triggers={device_state:"状态变化",sensor_value:"传感数值",device_online:"设备上线",device_offline:"设备离线",time:"指定时间",schedule:"周期时间"};
    const actions={device_set_value:"设置属性",device_on:"开启设备",device_off:"关闭设备",device_set_mode:"设置模式",execute_scene:"执行场景",delay:"延时执行",condition:"条件分支",wait_until:"等待条件",action_group:"动作组",parallel:"并行执行",cancel_task:"取消延时",notify:"通知"};
    const urlFor=r=>api+"/"+url(r.automation_id);
    const names=r=>(r.triggers||[]).map(x=>x.device_id?name(x.device_id):x.at_time).join(" / ");
    const preview=r=>editor.preview(r,say,cap);
    async function trace(r){
      const path=api+"/logs/list?limit=100&automation_id="+url(r.automation_id);
      const logs=await get(path);
      if(!ctx.current())return;
      let off;
      const box=panel("执行过程 · "+r.name,traceHtml(r,logs),{wide:true,onClose:()=>off?.()});
      progress.panel(box);
      off=ctx.live?.watch({events:["automation.*"],seconds:30,run:async({signal,events=[],initial})=>{
        if(initial||!box.isConnected||events.length&&events.every(x=>x.resource_id&&x.resource_id!==r.automation_id))return;
        const data=await ctx.live.read(path,{signal});
        if(ctx.current()&&!signal.aborted&&box.isConnected)window.AdminGrid.patch(box,traceHtml(r,data));
      }});
    }
    function traceHtml(r,logs){
      const stages={trigger:"触发",condition:"条件判断",manual_override:"手动接管",ownership:"控制权",action:"执行动作",readback:"回读",notify:"通知",delay_create:"建立延时",delay_fire:"延时执行",delay_cancel:"取消延时",exit:"退出",error:"异常"};
      const batches=new Map();
      for(const x of logs){
        if(x.automation_id!==r.automation_id)continue;
        const key=x.execution_id||Symbol();
        if(!batches.has(key))batches.set(key,[]);
        batches.get(key).push(x);
      }
      return `<div class="pc-stack">${progress.label(r.automation_id)}<p class="pc-muted">最近 100 条阶段记录，按执行编号分组。无编号的记录单独显示，时间不用于推断归属。</p>
        ${[...batches.values()].map((batch,i)=>`<details data-sync="${e(batch[0].execution_id||batch[0].log_id||i)}" ${i?"":"open"}><summary>批次 ${i+1} · ${dt(batch[0].created_at)} · ${batch.length} 项
          ${batch.some(x=>x.status==="failed")?ctx.badge("有失败","red"):""}</summary>
          ${table(["时间","阶段","设备","状态","过程与原因"],batch.reverse().map(x=>row([dt(x.created_at),stages[x.phase]||"其他",e(x.device_id?name(x.device_id):"—"),
          result(x.status),message(x.summary)+"<small class='plan-trace'>"+e(editor?.logText(x)||"")+"</small>"])))}</details>`).join("")||"暂无执行记录"}</div>`;
    }
    const mutate=async(path,body={},method="POST",question)=>{
      if(question&&!await confirm(question))return;
      const r=await send(path,body,method);
      if(!ctx.current())return;
      toast(path.endsWith("/run")?"执行返回："+(status[r.status]||"请核实执行记录"):"操作已提交");
      await reload();
    };
    async function simulate(r){
      const res=await send(urlFor(r)+"/simulate");
      const check=v=>v===true?"符合":v===false?"不符合":"未提供";
      if(ctx.current())panel("模拟执行",`<div class="pc-stack"><strong>条件匹配：${check(res.would_execute)} · ${r.enabled?"规则已启用":"规则处于停用状态"}</strong>
        <p>${e(preview(r))}</p>
        <div>触发：${check(res.triggers_matched)} · 附加条件：${check(res.conditions_matched)}</div>
        ${(res.trigger_details||[]).map(t=>"<p>"+check(t.matched)+" · "+message(t.detail)+"</p>").join("")}
        ${res.condition_trace?"<p>"+message(res.condition_trace)+"</p>":""}
        <h3>预计动作</h3><ol>${(res.planned_steps||[]).map(s=>"<li>"+message(s.summary)+"</li>").join("")}</ol>
        ${[...(res.validation?.errors||[]),...(res.validation?.warnings||[])].map(x=>"<p>"+message(x.message)+"</p>").join("")}
        <small>仅读取状态，不发送控制指令；模拟匹配不代表设备已执行。</small></div>`,{wide:true});
    }
    async function merge(){
      if(ids.size<2||ids.size>6)return toast("请选择 2 至 6 条规则",true);
      const payload={rule_ids:[...ids]};
      const pv=await send(api+"/merge/preview",payload);
      if(!ctx.current())return;
      if(!pv.eligible)return panel("不可合并",message((pv.reasons||[]).join("；")));
      await mutate(api+"/merge/apply",payload,"POST","合并为「"+pv.merged_rule.name+"」？原规则将暂停并取消挂起任务。"+(pv.window_warnings||[]).join("；"));
    }
    function order(i,inc){
      const order=rules.map(r=>r.automation_id);
      order.splice(i+inc,0,order.splice(i,1)[0]);
      return mutate(api+"/reorder",{ordered_ids:order});
    }
    if(!id){
      let [summary,merges]=await Promise.all([get(api+"/status/summary"),get(api+"/merges")]);
      const filter={q:"",enabled:"all",category:"",source:device||"",risk:"all"};
      const lookup=(cap.devices||[]).map(d=>({value:d.device_id,label:d.name}));
      const labelFor=r=>[r.name,r.description,r.category,...lookup.filter(d=>matches(r,d.value)).map(d=>d.label)].join(" ").toLowerCase();
      let searchable=rules.map(labelFor);
      const templates=(cap.semantics?.templates||[]).filter(t=>t.rule);
      function list(){
        const groups=new Set(rules.map(r=>r.category||"通用"));
        if(filter.category)groups.add(filter.category);
        const categories=[{label:"全部分组",value:""},...Array.from(groups,label=>({value:label,label}))];
        const items=rules.filter(r=>matches(r,filter.source)&&(!filter.category||filter.category===(r.category||"通用"))&&(filter.enabled==="all"||r.enabled===(filter.enabled==="yes"))
          &&(filter.risk==="all"||(filter.risk==="conflict"?r.conflicts?.length:r.stats?.failed_count>0)));
        return block("规则管理",`<div class="pc-toolbar">${input(filter,"q","搜索规则","search",'placeholder="名称、分组或设备"')}${select(filter,"enabled","状态",{all:"全部状态",yes:"已启用",no:"已停用"})}
          ${select(filter,"source","关联设备",[{value:"",label:"全部设备"},...lookup])}
          ${select(filter,"category","分组",categories)}
          ${select(filter,"risk","关注项",{all:"全部",conflict:"存在冲突",failed:"曾执行失败"})}
          ${b("重置",()=>{if(device)return go("rules");ids.clear();Object.assign(filter,{q:"",enabled:"all",category:"",source:"",risk:"all"});paint()})}${b("合并所选",merge)}${b("执行记录",()=>go("executions"))}
        </div><div id="rulesGrid">${table(["选择","规则名称","触发来源","优先级","上次执行","状态","操作"],items.map(r=>{
          const path=urlFor(r),i=rules.indexOf(r);
          return row([
            `<input type="checkbox" data-rule-index="${i}" aria-label="选择 ${e(r.name)}" ${ids.has(r.automation_id)?"checked":""} data-plan="${bindId(r)}">`,
            `<strong>${e(r.name)}</strong><small>${e(r.category||"通用")} · 执行 ${e(String(r.stats?.run_count??"—"))} 次</small>`+
            (r.conflicts?.length?b(r.conflicts.length+" 项冲突",()=>panel("冲突提示",r.conflicts.map(message).join("<br>"))):""),
            e(names(r)),e(String(r.priority??"—")),dt(r.last_triggered_at)+"<br>"+result(r.pending_tasks?.length?"waiting_delay":r.last_status)+progress.label(r.automation_id),ctx.badge(r.enabled?"已启用":"已停用",r.enabled?"green":"gray"),
            '<div class="plan-ops">'+b("编辑",()=>go("rules/"+url(r.automation_id)))+b("模拟",()=>simulate(r))+b(r.enabled?"停用":"启用",()=>mutate(path,{enabled:!r.enabled,expected_version:r.version},"PUT",r.enabled?"停用此规则并取消其延时任务？":"启用此自动化规则？"))
            +b("更多",()=>{extra=extra===r.automation_id?null:r.automation_id;paint()})+"</div>"+
            (extra===r.automation_id?'<div class="plan-ops">'+b("立即执行",()=>mutate(path+"/run",{},"POST","将绕过触发与附加条件，实际执行「"+r.name+"」。是否继续？"),"danger")
              +b("复制",()=>mutate(path+"/duplicate"))+b("上移",()=>order(i,-1),"",!i||rules[i-1].priority!==r.priority)+b("下移",()=>order(i,1),"",i===rules.length-1||rules[i+1].priority!==r.priority)
              +b("关联",()=>panel("规则关联",`<div class="pc-stack"><p>${e(preview(r))}</p><h3>关联设备</h3>${links(r)}
                <h3>规则关系</h3><p>${(r.relationships||[]).map(x=>message(x.message)).join("<br>")||"无关联规则"}</p></div>`,{wide:true}))
              +b("执行过程",()=>trace(r))
              +b("删除",()=>mutate(path,{},"DELETE","永久删除此规则并取消延时任务？"),"danger")+"</div>":"")
          ],r.automation_id);
        }))}</div>`,`<small>共 ${rules.length} 条 · 启用 ${rules.filter(r=>r.enabled).length} 条 · 延时中 ${(summary.pending_tasks||[]).length} 项</small>`+b("新建规则",()=>go("rules/new"+(filter.source?"?device="+url(filter.source):"")),"primary"))+
          (templates.length?block("规则模板",'<div class="plan-ops">'+templates.map(t=>b(t.name,()=>go("rules/new?template="+url(t.id)))).join("")+"</div>"):"")+
          block("待处理延时",table(["关联规则","设备","计划时间","操作"],(summary.pending_tasks||[]).filter(t=>matches(t,filter.source)).map(t=>{
            const prefix=api+"/tasks/"+url(t.task_id);
            return row([e(rules.find(r=>r.automation_id===t.automation_id)?.name||"—"),e(name(t.device_id)),dt(t.scheduled_at),
              b("延长 5 分钟",()=>mutate(prefix+"/extend",{extend_seconds:300},"POST","延长 5 分钟？"))+b("取消",()=>mutate(prefix+"/cancel",{},"POST","取消该延时任务？"),"danger")],t.task_id);
          })))+
          (merges.length?block("已合并规则",table(["名称","合并时间","操作"],merges.map(m=>row([e(m.merged_rule_name),dt(m.created_at),b("撤销合并",()=>mutate(api+"/merge/"+url(m.merge_id)+"/revert",{},"POST","恢复原规则启用状态，删除合并规则？"))])))):"");
      }
      let extra;
      const bindId=r=>bind(n=>n.checked?ids.add(r.automation_id):ids.delete(r.automation_id));
      render(list,()=>{
        const boxes=[...root.querySelectorAll("#rulesGrid [data-rule-index]")];
        for(const n of boxes){
          n.closest("tr").hidden=!searchable[n.dataset.ruleIndex].includes(filter.q.trim().toLowerCase());
          if(n.closest("tr").hidden)n.checked=false;
        }
        ids.clear();
        for(const n of boxes)if(n.checked)ids.add(rules[n.dataset.ruleIndex].automation_id);
        const grid=root.querySelector("#rulesGrid");
        grid.querySelector("[data-no-match]")?.remove();
        if(boxes.length&&!boxes.some(n=>!n.closest("tr").hidden))grid.insertAdjacentHTML("beforeend",'<div class="pc-empty" data-no-match>无匹配规则</div>');
      });
      reload=progress.watch(async(read,current,events)=>{
        const structure=!events.length||events.some(x=>!/^automation\.(log|finished)$/.test(x.event_type));
        const next=await Promise.all([read(api),read(api+"/status/summary"),structure?read(api+"/merges"):merges]);
        if(!current()||JSON.stringify(next)===JSON.stringify([rules,summary,merges]))return;
        [rules,summary,merges]=next;
        searchable=rules.map(labelFor);
        sync();
      });
      return;
    }

    const existing=id==="new"?null:rules.find(r=>r.automation_id===id);
    if(id!=="new"&&!existing)throw Error("规则不存在");
    let conflict="",last=existing;
    const remote=()=>existing?progress.label(id)+(conflict?e(conflict):"线上最近状态："+result(last.pending_tasks?.length?"waiting_delay":last.last_status)):"";
    progress.watch(async(read,current)=>{
      const rows=await read(api);
      if(!current())return;
      rules=rows;
      if(!existing)return;
      last=rules.find(r=>r.automation_id===id);
      conflict=!last?"规则已删除，草稿已保留":last.version!==existing.version||last.enabled!==existing.enabled?"规则已在其他页面更新，草稿已保留，请重新核对":"";
      window.AdminGrid.patch(root.querySelector("[data-remote]"),remote());
    });
    const blankTrigger=()=>({type:"device_state",device_id:device||null,operator:"EQ",on_enter_only:true});
    let endMode="protected";
    const newAction=(type,ending=false)=>{
      if(!type.startsWith("device_"))return {type};
      const action={type,device_id:device};
      if(endMode==="protected")action[ending?"require_ownership":"claim_ownership"]=true;
      return action;
    };
    const template=id==="new"?(cap.semantics?.templates||[]).find(t=>t.id===query.get("template")):null;
    const draft=existing?structuredClone(existing):{name:"",description:"",category:"通用",priority:50,triggers:[blankTrigger()],actions:[newAction("device_set_value")],...structuredClone(template?.rule||{}),enabled:false};
    draft.execution_policy={cooldown_seconds:5,timeout_seconds:15,max_retries:1,overlap_policy:"ignore",respect_manual_override:true,ownership_tracking:true,...draft.execution_policy};
    const policy=draft.execution_policy;
    if(existing||template)endMode=editor.inspect(draft,cap).mode;
    const exit={enabled:false,verify_real_state:true,cancel_delayed_tasks:true,triggers:[],actions:[],...draft.exit_conditions};
    if(draft.exit_conditions)draft.exit_conditions=exit;
    const group=()=>({operator:"AND",children:[]});
    const blankWindow=()=>({name:"生效时段",enabled:true,start_time:"21:00",end_time:"06:00"});
    const add=(items,o)=>{items.push(o);paint()};
    const subtitle=(label,tools)=>`<div class="plan-head"><strong>${e(label)}</strong>${tools||""}</div>`;
    const wrap=body=>'<div class="plan-node">'+body+"</div>";
    const reset=(o,fields)=>{Object.keys(o).forEach(k=>{if(k!=="id")delete o[k]});Object.assign(o,fields)};
    const timeControls=w=>fields(input(w,"start_time","开始","time","required"),input(w,"end_time","结束（可跨午夜）","time","required"),
      input(w,"date_start","生效日期","date"),input(w,"date_end","截止日期","date"))+days(w)+
      '<div data-time-bar aria-hidden="true"></div>';
    function drawWindows(){
      const minutes=t=>{const [h,m]=t.split(":");return Number(h)*60+Number(m)};
      const range=(x,to)=>'<rect x="'+x+'" width="'+(to-x)+'" height="8"/>';
      root.querySelectorAll("[data-time-bar]").forEach(bar=>{
        const times=bar.previousElementSibling.previousElementSibling;
        const start=minutes(times.querySelector("[name=start_time]").value);
        const end=minutes(times.querySelector("[name=end_time]").value);
        const disabled=bar.closest(".plan-node").querySelector("input[name=enabled]")?.checked===false;
        bar.innerHTML=!Number.isFinite(start+end)||disabled?"":'<svg class="plan-clock" viewBox="0 0 1440 8" preserveAspectRatio="none">'+
          (start<end?range(start,end):range(0,end)+range(start,1440))+'</svg><div class="plan-hours"><span>0 时</span><span>6 时</span><span>12 时</span><span>18 时</span><span>24 时</span></div>';
      });
    }
    function windows(o){
      if(!o.time_windows?.length){
        return timeControls(o)+b("增加时段",()=>{
          const {start_time,end_time,weekdays,date_start,date_end}=o;
          o.time_windows=[{...blankWindow(),start_time,end_time,weekdays,date_start,date_end},blankWindow()];paint();
        });
      }
      return o.time_windows.map((w,i)=>wrap(subtitle("时段 "+(i+1),reorder(o.time_windows,i,1))+fields(input(w,"name","名称","text","maxlength=40"),check(w,"enabled","启用"))+timeControls(w))).join("")+b("增加时段",()=>add(o.time_windows,blankWindow()));
    }
    function conditions(o){
      if(o.operator==="TIME_RANGE")return windows(o);
      if(!["AND","OR","NOT"].includes(o.operator))return fields(target(o,"condition",false,{...operators,STATE_DURATION:"状态持续"}),
          o.operator==="STATE_DURATION"?number(o,"duration_seconds","持续秒数",1,86400):"");
      const kids=o.children||=[];
      const tools=(!kids.length||o.operator!=="NOT")?'<div class="plan-ops">'+b("＋ 条件",()=>add(kids,{operator:"EQ"}))
        +b("＋ 时段",()=>add(kids,{operator:"TIME_RANGE",time_windows:[blankWindow()]}))+b("＋ 分组",()=>add(kids,group()))+"</div>":"";
      return select(o,"operator","匹配方式",kids.length>1?{AND:"全部满足",OR:"任一满足"}:{AND:"全部满足",OR:"任一满足",NOT:"不满足"})+
        kids.map((x,i)=>wrap(subtitle(x.operator==="TIME_RANGE"?"生效时段":"条件 "+(i+1),reorder(kids,i))+conditions(x))).join("")+tools;
    }
    function optionalCondition(owner,key){
      return owner[key]?conditions(owner[key])+b("移除整组条件",()=>{
        owner[key]=null;paint();
      },"danger"):b("添加条件",()=>{owner[key]=group();paint()});
    }
    function triggerRows(items){
      return items.map((t,i)=>wrap(subtitle("触发 "+(i+1),reorder(items,i))+fields(select(t,"type","触发方式",triggers,type=>reset(t,{...blankTrigger(),type})),
        ["time","schedule"].includes(t.type)?input(t,"at_time","执行时间","time","required"):target(t,"trigger",["device_online","device_offline"].includes(t.type),true))+
        (["time","schedule"].includes(t.type)?days(t):check(t,"on_enter_only","仅在进入目标状态时触发")))).join("")+
        b("＋ 触发事件",()=>add(items,blankTrigger()));
    }
    function actionParams(a,ending){
      const branch=(items,label,max)=>actionRows(items,label,max,ending);
      switch(a.type){
        case "execute_scene":return scene(a);
        case "delay":return number(a,"delay_seconds","延时（秒）",1,86400)+actionRows(a.then_actions||=[],"到期执行",Infinity,true);
        case "wait_until":return number(a,"timeout_seconds","等待上限（秒）",1,3600)+conditions(a.wait_condition||=group())+branch(a.then_actions||=[],"满足时执行")+branch(a.else_actions||=[],"超时时执行");
        case "condition":return conditions(a.condition||=group())+branch(a.then_actions||=[],"满足时执行")+branch(a.else_actions||=[],"否则执行");
        case "action_group":case "parallel":return branch(a.actions||=[],"组内动作",a.type==="parallel"?4:Infinity);
        case "cancel_task":return select(a,"target_automation_id","取消哪条规则的延时",rules.map(r=>({value:r.automation_id,label:r.name})))+input(a,"cancel_reason","取消原因");
        case "notify":a.notify_event??="always";return notify(a,"notify_event");
        default:return fields(target(a,"write",["device_on","device_off"].includes(a.type)))+
          fields(check(a,"skip_if_already_active","已达目标时跳过"),check(a,"claim_ownership","记录本场景改变的状态"),check(a,"require_ownership","仅恢复本场景改变的状态"));
      }
    }
    function actionRows(items,title,max=Infinity,ending=false){
      return subtitle(title,b("＋ 动作",()=>add(items,newAction("device_set_value",ending)),"",items.length>=max))+items.map((a,i)=>wrap(subtitle("步骤 "+(i+1),reorder(items,i))
        +select(a,"type","动作类型",actions,type=>reset(a,newAction(type,ending)))+actionParams(a,ending)
        +(!a.type.startsWith("device_")&&(a.claim_ownership||a.require_ownership)
          ?b("移除此步骤错位的控制权标志",()=>{a.claim_ownership=a.require_ownership=false;paint()}) : ""))).join("");
    }

    function chooseMode(mode){
      if(mode==="keep"){
        // Delays can carry nested branches, notifications or other non-device work.
        // Require an explicit edit rather than deleting those branches implicitly.
        if(editor.inspect({...draft,exit_conditions:null},cap).mode!=="keep"){
          return toast("请先逐项移除延时中的设备动作，其余步骤不会被自动删除。",true);
        }
        if(draft.exit_conditions)exit.enabled=false;
      }
      if(mode==="protected")editor.protect(draft,cap);
      endMode=mode;
      paint();
    }
    function ending(){
      const buttons=Object.entries(editor.choices).map(([key,label])=>
        `<button type="button" class="pc-btn" aria-pressed="${key===endMode}" data-end-mode="${key}" data-plan="${bind(()=>chooseMode(key))}">${e(label)}</button>`).join("");
      return '<div class="plan-strategy" role="group" aria-label="场景结束后如何处理">'+buttons+"</div><small>"+e(editor.guidance[endMode])+"</small>"+
        check(policy,"respect_manual_override","手动操作优先（推荐）")+"<small>"+e(editor.manualHelp)+"</small>"+
        (endMode==="keep"?"":check(exit,"enabled","满足退出条件时结束",()=>draft.exit_conditions=exit))+
        (exit.enabled?fields(check(exit,"verify_real_state","复核设备状态"),check(exit,"cancel_delayed_tasks","取消延时"))+
          triggerRows(exit.triggers)+optionalCondition(exit,"conditions")+actionRows(exit.actions,"结束动作",Infinity,true):"");
    }

    function prepare(o,rootCondition){
      if(!o||typeof o!=="object")return;
      if(o.date_start&&o.date_end&&o.date_start>o.date_end)throw Error("生效日期不能晚于截止日期");
      if(["parallel","action_group"].includes(o.type)&&!o.actions?.length)throw Error("请至少添加一项组内动作");
      if(o.type==="parallel"&&o.actions?.length>4)throw Error("并行动作最多四项，请拆分执行");
      if(["AND","OR","NOT"].includes(o.operator)&&!o.children?.length&&o!==rootCondition)throw Error("请补充空分组内的条件或移除分组");
      if(o.type==="delay"){
        if(!o.then_actions?.length)throw Error("请补充延时到期的执行动作");
        const first=o.then_actions[0];
        if(!o.id&&!o.device_id&&first.device_id&&o.then_actions.length===1){
          o.device_id=first.device_id;o.property=first.property;
        }
      }
      Object.values(o).forEach(child=>prepare(child,rootCondition));
    }
    async function validate(save){
      if(save&&conflict)return toast(conflict,true);
      if(!valid())return;
      if(!draft.name.trim()||!draft.triggers.length||!draft.actions.length)return toast("请填写规则名称、触发来源和动作",true);
      const payload=editor.payload(draft,existing);
      const risk=editor.inspect(payload,cap);
      if(risk.errors.length)return toast(risk.errors[0],true);
      prepare(payload,payload.conditions);
      const res=await send(api+"/validate",{...payload,automation_id:existing?.automation_id});
      if(!ctx.current())return;
      const msgs=[...new Set([...res.errors.map(x=>x.message),...risk.warnings,...res.warnings.map(x=>x.message)])];
      const report=root.querySelector("#ruleCheck");
      report.textContent=msgs.join("；")||"未发现冲突";
      report.dataset.risk=res.errors.length?"error":msgs.length?"warn":"clear";
      report.scrollIntoView({block:"nearest"});
      if(!save||!res.valid)return;
      if(conflict)return toast(conflict,true);
      if(!await confirm((msgs.length?msgs.join("；")+"。":"")+(draft.enabled?"保存并启用规则？设备可能按条件执行。":"保存为停用规则？")))return;
      await send(existing?urlFor(existing):api,payload,existing?"PUT":"POST");
      if(ctx.current()){toast("规则已保存");go("rules")}
    }
    const palette={search:""};
    function library(){
      return input(palette,"search","搜索可用设备","search",'placeholder="设备或房间"')+
        (cap.devices||[]).map(d=>`<section data-source><strong>${e(d.name)}</strong><small>${e(d.room||"未分组")}</small>
          <div class="plan-ops">${props(d,"trigger").length?b("设为触发",()=>add(draft.triggers,{...blankTrigger(),device_id:d.device_id})):""}
          ${props(d,"write").length?b("添加动作",()=>add(draft.actions,{...newAction("device_set_value"),device_id:d.device_id})):""}</div>
          <small>${e((d.properties||[]).slice(0,6).map(x=>x.label).join(" · "))}</small></section>`).join("");
    }
    let activeNode=0;
    function inspect(){
      const nodes=root.querySelectorAll("#planFlow .plan-node");
      const current=nodes[activeNode]||nodes[0];
      const focus=root.querySelector("#ruleFocus");
      if(!current){focus.textContent="选择流程节点查看参数";return}
      nodes.forEach(n=>n.classList.toggle("plan-current",n===current));
      focus.textContent=current.closest(".pc-box").querySelector("h2").textContent+" · "+current.querySelector("strong").textContent;
      for(const el of current.querySelectorAll(".pc-field :is(select,input)")){
        if(el.closest(".plan-node")!==current)continue;
        const link=document.createElement("button");
        link.type="button";
        const value=el.tagName==="SELECT"?[...el.selectedOptions].map(n=>n.textContent).join("、"):el.value;
        link.textContent=el.closest("label").firstChild.textContent+"　"+(value||"待填写");
        link.onclick=()=>el.focus();
        focus.append(link);
      }
    }
    ctx.on(root,"focusin",ev=>{
      const node=ev.target.closest("#planFlow .plan-node");
      if(node){
        activeNode=[...root.querySelectorAll("#planFlow .plan-node")].indexOf(node);
        inspect();
      }
    });
    render(()=>`
      <div class="pc-box pc-toolbar">${input(draft,"name","规则名称","text",'required maxlength=80 placeholder="输入规则名称"')}
        ${input(draft,"category","分组","text","maxlength=24")}${number(draft,"priority","优先级",0,100)}
        ${check(draft,"enabled","启用规则")}
        <div class="plan-push"></div>${b("检查冲突",()=>validate(false))}${b("保存规则",()=>validate(true),"primary")}</div>
      <div class="plan-layout">
        <div data-plan-scroll>${block("设备与能力",library())}</div>
        <div data-plan-scroll class="pc-stack" id="planFlow">
          ${block("01　触发事件",triggerRows(draft.triggers))}
          ${block("02　生效时间与附加条件",optionalCondition(draft,"conditions"),b("＋ 生效时段",()=>{
            if(draft.conditions?.operator!=="AND")draft.conditions={operator:"AND",children:draft.conditions?[draft.conditions]:[]};
            add(draft.conditions.children,{operator:"TIME_RANGE",time_windows:[blankWindow()]});
          }))}
          ${block("03　执行动作",actionRows(draft.actions,"按顺序执行"))}
          ${block("04　场景结束后如何处理",ending())}
        </div>
        <div data-plan-scroll class="pc-stack">
          ${block("规则预览",'<p id="rulePreview"></p><div id="ruleCheck" role="status"></div><div data-remote>'+remote()+'</div>')}
          ${block("当前节点参数",'<div id="ruleFocus"></div>')}
          ${block("执行策略",fields(number(policy,"cooldown_seconds","冷却秒数",0,3600),number(policy,"timeout_seconds","超时秒数",3,120),
            number(policy,"max_retries","重试次数",0,3),select(policy,"overlap_policy","并发策略",{ignore:"忽略",restart:"重新开始"}))+
            check(policy,"ownership_tracking","跟踪设备控制权")+input(draft,"description","规则说明","text","maxlength=300"))}
        </div>
      </div>`,()=>{
        inspect();
        drawWindows();
        root.querySelector("#rulePreview").textContent=preview(draft);
        const risk=editor.inspect(draft,cap),report=root.querySelector("#ruleCheck");
        report.textContent=[...risk.errors,...risk.warnings].join("；")||"保存前会校验冲突";
        report.dataset.risk=risk.errors.length?"error":risk.warnings.length?"warn":"clear";
        root.querySelectorAll("[data-source]").forEach(n=>n.hidden=!n.textContent.toLowerCase().includes(palette.search.toLowerCase()));
      });
  };
})();
