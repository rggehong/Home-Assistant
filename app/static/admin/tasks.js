(() => {
  "use strict";
  const pages=window.AdminPages ||= {};
  const kinds={once:"单次",countdown:"倒计时",daily:"每天",workdays:"工作日",weekends:"周末",weekly:"指定星期"};
  const nodeNames={device_action:"控制设备",scene:"智能场景",delay:"等待时长",wait_state:"等待状态",condition:"检查条件",branch:"条件分支",parallel:"并行控制",notify:"发送通知"};
  const ops={device_set_value:"设置属性",device_on:"开启设备",device_off:"关闭设备",device_set_mode:"设置模式"};
  const api="/api/timers",legacy="/api/schedules";
  const legacyIds={tv:"sony-living-tv",plug:"mijia-plug-3",aupu:"aupu-q360a-pro"};
  const localISO=(s,tz)=>{
    if(!s)return "";
    const f=new Intl.DateTimeFormat("sv-SE",{timeZone:tz,year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"});
    return f.format(new Date(s)).replace(" ","T");
  };

  pages.schedules=pages.workflows=async ctx=>{
    const {planner,matches,dt,url}=window.pcPlanner;
    const {get,send,root,esc:e,query,id,key,go,toast,panel,confirm}=ctx;
    const workflows=key==="workflows",device=query.get("device");
    const legacyWrite=ctx.principal?.id==="legacy";
    const [timers,catalog]=await Promise.all([get(api),get(api+"/catalog")]);
    if(!ctx.current())return;
    const {button:b,table,row,input,number,fields,check,days,select,render,target,name,scene,notify,describe,known,links,linked,reorder,result,message,valid,paint,block,sync}=planner(ctx,catalog);
    const legacyDevices=(catalog.devices||[]).filter(d=>d.device_type==="ac"||Object.hasOwn(legacyIds,d.device_id))
      .map(d=>({value:legacyIds[d.device_id]||d.device_id.replace(/^ac:/,""),label:d.name,device:d.device_id}));
    const legacyName=k=>legacyDevices.find(x=>x.value===k)?.label||"原设备";
    const card=(title,body,extra="")=>`<section class="plan-node"><div class="plan-head"><strong>${e(title)}</strong>${extra}</div>${body}</section>`;
    const textFor=x=>(x.delay_seconds?"等待 "+x.delay_seconds+" 秒后 ":"")+describe(x);
    const summarize=t=>{
      const steps=t.workflow_nodes?.length?t.workflow_nodes:t.actions||[];
      const period=t.schedule_kind==="weekly"?"周"+(t.weekdays||[]).map(n=>"一二三四五六日"[n]).join("、"):kinds[t.schedule_kind];
      const time=t.schedule_kind==="countdown"&&t.countdown_minutes?t.countdown_minutes+" 分钟后":
        t.schedule_kind==="once"&&t.formTime!=null?t.formTime.replace("T"," "):["once","countdown"].includes(t.schedule_kind)?dt(t.run_at):t.time_of_day;
      return period+" "+(time||"待设置")+(t.entry_condition?"，当 "+describe(t.entry_condition)+" 时":"")+"，"+steps.map(textFor).join(" → ")+
        (t.followup?"；"+t.followup.delay_minutes+" 分钟后 "+textFor(t.followup.action):"");
    };
    const {duration,receipt,patch,jobs}=window.AdminGrid;
    const progress=jobs(ctx,!id&&!workflows?["schedule.*","workflow.*","device.command_updated"]:["schedule.*","workflow.*"]);
    const receiptText=x=>receipt(x)==="confirmed"?"已确认":x.status==="waiting_delay"?"待续跑":x.status==="skipped"?"已跳过":"无完整回读";
    let reload;
    const route=key+(device?"?device="+url(device):"");
    const mutate=async(path,body={},method="POST",ask)=>{
      if(path.startsWith(legacy)&&!legacyWrite)return;
      if(ask&&!await confirm(ask))return;
      const r=await send(path,body,method);
      if(!ctx.current())return;
      if(path.endsWith("/run")||path.endsWith("/retry")){
        const box=panel("本次执行结果",result(receipt(r))+" · "+receiptText(r)+
          (r.error?"<p>"+message(r.error)+"</p>":"")+"<p>耗时 "+duration(r)+" · 详细记录见「运行记录」</p>"+
          (r.status==="waiting_delay"?"任务动态 "+progress.label(r.timer_id):""));
        progress.panel(box);
      }else toast("操作已提交");
      await reload();
    };
    if(!id){
      const data=read=>Promise.all([workflows?[]:read(legacy),read(api+"/followups?status=pending"),
        read(api+"/checkpoints?status=pending"),read(api+"/runs?limit=60"),read(api+"/summary")]);
      let [old,pending,checkpoints,runs,summary]=await data(path=>path.endsWith("/summary")?get(path).catch(()=>null):get(path));
      const tasks=xs=>xs.filter(t=>!!t.workflow_nodes?.length===workflows);
      let items=tasks(timers);
      const related=x=>items.some(t=>t.id===x.timer_id&&matches(t,filter.source));
      const filter={q:"",type:"all",enabled:"all",tab:"list",task:"all",state:"all",source:device||""};
      let more;
      const oldDraft={device_id:legacyDevices.find(d=>d.device===device)?.value||"",action:"off",label:"",run_at:""};
      function oldList(){
        const create=async()=>{
          if(!valid()||!oldDraft.device_id)return;
          if(!await confirm("新增一次性计划，会在指定时间操作真实设备，确认保存？"))return;
          await mutate(legacy,{...oldDraft,run_at:oldDraft.run_at+":00+08:00"});
        };
        return block("一次性开关计划",(legacyWrite?'<div class="pc-toolbar">'+
          select(oldDraft,"device_id","目标设备",legacyDevices,()=>oldDraft.action="off")+
          select(oldDraft,"action","动作",oldDraft.device_id===legacyIds.aupu?{off:"待机"}:{off:"关闭",on:"开启"})+
          input(oldDraft,"run_at","执行时间 · 北京时间","datetime-local","required")+
          input(oldDraft,"label","备注","text","maxlength=60")+b("添加计划",create,"primary",!legacyDevices.length)+'</div>':
          '<div class="pc-muted">只读权限 · 原一次性计划仅原家庭管理员可维护。</div>')+
          table(["计划名称","设备","动作","执行时间","状态","操作"],old.filter(t=>!filter.source||legacyDevices.some(d=>d.device===filter.source&&d.value===t.device_id)).map(t=>row([
            e(t.label||"定时开关"),e(legacyName(t.device_id)),t.action==="on"?"开启":"关闭",dt(t.run_at),result(t.status),
            legacyWrite&&t.status==="pending"?b("取消",()=>mutate(legacy+"/"+url(t.id),{},"DELETE","取消该计划？"),"danger"):"—"
          ],t.id))));
      }
      function queues(){
        const entries=[...pending.filter(related).map(x=>({...x,path:"followups",title:"后续动作",when:x.scheduled_at})),
          ...checkpoints.filter(related).map(x=>({...x,path:"checkpoints",title:"工作流恢复",when:x.resume_at}))];
        return block("等待中的节点",table(["任务","类型","计划时间","待执行内容","操作"],entries.map(x=>row([
          e(items.find(t=>t.id===x.timer_id)?.name||"—")+progress.label(x.timer_id),x.title,dt(x.when),
          e(x.action?textFor(x.action):(x.remaining_nodes||[]).map(textFor).join(" → ")),
          b("取消等待",()=>mutate(api+"/"+x.path+"/"+url(x.id),{},"DELETE","取消后本次后续动作将不再执行，确认？"),"danger")
        ],x.id))));
      }
      function records(){
        const sources={timer:"定时触发",manual_run:"手动执行",retry:"失败重试",followup:"延时续跑"};
        const details=x=>panel("本次执行明细",'<div class="pc-stack"><p>'+(sources[x.source]||"来源未记录")+" · 重试 "+e(String(x.retry_count||0))+" 次 · 耗时 "+duration(x)+"</p>"+
          "<p>"+dt(x.started_at)+" → "+dt(x.finished_at)+" · "+result(receipt(x))+" · "+receiptText(x)+"</p>"+
          (x.error?"<p>"+message(x.error)+"</p>":"")+table(["节点","动作或判断","结果","回读","失败原因"],(x.results||[]).map(s=>row([
          nodeNames[s.node_type]||"任务步骤",message(s.detail||textFor(s.action||s)),s.ok===true?"已处理":s.ok===false?"失败":"未知",
          ["device","device_action","parallel"].includes(s.kind||s.node_type)?s.confirmed===true?"确认":"未确认":"—",message(s.error||"—")
        ])))+"<h3>当前任务关联设备</h3>"+links(items.find(t=>t.id===x.timer_id))+"</div>",{wide:true});
        const records=runs.filter(x=>related(x)&&(filter.task==="all"||x.timer_id===filter.task)&&(filter.state==="all"||receipt(x)===filter.state));
        const times=records.map(window.AdminGrid.elapsed).filter(Number.isFinite);
        return block("最近运行记录",'<div class="pc-toolbar">'+select(filter,"task","按任务筛选",[{value:"all",label:"所有任务"},...items.filter(t=>matches(t,filter.source)).map(t=>({value:t.id,label:t.name}))])+
          select(filter,"state","执行结果",{all:"全部结果",confirmed:"已确认",unconfirmed:"未确认",completed:"流程结束",partial_success:"部分失败",waiting_delay:"等待延时",failed:"失败",skipped:"已跳过"})+
          (times.length?"<small>筛选内平均耗时 "+Math.round(times.reduce((a,b)=>a+b,0)/times.length)+" ms · 最长 "+Math.max(...times)+" ms · "+times.length+" 条有记录</small>":"")+"</div>"+
          table(["任务","执行时间","耗时","结果","回执","失败原因","操作"],records.map(x=>row([
          e(x.timer_name),dt(x.started_at),duration(x),result(receipt(x)),receiptText(x),message(x.error||"—"),
          b("明细",()=>details(x))+(["failed","partial_success"].includes(x.status)?b("重试",()=>mutate(api+"/runs/"+url(x.id)+"/retry",{},"POST","重试会重新执行设备动作，确认原指令未生效？"),"danger"):"")
        ],x.id))));
      }
      function list(){
        const rows=items.filter(t=>matches(t,filter.source)&&(filter.type==="all"||filter.type===t.schedule_kind)&&(filter.enabled==="all"||(filter.enabled==="pending"?t.enabled&&t.next_run_at:t.enabled===(filter.enabled==="yes")))).map(t=>{
          const path=api+"/"+url(t.id);
          const steps=t.workflow_nodes?.length?t.workflow_nodes:t.actions||[];
          const week=t.schedule_kind==="weekly"?" · 周"+(t.weekdays||[]).map(n=>"一二三四五六日"[n]).join("、"):"";
          const last=runs.find(x=>x.timer_id===t.id);
          const tools=b("编辑",()=>go(key+"/"+url(t.id)))+b(t.enabled?"停用":"启用",()=>mutate(path+"/toggle",{enabled:!t.enabled},"POST",t.enabled?"暂停定时任务并取消挂起的后续动作和工作流恢复？":"启用定时任务？"))
            +b("更多",()=>{more=more===t.id?null:t.id;paint()});
          return row([
            "<strong>"+e(t.name)+"</strong><small>"+(workflows?"跨设备工作流":"定时任务")+" · "+steps.length+" 步</small><small>"+e(linked(t).map(d=>d.name).join("、"))+"</small>",
            '<span class="plan-steps">'+e(steps.map(textFor).join(" → "))+"</span>",
            e((kinds[t.schedule_kind]||"—")+week)+"<small>"+e(t.time_of_day||dt(t.run_at))+"</small>",
            dt(t.last_run_at)+"<small>"+result(last&&last.status===t.last_status?receipt(last):t.last_status)+(last?" · "+duration(last):"")+"</small>"+progress.label(t.id)+
              (t.last_error?'<small>'+message(t.last_error)+'</small>':""),
            dt(t.next_run_at),ctx.badge(t.enabled?"已启用":"已停用",t.enabled?"green":"gray"),
            '<div class="plan-ops">'+tools+"</div>"+(more===t.id?'<div class="plan-ops">'+
              b("关联",()=>panel("任务关联",'<div class="pc-stack"><p>'+e(summarize(t))+"</p><h3>关联设备</h3>"+links(t)+"</div>"))+
              b("执行过程",()=>{filter.task=t.id;filter.state="all";filter.tab="records";paint()})+
              b("复制",()=>mutate(path+"/duplicate"))+b("立即执行",()=>mutate(path+"/run",{},"POST","将立即执行「"+t.name+"」，可能操作真实设备，是否继续？"),"danger")+
              b("删除",()=>mutate(path,{},"DELETE","删除任务及后续安排？"),"danger")+"</div>":"")
          ],t.id);
        });
        return block(workflows?"跨设备工作流":"计划任务",'<div class="pc-toolbar">'+input(filter,"q","搜索","search",'placeholder="名称或目标设备"')+
          select(filter,"source","关联设备",[{value:"",label:"全部设备"},...known.map(d=>({value:d.device_id,label:d.name}))],v=>{
            filter.task="all";
            oldDraft.device_id=legacyDevices.find(d=>d.device===v)?.value||"";
            oldDraft.action="off";
          })+
          select(filter,"type","周期",{all:"全部周期",...kinds})+select(filter,"enabled","状态",{all:"全部状态",yes:"已启用",no:"已停用",pending:"待执行"})+
          b("重置",()=>{if(device)return go(key);Object.assign(filter,{q:"",type:"all",enabled:"all",source:"",task:"all",state:"all"});paint()})+'</div><div id="taskGrid">'+
          table(["任务名称","目标与动作","重复周期","上次执行","下次执行","状态","操作"],rows)+"</div>",
          b(workflows?"新建工作流":"新建任务",()=>go(key+"/new"+(filter.source?"?device="+url(filter.source):"")),"primary"));
      }
      const tabs={list:workflows?"工作流列表":"任务列表",queue:"等待节点",records:"运行记录"};
      if(!workflows)tabs.legacy="一次性计划";
      const info=()=>summary&&typeof summary.scheduler_running==="boolean"?ctx.badge(summary.scheduler_running?"调度正常":"调度未就绪",summary.scheduler_running?"green":"amber")+
        '<small>全部 V2 · 已启用 '+e(String(summary.enabled_count??"—"))+" · 今日待执行 "+e(String(summary.today_pending_count??"—"))+" · 上次执行异常 "+e(String(summary.error_count??"—"))+"</small>":"";
      render(()=>'<div class="plan-tabs">'+Object.entries(tabs).map(([k,v])=>b(v,()=>{filter.tab=k;paint()},filter.tab===k?"primary":"")).join("")+info()+
        '<div class="plan-push"></div>'+b(workflows?"定时任务":"工作流管理",()=>go(workflows?"schedules":"workflows"))+'</div>'+
        ({list,legacy:oldList,queue:queues,records})[filter.tab](),
        ()=>{
          const grid=root.querySelector("#taskGrid");
          if(!grid)return;
          const rows=[...grid.querySelectorAll("tbody tr")];
          rows.forEach(tr=>tr.hidden=!tr.textContent.toLowerCase().includes(filter.q.trim().toLowerCase()));
          grid.querySelector("[data-no-match]")?.remove();
          if(!rows.some(tr=>!tr.hidden))grid.insertAdjacentHTML("beforeend",'<div class="pc-empty" data-no-match>无匹配任务</div>');
        });
      reload=progress.watch(async(read,current,events)=>{
        if(events.length&&events.every(x=>x.event_type==="device.command_updated")){
          const next=await read(legacy);
          if(current()&&JSON.stringify(next)!==JSON.stringify(old)){old=next;if(filter.tab==="legacy")sync()}
          return;
        }
        const [all,next]=await Promise.all([read(api),data(read)]);
        if(!current())return;
        const updated=tasks(all);
        const compare=(tasks,legacy,followups,checkpoints,history,stats)=>JSON.stringify([
          tasks,legacy,followups,checkpoints,history,stats?.scheduler_running,stats?.enabled_count,stats?.today_pending_count,stats?.error_count
        ]);
        if(compare(updated,...next)===compare(items,old,pending,checkpoints,runs,summary))return;
        [old,pending,checkpoints,runs,summary]=next;
        items=updated;
        sync();
      });
      return;
    }

    const existing=id==="new"?null:timers.find(t=>t.id===id);
    if(id!=="new"&&(!existing||!!existing.workflow_nodes?.length!==workflows))throw Error("未找到此类任务");
    let last=existing,conflict="";
    const remote=()=>existing?progress.label(id)+(conflict?e(conflict):"线上最近状态："+result(last.last_status)+" · 下次 "+dt(last.next_run_at)):"";
    const config=t=>JSON.stringify(["name","enabled","schedule_kind","time_of_day","weekdays","date_start","date_end","timezone",
      "actions","workflow_nodes","entry_condition","followup","misfire_policy","max_retries","run_at"].map(k=>t[k]));
    progress.watch(async(read,current)=>{
      const next=await read(api);
      if(!current())return;
      const host=root.querySelector("[data-remote]");
      if(!existing){
        host.textContent="已登记"+(workflows?"工作流":"定时任务")+"："+next.filter(t=>!!t.workflow_nodes?.length===workflows).length;
        return;
      }
      last=next.find(t=>t.id===id);
      conflict=!last?"任务已删除，草稿已保留":config(existing)!==config(last)?"任务已更新，草稿已保留，请重新核对":"";
      patch(host,remote());
    });
    const baseAction=()=>({device_id:device||null,action_type:"device_set_value"});
    const simple=()=>({kind:"device",...baseAction(),delay_seconds:0});
    const leaf=()=>({operator:"EQ"});
    const condition=()=>({operator:"AND",unknown_policy:"fail",items:[leaf()]});
    function node(type){
      switch(type){
        case "device_action":return {type,...baseAction()};
        case "delay":return {type,amount:5,unit:"minutes"};
        case "wait_state":return {type,...leaf(),timeout_seconds:30,poll_interval_seconds:3,on_timeout:"abort"};
        case "condition":return {type,condition:condition(),on_false:"stop"};
        case "branch":return {type,condition:condition(),then_nodes:[],else_nodes:[]};
        case "parallel":return {type,actions:[node("device_action"),node("device_action")]};
        case "notify":return {type,event:"always",title:"任务通知",message:""};
        default:return {type};
      }
    }
    const draft=existing?structuredClone(existing):{
      name:"",enabled:false,schedule_kind:"daily",time_of_day:"08:00",weekdays:[],timezone:"Asia/Shanghai",
      actions:workflows?[]:[simple()],workflow_nodes:workflows?[node("device_action")]:null,
      max_retries:1,misfire_policy:"skip",
    };
    const controls={useCondition:!!draft.entry_condition,useFollowup:!!draft.followup};
    const temp={run_at:localISO(draft.run_at,draft.timezone)};
    function timing(){
      const k=draft.schedule_kind;
      let details;
      if(k==="once"){
        details=input(temp,"run_at","执行时间","datetime-local","required step=1");
      }else if(k==="countdown"){
        details=number(draft,"countdown_minutes","从保存时开始计时（分钟）",1,1440);
        if(existing?.schedule_kind==="countdown"&&draft.run_at){
          details=input(draft,"countdown_minutes","重新计时（分钟，留空保留原时间）","number","min=1 max=1440")+
            '<small>原定 '+e(dt(draft.run_at))+'</small>';
        }
        details+='<div class="plan-ops">'+[10,30,60,120,240,480].map(n=>b(n>=60?n/60+" 小时":n+" 分钟",()=>{draft.countdown_minutes=n;paint()})).join("")+'</div>';
      }else{
        details=input(draft,"time_of_day","执行时间","time","required")+(k==="weekly"?days(draft,true):"")+
          fields(input(draft,"date_start","生效日期","date"),input(draft,"date_end","结束日期","date"));
      }
      return block("时间计划",input(draft,"name","任务名称","text","required maxlength=80")+
        fields(select(draft,"schedule_kind","重复周期",kinds,()=>{
          if(!draft.time_of_day)draft.time_of_day="08:00";
        }),check(draft,"enabled","启用计划"))+details+
        '<small>调度时区：'+e(draft.timezone||"Asia/Shanghai")+'</small>')+
        block("执行保护",select(draft,"misfire_policy","错过执行时间",{skip:"跳过过期任务",compensate_off:"仅补偿关闭动作"})+
          number(draft,"max_retries","失败重试上限",0,3));
    }
    function matchGroup(group){
      group.operator??="AND";
      group.unknown_policy??="fail";
      return fields(select(group,"operator","匹配方式",{AND:"全部满足",OR:"任一满足"}),
        select(group,"unknown_policy","状态未知时",{fail:"失败中止",skip:"跳过",proceed:"继续执行（谨慎）"}))+
        group.items.map((x,i)=>card("条件 "+(i+1),fields(target(x,"condition",false,true)),reorder(group.items,i,1))).join("")+
        b("＋ 条件",()=>{group.items.push(leaf());paint()},"",group.items.length>=10);
    }
    function action(o){
      return fields(select(o,"action_type","动作",ops,()=>{o.property=null;o.value=null}),
        target(o,"write",["device_on","device_off"].includes(o.action_type)));
    }
    function simpleFields(a){
      return fields(select(a,"kind","动作类别",{device:"控制设备",scene:"执行场景"},k=>{
        const delay_seconds=a.delay_seconds;
        Object.keys(a).forEach(x=>delete a[x]);
        Object.assign(a,k==="scene"?{kind:k,action_type:"execute_scene"}:simple(),{delay_seconds});
      }),number(a,"delay_seconds","执行前等待（秒）",0,300))+(a.kind==="scene"?scene(a):action(a));
    }
    function args(o){
      switch(o.type){
        case "device_action":return action(o);
        case "scene":return scene(o);
        case "delay":return fields(number(o,"amount","等待时长",1,86400),select(o,"unit","单位",{seconds:"秒",minutes:"分钟",hours:"小时"}))+
          "<small>单次延时最长 24 小时</small>";
        case "wait_state":
          o.poll_interval_seconds??=3;
          o.on_timeout??="abort";
          o.timeout_seconds??=30;
          return fields(target(o,"condition",false,true),number(o,"timeout_seconds","超时（秒）",3,300),
          number(o,"poll_interval_seconds","轮询间隔（秒）",1,15),select(o,"on_timeout","超时策略",{abort:"中止",continue:"继续",skip:"跳过"}));
        case "condition":return matchGroup(o.condition)+select(o,"on_false","不满足时",{stop:"停止执行",continue:"继续"});
        case "branch":return matchGroup(o.condition)+sequence(o.then_nodes,"条件满足",true)+sequence(o.else_nodes,"条件不满足",true);
        case "parallel":return o.actions.map((a,i)=>card("并行设备 "+(i+1),action(a),reorder(o.actions,i,2))).join("")+
          b("＋ 并行设备",()=>{o.actions.push(node("device_action"));paint()},"",o.actions.length>=4);
        case "notify":return notify(o,"event");
        default:return "此节点暂不支持修改";
      }
    }
    function sequence(list,title,nested=false){
      const max=nested?8:24;
      const options={...nodeNames};
      if(nested)delete options.branch;
      return '<div class="plan-head"><strong>'+e(title)+'</strong><small>'+list.length+" / "+max+'</small></div>'+
        list.map((o,i)=>card("步骤 "+(i+1),select(o,"type","节点类型",options,k=>{list[i]=node(k)})+args(o),reorder(list,i,nested?0:1))).join("")+
        '<div class="plan-ops">'+Object.entries(options).map(([k,v])=>b("＋ "+v,()=>{list.push(node(k));paint()},"",list.length>=max)).join("")+"</div>";
    }
    function savePayload(){
      const x=structuredClone(draft);
      const k=x.schedule_kind;
      if(!x.name.trim())throw Error("请输入任务名称");
      if(k==="weekly"&&!x.weekdays?.length)throw Error("请至少选择一天");
      if(k!=="weekly")x.weekdays=[];
      if(k!=="countdown")delete x.countdown_minutes;
      if(k==="once")x.run_at=temp.run_at;
      if(k==="countdown"&&x.countdown_minutes)x.run_at=null;
      if(["once","countdown"].includes(k)){
        x.time_of_day=null;x.date_start=null;x.date_end=null;
      }else x.run_at=null;
      if(!controls.useCondition)x.entry_condition=null;
      if(!controls.useFollowup)x.followup=null;
      return Object.fromEntries(["name","enabled","schedule_kind","time_of_day","weekdays","date_start","date_end","timezone","actions","workflow_nodes","entry_condition","followup","misfire_policy","max_retries","run_at","countdown_minutes"].map(k=>[k,x[k]]));
    }
    async function save(){
      if(conflict)return toast(conflict,true);
      if(!valid())return;
      const x=savePayload();
      if(!await confirm((existing?"修改任务将取消仍在等待的后续动作和工作流恢复。":"")+(x.enabled?"确认保存并启用「"+x.name+"」？请核对执行时间和设备动作。":"确认保存为停用任务？")))return;
      await send(existing?api+"/"+url(id):api,x,existing?"PUT":"POST");
      if(ctx.current()){toast("任务已保存");go(route)}
    }
    function templates(){
      if(!workflows||!catalog.templates?.length)return "";
      return block("工作流模板",catalog.templates.map(t=>b(t.name,async()=>{
        if(!await confirm("用模板覆盖当前步骤和执行时间？"))return;
        Object.assign(draft,{name:t.name,workflow_nodes:structuredClone(t.workflow_nodes),schedule_kind:t.schedule_kind,time_of_day:t.time_of_day,
          weekdays:t.weekdays||[],entry_condition:structuredClone(t.entry_condition||null),enabled:false});
        controls.useCondition=!!draft.entry_condition;paint();
      })).join(""));
    }
    render(()=>{
      const start=check(controls,"useCondition","检查入口条件",yes=>{if(yes)draft.entry_condition||=condition()})+
        (controls.useCondition?matchGroup(draft.entry_condition):"");
      const steps=workflows?sequence(draft.workflow_nodes,"流程步骤"):draft.actions.map((a,i)=>card("动作 "+(i+1),simpleFields(a),reorder(draft.actions,i,1))).join("")+
        b("＋ 执行动作",()=>{draft.actions.push(simple());paint()},"",draft.actions.length>=12);
      const follow=check(controls,"useFollowup","附加后续任务",yes=>{if(yes)draft.followup||={delay_minutes:30,action:simple()}})+
        (controls.useFollowup?number(draft.followup,"delay_minutes","延时（分钟）",1,720)+simpleFields(draft.followup.action):"");
      return `<div class="pc-box pc-toolbar"><strong>${existing?"编辑":"新建"}${workflows?"跨设备工作流":"定时任务"}</strong>
        <div class="plan-push"></div>${b("取消",()=>go(route))}${b("保存任务",save,"primary")}</div>
        <div class="task-layout">
        <div class="pc-stack">${timing()}${block("执行预览",'<p id="taskPreview"></p><div data-remote>'+remote()+'</div>')}${templates()}</div>
        <div class="pc-stack">${block("触发前校验",start)}${block(workflows?"工作流编排":"执行顺序",steps)}${block("后续动作",follow)}</div></div>`;
    },()=>{
      const x={...draft};
      if(!controls.useCondition)x.entry_condition=null;
      if(!controls.useFollowup)x.followup=null;
      root.querySelector("#taskPreview").textContent=summarize({...x,formTime:temp.run_at});
    });
  };
})();
