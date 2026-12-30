// Desktop-only rendering: no device writes during initialization, input or navigation.
window.AdminControls = async function AdminControls(ctx, spec) {
  "use strict";
  const {root,esc,toast,confirm,get,send,current} = ctx;
  const can=k=>ctx.can?.(k)!==false;
  const configure=can("device.configure");
  const id = spec.device_id;
  const kind = id.startsWith("ac:") ? "ac" : id;
  const endpoint = kind==="ac" ? "/api/devices/"+encodeURIComponent(id.slice(3)) : "/api/"+encodeURIComponent(id);
  const renderers = {ac, tv, aupu, plug, opple, hotata, dreame, purifier, oven, hood, tmall,
    "water-heater":heater,"xiaomi-scale":scale,"ais-light":aisLight};
  if (!Object.hasOwn(renderers,kind)) {
    root.textContent="该设备暂未开放独立控制。";return;
  }
  const h = x=>esc(String(x??"—"));
  const list = a=>Array.isArray(a)?a:[];
  const state = (x,on="开启",off="关闭")=>x===true?on:x===false?off:"未知";
  const value = (x,unit="")=>x==null?"—":String(x)+unit;
  const section = (title,body,full=false)=>body?`<div class="pc-box pc-control-box${full?" wide":""}"><h3>${h(title)}</h3>${body}</div>`:"";
  const note = text=>`<div class="pc-muted pc-control-note">${h(text)}</div>`;
  const stats = rows=>`<dl class="pc-dometrics">${rows.filter(Boolean).map(([k,v])=>`<div><dt>${h(k)}</dt><dd>${h(v)}</dd></div>`).join("")}</dl>`;
  const row = (label,content)=>`<div class="pc-dorow"><span>${h(label)}</span><div>${content}</div></div>`;
  const group = buttons=>`<div class="pc-toolbar">${buttons}</div>`;
  const buttons = new Map();
  const stops=new Set();
  let serial=0,busy=0,stopping=false,epoch=0,records=[],lastNotice="",warning=false,countdown=null,d,received,ready,timers=[],preferences={},summary={},days=90;
  // Challenge forms are created asynchronously after the main render. Their
  // bindings, unlike ordinary actions, survive passive state reconciliation.
  const auxiliary=new Map(),editing=new WeakSet();
  let building=false,latest=null,authorizedRead=false;
  const bind = fn=>{
    const key=building?String(++serial):"extra-"+auxiliary.size;
    (building?buttons:auxiliary).set(key,fn);return key;
  };
  function button(label,fn,disabled=false,active=false,cls=""){
    return `<button type="button" class="pc-btn ${cls}" data-act="${bind(fn)}" ${disabled?"disabled":""} ${active?'aria-pressed="true"':""}>${h(label)}</button>`;
  }
  function stopButton(label,why="",off=!ready){
    const markup=button(label,()=>command({action:"stop"},why),off,false,"danger");
    stops.add(String(serial));
    return markup;
  }
  const options = (pairs,v)=>pairs.map(([key,label])=>`<option value="${h(key)}" ${String(key)===String(v)?"selected":""}>${h(label)}</option>`).join("");
  function editor(label,key,input,fn,disabled=!ready,action="设置"){
    return row(label,`<form class="pc-inline" data-act="${bind(form=>fn(form.elements.namedItem(key).value))}">
      ${input}${submit(action,disabled)}</form>`);
  }
  function submit(label,disabled=false){
    return `<button type="submit" class="pc-btn" ${disabled?"disabled":""}>${h(label)}</button>`;
  }
  const pick=(key,label,pairs,v=d[key],fn=x=>change(key,x),off=!ready)=>
    editor(label,key,`<select required name="${key}" aria-label="${h(label)}" ${off?"disabled":""}>
      <option value="">请选择</option>${options(pairs,v)}</select>`,x=>{
        const pair=pairs.find(([k])=>String(k)===x); if(pair) return fn(pair[0]);
      },off);
  const numeric=(key,label,unit,min,max,step=1,v=d[key],fn=x=>change(key,x),off=!ready)=>
    editor(label,key,`<input required name="${key}" type="number" value="${h(v??"")}" min="${h(min)}" max="${h(max)}" step="${step}" aria-label="${h(label)}" ${off?"disabled":""}><span>${h(unit)}</span>`,x=>fn(Number(x)),off);
  const choices=(key,label,pairs,v=d[key],fn=x=>change(key,x),off=!ready)=>
    row(label,pairs.map(([k,name])=>button(name,()=>fn(k),off||k===v,k===v)).join(""));
  const toggle=(key,label,fn=x=>change(key,x),off=!ready,v=d[key])=>
    row(label,`<span class="pc-muted">${state(v,"已开启","已关闭")}</span>`+
      button(v?"关闭":"开启",()=>fn(!v),off||typeof v!=="boolean",v===true));
  const change=(key,v,why)=>command({[key]:v},why);
  const setup=(title,content)=>`<details class="pc-box pc-control-box wide"><summary>${h(title)}</summary>${content}</details>`;
  function form(content,fn,action,off=false){
    return `<form class="pc-control-form" data-act="${bind(node=>fn(Object.fromEntries(new FormData(node)),node))}">${content}${submit(action,off)}</form>`;
  }
  const field=(label,name,attrs="",v="")=>`<label class="pc-field">${h(label)}<input ${attrs} required name="${name}" value="${h(v)}"></label>`;
  const select=(label,name,pairs,v)=>`<label class="pc-field">${h(label)}<select required name="${name}">${options(pairs,v)}</select></label>`;

  // A stop may interrupt a pending movement. Superseded replies must not
  // overwrite its feedback. Distinct pending writes are not retried.
  async function run(node){
    if(!node||spec.suspended||!current()||!root.contains(node)||node.disabled||node.querySelector?.('button[type="submit"]:disabled'))return;
    const key=node.dataset.act,fn=buttons.get(key)||auxiliary.get(key),stop=stops.has(key);
    if(!fn||stopping||(busy&&!stop))return;
    if(stop)stopping=true;
    busy++;
    root.setAttribute("aria-busy","true");
    try{
      await fn(node);
    }catch(err){
      if(current())report(failure(err),true);
    }finally{
      if(stop)stopping=false;
      if(--busy===0&&current())root.removeAttribute("aria-busy");
    }
  }
  ctx.on(root,"click",e=>run(e.target.closest("button[data-act]")));
  ctx.on(root,"submit",e=>{e.preventDefault();run(e.target)});
  ctx.on(root,"input",e=>editing.add(e.target));
  async function load(scan=false,version=epoch){
    const previous=latest;
    const fresh=["water-heater","hood","oven"].includes(kind)?"?refresh=true":kind==="xiaomi-scale"&&scan?"?scan_seconds=4":"";
    let response;
    try{
      response=await get(endpoint+fresh);
    }catch(err){
      if(current()&&version!==epoch)return;
      if(current()&&d){
        buttons.clear();auxiliary.clear();authorizedRead=false;
        root.innerHTML=section("状态待核实",note("读取设备状态失败，已暂停控制。请稍后用顶部刷新按钮重新加载。"));
        return;
      }
      throw err;
    }
    if(!current()||version!==epoch)return;
    if(kind==="aupu"&&can("timer.manage"))timers=list(await get("/api/schedules").catch(()=>null));
    if(kind==="xiaomi-scale"){
      [preferences,summary,records]=await Promise.all(["preferences","summary?days="+days,"history?limit=2"].map(p=>get(endpoint+"/"+p).catch(()=>({}))));
    }
    if(!current()||version!==epoch)return;
    d=response;received=Date.now();
    authorizedRead=writable();
    if(latest&&previous!==latest)d=window.AdminDeviceFeed.merge(id,d,latest);
    auxiliary.clear();
    render(false);
    if(kind==="tv"&&ready&&d.power===true)showApp().catch(()=>{
      const target=root.querySelector?.("[data-now]");
      if(current()&&version===epoch&&target)target.textContent="暂时无法识别";
    });
    if(kind==="water-heater")tickPreheat();
  }
  function writable(){
    return d.online===true && d.configured!==false && !d.stale && !d.auth_expired && !d.error && d.can_write!==false;
  }
  function render(patch){
    ready=authorizedRead&&writable();
    serial=0;buttons.clear();stops.clear();building=true;
    const online=kind==="ais-light"?d.connected:kind==="purifier"&&!purifierTelemetry(d).online&&d.online!==false?null:d.online;
    const live=kind==="tmall"?ctx.badge("局域网检测","blue"):
      ctx.badge(d.stale||d.cached?"缓存状态":d.auth_expired||d.state==="auth_expired"?"授权异常":d.configured===false?"待配置":d.error?"通信异常":state(online,"在线","离线"),ready&&!d.error&&!d.cached?"green":"gray");
    const markup=`<div class="pc-controls">
      <div class="pc-control-head wide">${live}<span>${h(d.model||spec.name)}</span>
      <span class="pc-muted" data-observed>${observation()}</span>
      ${button("刷新状态",()=>load())}</div>
      <div class="pc-result wide" data-warning="${warning}" role="status" aria-live="polite">${h(lastNotice)}</div>
      ${renderers[kind]()}</div>`;
    building=false;
    if(!patch){root.innerHTML=markup;return}
    const template=document.createElement("template");
    template.innerHTML=markup;
    reconcile(root.querySelector(".pc-controls"),template.content.firstElementChild);
  }
  function observation(){
    const at=Number.isFinite(d.observed_at)&&d.observed_at>0?d.observed_at*1000:null;
    return (at?"平台观测于 ":"读取于 ")+new Date(at||received).toLocaleTimeString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false});
  }
  // Compute values and interlocks with the original renderers. The template
  // stays inert: only changed text, action bindings and permission flags cross
  // to the live DOM. Never replace the panel, edit forms or open details.
  function identity(node){
    const title=node.matches(".pc-control-box,.pc-dorow")?node.firstElementChild?.textContent:"";
    return node.localName+":"+node.getAttribute("class")+":"+title;
  }
  function reconcile(node,next){
    if(node.matches("[data-challenge],[data-now],[data-preheat],.pc-result"))return;
    if(next.hasAttribute("data-act")&&node.dataset.act!==next.dataset.act)node.dataset.act=next.dataset.act;
    if(node.matches("form.pc-control-form")){
      reconcile(node.querySelector("button[type=submit]"),next.querySelector("button[type=submit]"));return;
    }
    if(node.matches("button,input,select,textarea")){
      const off=next.disabled||!can("device.control");
      if(node.matches("input,select,textarea")){
        // A safety change still locks the submit action while the editor has focus.
        if(node===document.activeElement){
          node.dataset.deferDisabled=String(off);return;
        }
        if(node.disabled!==off)node.disabled=off;
        if(!editing.has(node)&&node.value!==next.value)node.value=next.value;
        return;
      }
      if(node.disabled!==off)node.disabled=off;
      if(!node.closest("[data-tv-app]")&&node.getAttribute("aria-pressed")!==next.getAttribute("aria-pressed")){
        if(next.hasAttribute("aria-pressed"))node.setAttribute("aria-pressed",next.getAttribute("aria-pressed"));
        else node.removeAttribute("aria-pressed");
      }
    }
    if(!next.childElementCount){
      if(node.textContent!==next.textContent)node.textContent=next.textContent;
      return;
    }
    let cursor=node.firstElementChild;
    for(const child of [...next.children]){
      if(!cursor||identity(cursor)!==identity(child)){
        // Optional warnings, controls and statistics can appear/disappear.
        if(cursor&&cursor.nextElementSibling&&identity(cursor.nextElementSibling)===identity(child)){
          const old=cursor;cursor=cursor.nextElementSibling;old.remove();
        }else{
          if(!can("device.control")){
            if(child.matches("input,select,button,textarea"))child.disabled=true;
            for(const el of child.querySelectorAll("input,select,button,textarea"))el.disabled=true;
          }
          node.insertBefore(child,cursor);continue;
        }
      }
      reconcile(cursor,child);
      cursor=cursor.nextElementSibling;
    }
    while(cursor){const old=cursor;cursor=cursor.nextElementSibling;old.remove()}
  }
  ctx.on(root,"focusout",e=>{
    const field=e.target;
    if(field.dataset.deferDisabled==null)return;
    field.disabled=field.dataset.deferDisabled==="true";
    delete field.dataset.deferDisabled;
  });
  function report(text,bad=false,final=true){
    lastNotice=text;warning=bad;
    const box=root.querySelector?.(".pc-result");
    if(box){box.textContent=text;box.dataset.warning=String(bad)}
    if(final)toast(text,bad);
  }
  function failure(err){
    const status=err?.status;
    if([408,504].includes(status)||/超时|timeout/i.test(err?.message)||err?.name==="TimeoutError")
      return "执行超时 · 状态待确认，未自动重发。";
    const reasons={401:"会话过期，请重新登录。",403:"当前账号没有操作权限。",404:"未找到设备或功能。",
      409:"设备状态或安全条件不允许本次操作。",422:"参数超出设备范围或与当前模式冲突。",429:"请求过于频繁，请稍后再试。"};
    if(reasons[status])return "执行失败 · "+reasons[status];
    if(status===502||/未确认|不一致/.test(err?.message))return "状态待确认 · 设备或厂商未返回可靠回执，请核实当前状态。";
    return "状态待确认 · 连接或响应异常，未自动重试，请核实设备状态。";
  }
  function verified(reply,payload,suffix){
    if(!reply||reply.error||reply.stale||reply.cached||reply.pending||reply.confirmed===false||reply.command_confirmed===false||reply.result==="unconfirmed")return false;
    const key=Object.keys(payload)[0];
    if(kind==="purifier"){
      const s=reply.status,ctrl=s?.control;
      const read=key==="heating"?ctrl?.heating:ctrl?.[key]?.value;
      return ["confirmed","unchanged"].includes(reply.result)&&purifierTelemetry(s).online&&typeof ctrl?.heating==="boolean"&&
        !ctrl.pending&&!ctrl[key]?.pending&&read===payload[key];
    }
    if(suffix==="/timed-mode")return !!reply.schedule?.id&&reply.device?.online===true&&reply.device.mode===payload.mode;
    if(kind==="tv"&&suffix.startsWith("/apps/"))return reply.foreground?.available===true&&
      reply.foreground.package===packages[suffix.slice(6)];
    if(reply.online!==true||reply.configured===false||!key)return false;
    if(kind==="hotata"){
      if(["light","disinfection"].includes(payload.action))return reply[payload.action]===payload.enabled;
      const mode={up:1,down:2,stop:0}[payload.action];
      return mode!==undefined&&reply.motor_mode===mode;
    }
    if(kind==="dreame"&&suffix==="/setting"){
      const k=payload.setting;
      if(!list(reply.capabilities).includes(k))return false;
      const value=k==="cleaning_mode"?reply.cleaning_mode_value:reply[k];
      return value===payload.value||(typeof payload.value==="boolean"&&value===Number(payload.value));
    }
    if(kind==="water-heater")return reply.command_confirmed===true&&reply[key]===payload[key]&&
      (!payload.auto_off_minutes||!!reply.preheat_auto_off_at);
    if(!["ac","aupu","plug","opple","tv"].includes(kind)||payload.remote)return false;
    return Object.entries(payload).every(([k,v])=>{
      if(kind!=="ac"||typeof v!=="string")return reply[k]===v;
      const normalize=x=>String(x).toLowerCase().replace(/^fixed|_|swing/g,"");
      return normalize(reply[k])===normalize(v);
    });
  }
  async function command(payload,why="",suffix="/command",method="POST"){
    if(!can("device.control")||(["/setting","/settings"].includes(suffix)&&!configure))return;
    const before=epoch,observed=d;
    if(why&&!await confirm(why))return;
    if(!current()||spec.suspended||before!==epoch)return;
    if(observed!==d&&payload.action!=="stop"){
      report("设备状态已变化，请核实后再操作。",true);return;
    }
    if(Date.now()-received>120000&&payload.action!=="stop"){
      report("数据已过期，已取消操作，请刷新后重试。",true);return;
    }
    const version=++epoch;
    report("正在提交…",false,false);
    let reply;
    try{
      reply=await send(endpoint+suffix,payload,method);
    }catch(err){
      if(current()&&version===epoch){
        report(failure(err),true);
        await load(false,version);
      }
      return;
    }
    if(!current()||version!==epoch)return;
    if(reply?.ok===false||reply?.result==="rejected"||reply?.result==="failed"){
      report("执行失败 · 服务或设备未接受本次调整，请检查授权及设备状态。",true);
    }else{
      const confirmed=verified(reply,payload,suffix);
      report("指令已发送 · 等待设备确认…",false,false);
      await load(false,version);
      if(!current()||version!==epoch)return;
      if(method==="PUT")report("设置已提交，请核对最新配置。");
      else if(confirmed)report(reply.result==="unchanged"?"已确认 · 原本就是目标值。":
        suffix==="/timed-mode"?"执行成功 · 已确认模式并创建 30 分钟关机任务。":"执行成功 · 设备回读与目标一致。");
      else report("指令已发送 · 状态待确认，未获得匹配的设备回读，请勿重复操作。",true);
      return;
    }
    await load(false,version);
  }

  function ac(){
    const c=d.capabilities||{};
    const mode=String(d.mode||"").toLowerCase(), constrained=c.mode_constraints;
    const modes=[["auto","自动"],["cool","制冷"],["dry","除湿"],["fan","送风"],["heat","制热"]];
    const speeds=[["auto","自动"],["low","低风"],["medium_low","中低"],["medium","中风"],["medium_high","中高"],["high","高风"]];
    const speed=String(d.fan_speed||"").replace(/([a-z])([A-Z])/g,"$1_$2").toLowerCase();
    const wind=(key,title,items)=>{
      items=[["default","默认","Default"],...items];
      const choices=items.filter(([opt])=>list(c[key]).includes(opt));
      const v=items.find(([, ,raw])=>raw===d[key])?.[0]??d[key];
      return choices.length?pick(key,title,choices,v):"";
    };
    return section("空调状态",stats([["整机",state(d.power)],["运行模式",modes.find(([k])=>k===mode)?.[1]],["室内温度",value(d.current_temperature," ℃")],
      ["设定温度",value(d.target_temperature," ℃")],["风速",speeds.find(([k])=>k===speed)?.[1]],
      c.defrost_status&&["化霜",state(d.defrost)],c.auto_clean_status&&["自清洁",state(d.auto_clean)],
      typeof d.steady_heat==="boolean"&&["8℃保温",state(d.steady_heat)]])+
      (constrained?note(({auto:"自动模式由设备决定温度。",fan:"送风模式不能开启睡眠。",dry:"除湿模式固定低风速。",heat:"辅热仅制热可调。"})[mode]||"静音和强劲风互斥，仅制冷或制热可开启。"):"")+
      (c.anti_direct?note("切换扫风或定格可能解除防直吹，请以设备回读为准。"):""),true)+
      section("温度与模式",toggle("power","空调电源")+
        numeric("target_temperature","设定温度","℃",16,30,0.5,d.target_temperature,undefined,!ready||constrained&&mode==="auto")+
        choices("mode","运行模式",modes,mode,x=>command({power:true,mode:x},d.power?"":"切换模式会打开空调，继续吗？")))+
      section("送风设置",choices("fan_speed","风速",speeds,speed,undefined,!ready||constrained&&mode==="dry")+
        wind("vertical_swing","上下风向",[["full","上下扫风","FullSwing"],["upper","上方定格","FixedUpper"],["upper_middle","偏上定格","FixedUpperMiddle"],["middle","中间定格","FixedMiddle"],["lower_middle","偏下定格","FixedLowerMiddle"],["lower","下方定格","FixedLower"]])+
        wind("horizontal_swing","左右风向",[["full","左右扫风","FullSwing"],["left","左侧定格","Left"],["left_center","偏左定格","LeftCenter"],["center","中间定格","Center"],["right_center","偏右定格","RightCenter"],["right","右侧定格","Right"]]))+
      section("舒适与节能",'<div class="pc-domore">'+Object.entries({sleep:"睡眠",light:"面板灯",quiet:"静音",turbo:"强劲风",anti_direct:"防直吹",lower_outlet:"下出风",health:"健康",xfan:"干燥"})
        .filter(([key])=>c[key]).map(([key,label])=>toggle(key,label,undefined,!ready||
          (constrained&&!d[key]&&["quiet","turbo","sleep"].includes(key)&&!["cool","heat"].includes(mode)))).join("")+
        (c.auxiliary_heat_tri_state?choices("auxiliary_heat_mode","辅热",[["off","关闭"],["on","开启"],["auto","自动"]],d.auxiliary_heat_mode,undefined,!ready||mode!=="heat"):c.auxiliary_heat?toggle("auxiliary_heat","辅热"):"")+"</div>",true);
  }

  const packages={bilibili:"com.xiaodianshi.tv.yst",iqiyi:"com.gitvdemo.video",iptv:"com.tvbox.live7",netease:"com.netease.cloudmusic.tv"};
  async function showApp(target=root.querySelector?.("[data-now]")){
    if(!target)return;
    const version=epoch;
    const info=await get(endpoint+"/foreground");
    if(!current()||version!==epoch||!target.isConnected)return;
    target.textContent=info.available?(info.name||"已连接"):"前台应用不可用";
    for(const app of root.querySelectorAll("[data-tv-app]")){
      const selected=info.available===true&&info.package===packages[app.dataset.tvApp];
      app.querySelector("button").setAttribute("aria-pressed",String(selected));
    }
  }
  function tv(){
    const remote=keys=>group(keys.map(([remote,label])=>button(label,()=>command({remote}),!ready)).join(""));
    const apps=[["bilibili","bilibili"],["iqiyi","爱奇艺"],["iptv","IPTV 直播"],["netease","网易云"]];
    function screenshot(){
      let img;
      const box=ctx.panel("电视画面",'<div class="pc-stack"><div class="pc-toolbar"><b>前台应用</b><span>正在读取…</span><button type="button" class="pc-btn">刷新画面</button></div><div class="pc-tvpreview"></div>'+
        note("单帧截图，受版权保护的内容可能显示为黑屏。")+"</div>",{wide:true,onClose:()=>img?.removeAttribute("src")});
      const preview=box.querySelector(".pc-tvpreview");
      const refresh=box.querySelector("button");
      refresh.onclick=()=>{
        if(refresh.disabled||!current())return;
        refresh.disabled=true;
        const app=box.querySelector("span");
        showApp(app).catch(()=>{app.textContent="前台应用不可用"});
        preview.textContent="正在获取画面…";
        img=new Image();
        img.alt="当前电视画面";
        img.onload=()=>{refresh.disabled=false;if(current()&&preview.isConnected)preview.replaceChildren(img)};
        img.onerror=()=>{refresh.disabled=false;if(current()&&preview.isConnected)preview.textContent="画面不可用，请检查电视调试连接。"};
        img.src=endpoint+"/screenshot?t="+Date.now();
      };
      refresh.onclick();
    }
    return section("电视状态",stats([["电源",d.online?state(d.power,"播放中","待机"):"未知"],["信号源",d.input_title],
      ["音量",d.volume],["静音",state(d.mute)]]),true)+
      section("信号源与应用",toggle("power","电视电源",undefined,!ready||!d.configured,d.online?d.power:null)+
        (list(d.inputs).length?pick("input_uri","切换信号源",d.inputs.map(x=>[x.uri,x.title+(x.connected?"":"（未连接）")])):"")+
        row("打开应用",apps.map(([key,label])=>`<span data-tv-app="${key}">${button(label,()=>command({},d.power?"":"此操作将开机并启动应用，继续吗？","/apps/"+key),!ready||!d.configured)}</span>`).join(""))+
        row("前台应用",'<span data-now></span>'+button("查询",()=>showApp(),!ready||!d.power)+(can("video.capture")?button("获取画面",screenshot,!ready||!d.power):"")))+
      section("常用操作",remote([["up","上"],["down","下"],["left","左"],["right","右"],["confirm","确定"]])+
        remote([["home","主页"],["back","返回"],["settings","设置"],["menu","菜单"],["input","输入"]])+
        remote([["volume_down","音量 −"],["volume_up","音量 +"],["mute","静音切换"]])+
        numeric("volume","指定音量","%",0,100)+button("一键清理",()=>command({},"将结束前台应用，继续吗？","/cleanup"),!ready,false,"danger"));
  }
  function aupu(){
    const ownsTimers=!ctx.principal||ctx.principal.id==="legacy";
    const modes=list(d.modes),active=timers.find(x=>x.status==="pending"&&x.device_id==="aupu-q360a-pro"&&x.command?.mode===0);
    const modeBtns=modes.map(m=>{
      const timed=!!active&&d.mode===m.value&&m.value!==0;
      return `<div>${button(m.label||m.name,()=>change("mode",m.value),!ready,m.value===d.mode)}
      ${m.value&&ownsTimers&&can("device.control")?button("30 分钟",()=>command({mode:m.value},"","/timed-mode"),!ready,timed):""}</div>`;
    }).join("");
    return section("工作模式",`<div class="pc-domodes">${modeBtns}</div>`+
      note(ownsTimers?"切换模式或待机会取消当前定时；右侧按钮仅为对应模式启用 30 分钟。":"切换模式不会取消原家庭管理员已设置的自动关断。"))+
      section("设备状态",stats([["运行模式",d.mode_name],["定时关闭",active?.run_at?new Date(active.run_at).toLocaleString("zh-CN"):null]])+
        toggle("light","主照明")+(typeof d.external_light==="boolean"?toggle("external_light","外接照明"):""))+miSetup();
  }

  function plug(){
    const has=k=>list(d.capabilities).includes(k);
    const watts=d.electric_power,limit=d.max_power>0?d.max_power:2500;
    const pct=Number.isFinite(watts)&&watts>=0&&d.online&&d.on&&!d.stale?Math.round(100*watts/limit):null;
    const load=pct===null?"—":pct===0&&watts>0?"<1%":pct+"%";
    return section("用电监测",stats([["实时功率",value(d.electric_power," W")],["累计电量",value(d.energy_kwh," kWh")],
      ["负载占比",load],[d.max_power>0?"负载上限":"参考上限",limit+" W"],["温度",value(d.temperature," ℃")],["开关次数",d.on_off_count],["故障状态",d.fault_name]])+toggle("on","插座供电",x=>change("on",x,"确认切换所接电器的供电吗？")))+
      section("上电与保护",(has("default_power_state")?pick("default_power_state","恢复供电后",[[0,"恢复原状态"],[1,"上电打开"],[2,"上电关闭"]]):"")+
        Object.entries({physical_lock:"童锁",indicator_light:"指示灯",charging_protection:"充电保护",max_power_limit:"功率限制"}).filter(([k])=>has(k)).map(([k,l])=>toggle(k,l)).join("")+
        (has("max_power")?numeric("max_power","功率上限","W",1500,2500,100):""))+miSetup();
  }

  function opple(){
    const has=k=>Array.isArray(d.capabilities)?d.capabilities.includes(k):d[k]!=null;
    const presets=[["夜灯",8,2700],["暖光",38,2900],["自然",75,4300],["明亮",100,5800]];
    const all=["power","brightness","color_temperature"].every(has);
    return section("照明",stats([["电源",state(d.power)],["亮度",value(d.brightness," %")],["色温",value(d.color_temperature," K")]])+
      (has("power")?toggle("power","灯光电源"):""))+
      section("灯光调节",(has("brightness")?numeric("brightness","亮度","%",4,100):"")+
        (has("color_temperature")?numeric("color_temperature","色温","K",2700,6500):"")+
        (all?row("场景预设",presets.map(([name,brightness,color_temperature])=>{
          const selected=d.power===true&&d.brightness===brightness&&d.color_temperature===color_temperature;
          return button(name,()=>command({power:true,brightness,color_temperature}),!ready||selected,selected);
        }).join(""))+note("选择预设会打开灯光并同时设置亮度和色温。"):""));
  }

  function hotata(){
    const move=Object.entries({up:"上升",stop:"暂停",down:"下降",best_position:"最佳收衣点"})
      .map(([action,label])=>action==="stop"?stopButton(label,"",!d.configured||!d.online||d.paused===true):button(label,()=>command({action}),!ready||action==="best_position"&&!(d.full_travel_seconds>0))).join("");
    const controls=toggle("light","照明",enabled=>command({action:"light",enabled}))+
      toggle("disinfection","消毒",enabled=>command({action:"disinfection",enabled},enabled?"请确保消毒区域无人及宠物，确认开启消毒？":""));
    const settings=form(field("收衣点（%）","best_position",'type="number" min="0" max="100"',d.best_position)+
      field("全程时长（秒）","full_travel_seconds",'type="number" min="0" max="180"',d.full_travel_seconds),
      vals=>command({best_position:Number(vals.best_position),full_travel_seconds:Number(vals.full_travel_seconds)},"","/settings","PUT"),"保存",!d.configured);
    return section("升降控制",stats([["状态",d.motor_text],["估算高度",value(d.simulated_position," %")],["最佳收衣点",value(d.best_position," %")]])+group(move)+
      note("估算高度不是实时测距。使用最佳收衣点前请先校准全程时长。"))+
      section("照明与消毒",controls)+(configure?section("行程校准",settings,true):"")+login("好太太","手机号");
  }

  function dreame(){
    const has=k=>list(d.capabilities).includes(k);
    const actions=obj=>group(Object.entries(obj).map(([action,label])=>action==="stop"?stopButton(label):button(label,()=>command({action}),!ready)).join(""));
    const set=k=>v=>command({setting:k,value:v},"","/setting");
    const choice=(k,label,opts,currentValue=d[k])=>has(k)?pick(k,label,opts,currentValue,set(k)):"";
    const advanced=Object.entries({resume_cleaning:"断点续扫",carpet_boost:"地毯增压",obstacle_avoidance:"智能避障",child_lock:"童锁",dnd:"勿扰模式",
      auto_add_detergent:"自动加清洁液",auto_water_refilling:"自动补水",auto_dust_collecting:"自动集尘",smart_mop_washing:"智能洗拖布",silent_drying:"静音烘干"})
      .filter(([key])=>has(key)).map(([key,l])=>toggle(key,l,set(key),!ready,[true,1].includes(d[key])?true:[false,0].includes(d[key])?false:null)).join("");
    const supplies=Object.entries({main_brush_left:"主刷",side_brush_left:"边刷",filter_left:"滤芯",sensor_dirty_left:"传感器",silver_ion_left:"银离子模块"})
      .filter(([key])=>d[key]!=null).map(([key,l])=>[l,value(d[key]," %")]);
    return section("清扫概况",stats([["运行状态",d.state_text],["剩余电量",value(d.battery," %")],
      ["已清扫",value(d.cleaned_area," ㎡")],["清扫时长",value(d.cleaning_time," 分钟")],["累计清扫",value(d.cleaning_count," 次")]])+
      actions({start:"开始清扫",pause:"暂停",charge:"回充",stop:"停止",locate:"寻找设备"}),true)+
      (configure?section("清洁参数",choice("cleaning_mode","清洁方式",[[0,"仅扫地"],[1,"仅拖地"],[2,"扫拖同步"],[3,"先扫后拖"]],d.cleaning_mode_value)+
        choice("suction_level","吸力",[[0,"安静"],[1,"标准"],[2,"强力"],[3,"超强"]])+
        choice("wetness_level","湿度",[[5,"偏干"],[16,"适中"],[27,"湿润"]])+
        choice("mop_wash_level","拖布清洗",[[0,"节水"],[1,"日常"],[2,"深度"]])+
        (has("volume")?numeric("volume","提示音量","%",0,100,1,d.volume,set("volume")):"")):"")+
      section("基站管理",stats([["基站状态",d.base_status_text],
        ["清水箱",d.clean_water_tank_status==null?"未知":[0,3].includes(d.clean_water_tank_status)?"正常":"需检查"],
        ["污水箱",d.dirty_water_tank_status==null?"未知":d.dirty_water_tank_status===0?"正常":"需检查"]])+
        actions({auto_empty:"一键集尘",wash_mop:"清洗拖布",dry_mop:"烘干拖布",
          ...(d.base_status===1?{stop_washing:"停止清洗"}:d.base_status===2?{stop_drying:"停止烘干"}:{})}))+
      section("耗材剩余",supplies.length?stats(supplies):"",true)+
      (configure&&advanced?setup("高级清扫选项",`<div class="pc-domore">${advanced}</div>`):"")+login("Dreamehome","已绑定邮箱");
  }

  function tmall(){
    const speakers=list(d.devices);
    return section("音箱连接",stats(speakers.map((x,i)=>[x.name||"音箱 "+(i+1),state(x.online,"在线","离线")]))+
      note(d.notice||"局域网连通不等于设备可控，不提供未授权的音箱控制。"))+
      section("语音桥接",stats([["技能授权配置",state(d.voice_bridge?.configured,"已配置","未配置")]])+
      note("仅展示已有语音技能的配置状态，不代表可控制账号下其他灯具。")+
      row("AliGenie 技能平台",button("复制配置地址",async()=>{
        await navigator.clipboard.writeText("https://open.bot.tmall.com/");
        toast("已复制技能平台地址。");
      })));
  }
  function aisLight(){
    const writable=k=>d.connected===true&&d.paired===true&&d.bonded===true&&spec.verification_status==="verified"&&
      list(spec.properties).some(p=>p.key===k&&p.writable===true&&p.verification_status==="verified");
    return section("蓝牙配对",stats([["连接",state(d.connected,"已连接","未连接")],["配对",state(d.paired,"已配对","未配对")],
      ["绑定",state(d.bonded,"已绑定","未绑定")]])+button("尝试绑定",async()=>{
        if(!await confirm("确认绑定当前蓝牙灯具？"))return;
        const reply=await send(endpoint+"/bind");
        toast(reply?.state==="bound"?"已收到绑定回执":"未确认绑定，请核对蓝牙配对及授权。",reply?.state!=="bound");
        await load();
      },d.connected!==true||!configure))+
      section("灯光调节",note("当前设备未验证，不具备物理回执。")+
        (writable("power")?choices("power","电源",[[true,"开灯"],[false,"关灯"]],null,undefined,false):"")+
        (writable("brightness")?numeric("brightness","亮度","%",1,100,1,null,undefined,false):"")+
        (writable("color_temperature")?numeric("color_temperature","色温","%",0,100,1,null,undefined,false):""));
  }
  ctx.cleanup?.(()=>clearInterval(countdown));
  function tickPreheat(){
    if(countdown)clearInterval(countdown);
    const target=root.querySelector?.("[data-preheat]"),end=Date.parse(d.preheat_auto_off_at);
    if(!target||!Number.isFinite(end))return;
    function show(){
      const seconds=Math.ceil((end-Date.now())/1000);
      target.textContent=seconds>0?"剩余 "+Math.floor(seconds/60)+" 分 "+seconds%60+" 秒":"已到计划时间，刷新确认是否关闭";
      if(seconds<=0||!current()||!target.isConnected)clearInterval(countdown);
    }
    countdown=setInterval(show,1000);show();
  }
  function heater(){
    const has=k=>list(d.capabilities).includes(k);
    const safe=ready && d.control_ready===true && d.fault_code==null && d.machine_safe===true && d.gas_safe===true;
    const flag=(key,label)=>has(key)?toggle(key,label,x=>change(key,x,"确认"+(x?"开启":"关闭")+label+"？"),!safe):"";
    const modes=[[0,"标准模式"],[1,"厨房模式"],[2,"夏季淋浴"],[3,"冬季泡澡"]];
    return section("热水器状态",stats([["进水温度",value(d.current_temperature," ℃")],["目标温度",value(d.target_temperature," ℃")],
      ["零冷水预热",state(d.preheat)],["用水模式",modes.find(([k])=>k===d.mode)?.[1]],
      ["燃烧状态",state(d.burning,"燃烧中","未燃烧")],["水循环",state(d.looping,"循环中","未循环")],
      ["燃气安全",state(d.gas_safe,"正常","告警")],["整机安全",state(d.machine_safe,"正常","告警")]])+
      (!safe?note("设备或授权状态不满足远程操作条件，已锁定控制。"):""),true)+
      section("电源与水温",flag("power","热水器电源")+
        (has("target_temperature")?numeric("target_temperature","目标温度","℃",Math.max(35,d.min_temperature||35),
          Math.min(60,d.max_temperature||60),1,d.target_temperature,x=>change("target_temperature",x,"确认将燃气热水器调至 "+x+" ℃？"),!safe):"")+
        (has("mode")?pick("mode","运行模式",modes,d.mode,x=>change("mode",x,"确认切换热水器用水模式？"),!safe):""))+
      section("增压与循环",flag("boost","增压")+flag("preheat","零冷水预热")+
        (has("preheat")?numeric("auto_off_minutes","限时预热","分钟",1,60,1,null,x=>
          command({preheat:true,auto_off_minutes:x},"确认开启零冷水预热，并在 "+x+" 分钟后关闭？"),!safe)+
          (d.preheat_auto_off_at?note("计划关闭："+d.preheat_auto_off_at)+'<span data-preheat></span>':""):""))+
      huaweiSetup();
  }

  function purifier(){
    const t=purifierTelemetry(d), c=d.control||{};
    const available=ready && t.online && t.power===true && !c.pending;
    const readings=list(d.metrics).filter(m=>typeof m?.label==="string" && ["string","number"].includes(typeof m.value));
    const rows=readings.map(m=>[m.label,value(m.value,m.unit||"")]);
    const option=(key,label,opts)=>{
      const opt=c[key];
      if(!opt)return "";
      const disabled=!available||t.heating!==true||opt.can_write!==true||opt.pending||!opts.some(([v])=>v===opt.value);
      return pick(key,label,opts,opt.value,x=>x===opt.value?null:
        change(key,x,"确认仅调整净水机"+label+"？不出水。"),disabled);
    };
    return section("电源与加热状态",stats([["整机电源",t.powerText],["加热许可",t.heatText],["加热器运行","无即时反馈"]])+
      note("允许加热不代表加热器正在运行。仅采信设备回读，不通过温度推断。"),true)+
      section("水质与滤芯",rows.length?stats(rows)+(d.stale?note("缓存读数，仅供参考。"):"")+
        (d.reported_at?note("设备上报："+d.reported_at):""):note("未取得设备读数。"))+
      section("加热设置",toggle("heating","加热许可",x=>change("heating",x,x?"确认允许设备加热？该操作可能启动实际加热。":"确认关闭净水机加热许可？"),
        !available||c.can_write!==true,t.heating)+
        option("keep_warm","保温温度",[[80,"80 ℃"],[90,"90 ℃"],[98,"98 ℃"]])+
        option("refill","补水策略",[["empty_tank","空胆补水"],["smart","智能补水"]])+
        note(c.pending?"指令待确认，暂不可重复操作。":!available?"需设备在线、整机开启并有可验证的状态。":"仅在允许加热时可调整保温及补水。"))+
      purifierSetup();
  }

  function hood(){
    const locked=!ready||!d.power;
    return section("排烟与照明",stats([["风量档位",d.wind_label],["运行时长",value(d.run_hours," 小时")],["换气",state(d.change_air)],["设备上报",d.reported_at]])+
      toggle("power","烟机电源")+toggle("light","照明"))+
      section("风速与联动",choices("wind_speed","风速",[[0,"停止"],[1,"1 档"],[2,"2 档"],[3,"3 档"],[4,"4 档"]])+
        choices("delay_minutes","延时关机",[[0,"取消"],[1,"1 分钟"],[2,"2 分钟"],[3,"3 分钟"]],d.delay_minutes,undefined,locked)+
        toggle("linkage","烟灶联动",undefined,locked)+toggle("cleaning_lock","清洗锁",undefined,locked));
  }

  function oven(){
    const modes=list(d.modes);
    const m=modes.find(x=>x.id===d.work_model)||modes[0];
    const allowed=ready && d.can_write===true && d.door_open===false && !list(d.faults).length;
    const knob=(key,label)=>toggle(key,label,x=>command({action:key+(x?"_on":"_off")},key==="light"&&x?"开启炉内照明时将同时开启蒸烤箱电源，继续吗？":"确认切换蒸烤箱"+label+"？"),!ready||d.can_write!==true);
    const busyCooking=d.device_status===1, paused=d.device_status===2;
    const danger="请确认炉内就绪、无易燃物且炉门已关闭。";
    const details=stats([["工作状态",d.status_label],["当前模式",d.work_model_name],["温度",value(d.temperature," ℃")],
      ["剩余时长",value(d.remaining_minutes," 分钟")],["炉门",state(d.door_open,"打开","关闭")],["水箱",state(d.water_tank_open,"弹出","闭合")],["设备上报",d.reported_at]]);
    return section("蒸烤状态",details+(d.hot_warning?note("高温警告，请勿触摸炉内。"):"")+
      (d.descaling_needed?note("设备需要除垢保养。"):"")+
      (d.door_open!==false?note("炉门未闭或状态不明，禁止启动或继续烹饪。"):""),true)+
      section("电源与运行",knob("power","电源")+knob("light","照明")+
        group(button("暂停",()=>command({action:"pause"}),!ready||!busyCooking)+
          button("继续",()=>command({action:"resume"},danger+"继续烹饪？"),!allowed||!paused)+
          stopButton("停止","确认停止当前烹饪？",!ready||!(busyCooking||paused))))+
      section("烹饪参数",m?form(select("烹饪模式","work_model",modes.map(x=>[x.id,x.name]),m.id)+
        field("温度（℃）","temperature",`type="number" min="${h(m.min_temp)}" max="${h(m.max_temp)}"`,m.default_temp)+
        field("时长（分钟）","minutes",'type="number" min="1" max="180"',m.default_min)+
        '<label><input name="humidify" type="checkbox"> 加湿</label>',vals=>{
          const mode=modes.find(x=>String(x.id)===vals.work_model);
          if(!mode||!allowed)return;
          return command({action:"start",work_model:mode.id,temperature:Number(vals.temperature),minutes:Number(vals.minutes),humidify:!!vals.humidify},
            danger+"启动"+mode.name+" "+vals.temperature+" ℃，"+vals.minutes+" 分钟？");
        },"开始烹饪",!allowed||busyCooking||paused)+(!allowed?note("炉门未确认关闭或设备暂不可控。"):""):note("未读取到可用烹饪模式。"));
  }
  ctx.on(root,"change",e=>{
    if(kind!=="oven"||e.target.name!=="work_model")return;
    const mode=list(d.modes).find(x=>String(x.id)===e.target.value);
    if(!mode)return;
    const f=e.target.form.elements;
    Object.assign(f.temperature,{min:mode.min_temp,max:mode.max_temp,value:mode.default_temp});
    f.minutes.value=mode.default_min;
  });
  function scale(){
    const units={kg:[1,"kg"],jin:[0.5,"斤"],lb:[0.45359237,"lb"]};
    const pref=Object.hasOwn(units,preferences.display_unit)?preferences.display_unit:"kg";
    const metric=kg=>kg==null?"—":(Number(kg)/units[pref][0]).toFixed(2)+" "+units[pref][1];
    const adv=d.advertisement?.has_weight?d.advertisement:d.latest;
    const kg=x=>Number.isFinite(x?.weight)&&Object.hasOwn(units,x.unit)?x.weight*units[x.unit][0]:null;
    const [latest,previous]=list(records);
    const stable=kg(latest)??summary.latest_kg;
    const delta=kg(previous)!=null&&stable!=null?stable-kg(previous):null;
    const weight=kg(adv)??stable;
    const gap=preferences.target_enabled&&Number.isFinite(preferences.target_weight_kg)&&stable!=null?stable-preferences.target_weight_kg:null;
    const interval=d.poll_seconds>0?"每 "+(d.poll_seconds/60)+" 分钟":"周期未知";
    const points=list(summary.points);
    const rows=points.slice().reverse().map(p=>`<tr><td>${h(p.measured_at)}</td><td>${h(metric(p.weight_kg))}</td></tr>`).join("");
    const values=points.map(p=>Number(p.weight_kg));
    const min=Math.min(...values),max=Math.max(...values);
    const curve=points.length>1?`<svg class="pc-weight-chart" viewBox="0 0 600 100" preserveAspectRatio="none" role="img" aria-label="稳定读数趋势">
      <polyline vector-effect="non-scaling-stroke" points="${values.map((v,i)=>`${600*i/(points.length-1)},${max===min?50:90-(v-min)*80/(max-min)}`).join(" ")}"/></svg>`:"";
    const enabled=!!preferences.target_enabled;
    const settings=select("显示单位","display_unit",Object.keys(units).map(k=>[k,units[k][1]]),pref)+
      `<label class="pc-field">目标体重（kg）<input type="number" min="1" max="500" step=".001" name="target" value="${h(preferences.target_weight_kg??"")}"></label>
      <label><input type="checkbox" name="enabled" ${enabled?"checked":""}> 启用目标</label>`;
    return section("读数与目标",stats([["本次或最近读数",metric(weight)],["目标",enabled?metric(preferences.target_weight_kg):"未设定"],
      ["相比上次",delta==null?"—":(delta>0?"+":"")+metric(delta)],["目标进度",gap==null?"—":gap<=0?"已达成":"还差 "+metric(gap)],
      ["稳定度",state(d.advertisement?.stable,"稳定","测量中")],["最后记录",latest?.measured_at||d.last_recorded_at||summary.latest_at]])+
        button("扫描读数",()=>load(true))+note("仅扫描蓝牙广播，读数稳定后自动记录。"))+
      (configure?section("显示与偏好",form(settings,async vals=>{
        if(vals.enabled&&!vals.target)return toast("启用目标前请填写体重。",true);
        await send(endpoint+"/preferences",{display_unit:vals.display_unit,target_enabled:!!vals.enabled,
          target_weight_kg:vals.target?Number(vals.target):null},"PUT");await load();
      },"保存偏好",!preferences.display_unit)):"")+
      section("采集器",stats([["自动采集",state(d.collector_enabled,interval,"已关闭")],["最近扫描",d.last_scan_at],
        ["采集状态",d.last_scan_error||d.error?"扫描异常":d.last_scan_at?"已扫描":"等待扫描"],["历史记录",d.history_count]]),true)+
      section("历史趋势",choices("days","统计范围",[[7,"7 天"],[30,"30 天"],[90,"90 天"],[365,"1 年"]],days,async x=>{days=x;await load()},false)+
        stats([["记录数",summary.count],["平均值",metric(summary.average_kg)],["变化",metric(summary.change_kg)],["最低",metric(summary.min_kg)],["最高",metric(summary.max_kg)]])+
        (summary.count>points.length?note("图表和列表展示最近 "+points.length+" 条，导出包含所选时段的完整记录。"):"")+
        curve+(rows?`<div class="pc-scroll pc-weight-log"><table><thead><tr><th>测量时间</th><th>记录值</th></tr></thead><tbody>${rows}</tbody></table></div>`:note("该时段暂无有效读数。"))+
        (can("data.export")?group(["csv","json"].map(x=>button("导出 "+x.toUpperCase(),()=>download(x))).join("")):""),true);
  }
  async function download(format){
    if(!await confirm("导出包含个人测量记录和设备标识，请妥善保管。是否继续？"))return;
    const blob=await homeRequest(endpoint+"/export?format="+format+"&days="+days,{signal:ctx.signal,headers:{"X-Control-Surface":"desktop"},timeoutMs:16000},r=>{
      if(!r.ok)throw Error();
      return r.blob();
    });
    if(!current())return;
    const link=document.createElement("a");
    link.href=URL.createObjectURL(blob);link.download="scale-"+days+"d."+format;link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  }

  // Credentials and temporary challenge handles stay in this route; never echo or persist them.
  const credentials=(name,label)=>field(label,name,kind==="dreame"?'type="email" autocomplete="username"':'autocomplete="username"')+
    field("密码","password",'type="password" autocomplete="current-password"');
  function login(label,account){
    if(!configure)return "";
    const zone=kind==="dreame"?select("区域","country",[["cn","中国大陆"],["sg","亚洲"],["eu","欧洲"],["us","美国"],["ru","俄罗斯"],["kr","韩国"]],"cn"):"";
    return setup(label+" 授权",form(credentials("username",account)+zone,async (vals,node)=>{
      node.reset();await send(endpoint+"/login",vals);await load();
    },"连接账号"));
  }
  function miSetup(){
    if(!configure)return "";
    return setup("米家授权",form(select("区域","locale",[["cn","中国大陆"],["tw","中国台湾"],["sg","新加坡"],["us","美国"],["de","欧洲"],["ru","俄罗斯"],["i2","印度"]],"cn"),
      async vals=>{
        const qr=await send("/api/aupu/qr/start",vals);
        if(!current()||!qr.session_id||!/^data:image\/(png|jpeg|gif);base64,/.test(qr.qr_image))return;
        const detail=ctx.panel("米家扫码登录",'<div class="pc-qr"><img alt="扫码授权"><p>请在米家应用扫码</p></div>');
        const image=detail.querySelector("img");
        image.src=qr.qr_image;
        let handle;
        const poll=async()=>{
          if(!current()||!detail.isConnected||!detail.closest("dialog[open]"))return;
          try{
            const result=await get("/api/aupu/qr/"+encodeURIComponent(qr.session_id));
            if(!detail.isConnected||!current()||!detail.closest("dialog[open]"))return;
            if(result.status==="connected"){
              ctx.close();await load();return;
            }
            if(result.status==="pending"){handle=setTimeout(poll,3000);return}
            image.remove();detail.querySelector("p").textContent="二维码失效，请重新发起授权。";
          }catch{if(current())toast("暂无法读取扫码结果。",true)}
        };
        handle=setTimeout(poll,3000);
        ctx.cleanup(()=>clearTimeout(handle));
      },"生成二维码"));
  }
  let challenge;
  function huaweiSetup(){
    if(!configure)return "";
    const controls=form(credentials("account","华为账号"),async (vals,node)=>{
      node.reset();const result=await send(endpoint+"/auth/begin",vals);
      if(!current())return;
      if(result.status==="authenticated"){challenge=null;await load();return}
      if(result.status!=="challenge"||!result.session_id)return toast("未完成身份验证。",true);
      challenge=result.session_id;
      const channels=list(result.channels).map((ch,i)=>[i,ch.name||"验证方式 "+(i+1)]);
      const area=root.querySelector("[data-challenge]");
      area.innerHTML=(channels.length?form(select("验证渠道","channel",channels,0),async formData=>{
        const ch=result.channels[Number(formData.channel)];
        if(!ch)return;
        await send(endpoint+"/auth/send-code",{session_id:challenge,channel_key:ch.key});
        toast("已请求验证码。");
      },"发送验证码"):"")+
        form(field("验证码","code",'autocomplete="one-time-code" minlength="4" maxlength="16"'),async ({code},f)=>{
          f.reset();await send(endpoint+"/auth/verify",{session_id:challenge,code});challenge=null;await load();
        },"确认授权");
    },"登录");
    const available=list(d.discovered_devices).map((dev,i)=>[i,dev.name||dev.model||"设备 "+(i+1)]);
    return setup("华为智慧生活授权",controls+'<div data-challenge></div>'+
      (available.length&&!d.dev_id?form(select("选择目标设备","choice",available,0),async vals=>{
        const target=d.discovered_devices[Number(vals.choice)];
        if(target&&await confirm("是否绑定当前热水器？")){await send(endpoint+"/select",{dev_id:target.dev_id});await load()}
      },"选择设备"):"")+
      (d.cloud_authorized?button("解除云授权",async()=>{
        if(await confirm("确认解除热水器云端授权？")){await send(endpoint+"/auth/logout");await load()}
      },false,false,"danger"):""));
  }
  function purifierSetup(){
    if(!configure)return "";
    const phone=field("手机号","mobile",'type="tel" pattern="1[0-9]{10}" autocomplete="tel"');
    return setup("AI-LiNK 授权",form(phone,async ({mobile})=>{
      if(!window.TencentCaptcha)await new Promise((resolve,reject)=>{
        const script=document.createElement("script");
        script.src="https://turing.captcha.qcloud.com/TCaptcha.js";
        script.onload=resolve;script.onerror=reject;document.head.append(script);
      });
      if(!current())return;
      const captcha=new window.TencentCaptcha("199886438",async r=>{
        if(!current()||r.ret!==0||!r.ticket||!r.randstr)return;
        try{
          await send(endpoint+"/captcha",{mobile,ticket:r.ticket,randstr:r.randstr});
          if(!current())return;
          const target=root.querySelector("[data-purifier-login] input");
          if(target)target.value=mobile;
          toast("请查收短信验证码。");
        }catch{if(current())toast("验证码未发送，请稍后重试。",true)}
      });
      captcha.show();
    },"发送验证码")+
      `<div data-purifier-login>${form(phone+field("短信验证码","captcha",'inputmode="numeric" pattern="[0-9]{4,8}" autocomplete="one-time-code"'),
        async (vals,f)=>{f.reset();await send(endpoint+"/login",vals);await load()},"连接账号")}</div>`);
  }
  if(ctx.live)window.AdminDeviceFeed.feed(ctx,[id],([[,sample]])=>{
    if(sample.quality==="cached")return;
    latest=sample;
    if(!d||!root.querySelector(".pc-controls"))return;
    const next=window.AdminDeviceFeed.merge(id,d,sample);
    const deadline=d.preheat_auto_off_at;
    const changed=Object.keys(next).some(k=>k!=="observed_at"&&JSON.stringify(next[k])!==JSON.stringify(d[k]));
    if(!changed){
      d.observed_at=next.observed_at;
      const stamp=root.querySelector("[data-observed]");
      if(stamp.textContent!==observation())stamp.textContent=observation();
      return;
    }
    d=next;
    render(true);
    if(kind==="water-heater"&&d.preheat_auto_off_at!==deadline)tickPreheat();
  });
  await load();
};
