(() => {
  "use strict";
  const el = sel => document.querySelector(sel);
  const esc = SmartHomeUI.escHtml;
  const paths = {
    home:"M3 10 12 3l9 7v10H3Z M8 20v-7h8v7 M9 9h6",
    grid:"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
    device:"M3 3h18v13H3z M8 21h8 M12 16v5 M6 7h2",
    switch:"M4 6h16M4 12h16M4 18h16M8 4v4M16 10v4M10 16v4",
    scene:"M12 2l9 5v10l-9 5-9-5V7z M3 7l9 5 9-5 M12 12v10",
    flow:"M3 4h6v6H3z M15 14h6v6h-6z M6 10v7h9 M15 7h6 M18 4v6",
    clock:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
    camera:"M3 5h12v14H3z M15 10l6-4v12l-6-4",
    bell:"M5 11a7 7 0 0 1 14 0v3l2 3H3l2-3z M10 20q2 2 4 0M12 2v2",
    mobile:"M6 3h12v18H6z M11 18h2",
    right:"m9 6 6 6-6 6",down:"m6 9 6 6 6-6",external:"M7 17 17 7 M7 7h10v10",
    collapse:"M2 4h20v16H2z M9 4v16 M15 9l-3 3 3 3",
    search:"M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6",
    refresh:"M20 11a8 8 0 0 0-14-5L3 9 M3 4v5h5 M4 13a8 8 0 0 0 14 5l3-3m0 5v-5h-5",
    expand:"M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5",
    pulse:"M2 12h5l3-8 4 16 3-8h5",
    offline:"m3 3 18 18M2 9q2-2 5-2M10 6q6-1 12 3M5 13q3-2 5-2M16 11l3 2M8 17q4-3 8 0M12 20h.1",
    signal:"M2 9q10-8 20 0M5 13q7-6 14 0M8 17q4-3 8 0M12 20h.1",
    alert:"M12 3 2 20h20zM12 9v4M12 16v.1", unknown:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 4 3l-1 1v1M12 17v.1",
    server:"M3 4h18v6H3z M3 14h18v6H3z M6 7h1M6 17h1",
  };
  const icon = key => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[key]}"/></svg>`;
  document.querySelectorAll("[data-icon]").forEach(node => node.innerHTML = icon(node.dataset.icon));
  const pages=window.AdminPages=window.AdminPages||{};
  const groups=[
    ["工作台",[["","系统概览","grid"]]],
    ["设备中心",[["devices","全部设备","device"],["ledger","设备台账","server"],["brands","品牌管理","grid"],["onboarding","接入管理","signal"],["categories","设备分类","grid"],["rooms","房间管理","home"],["capabilities","设备能力","switch"]]],
    ["自动化中心",[["scenes","智能场景","scene"],["rules","自动化规则","flow"],["schedules","定时任务","clock"],["workflows","工作流管理","flow"],["plans","专属计划","clock"],["executions","执行记录","pulse"]]],
    ["视频监控",[["video","实时监控","camera"],["playback","录像回放","clock"],["gallery","抓拍相册","grid"],["events","监控事件","bell"]]],
    ["数据中心",[["realtime","实时数据","pulse"],["history","历史数据","clock"],["energy","能耗分析","grid"],["performance","运行统计","server"]]],
    ["告警中心",[["alerts","当前告警","alert"],["notifications","通知设置","bell"]]],
    ["系统运维",[["system","系统状态","server"],["diagnostics","设备诊断","pulse"],["operations","操作记录","clock"],["analysis","执行分析","grid"]]],
  ];
  const names=new Map(groups.flatMap(([group,links])=>links.map(([key,title])=>[key,{title,group}])));
  const read=k=>{try{return localStorage.getItem("pc."+k)==="true"}catch{return false}};
  const save=(k,v)=>{try{localStorage.setItem("pc."+k,String(v))}catch{}};
  const path=k=>"/admin"+(k?"/"+k:"");
  el("#menu").innerHTML=groups.map(([group,links],i)=>{
    const nav=links.map(([key,title,ico])=>`<a href="${path(key)}" title="${title}">${icon(ico)}<span>${title}</span></a>`).join("");
    if(!i)return nav;
    return `<details data-group="${i}" ${read("fold."+i)?"":"open"}><summary title="${group}">${icon(links[0][2])}<span>${group}</span>${icon("down")}</summary>${nav}</details>`;
  }).join("");
  const mini=()=>el("#console").classList.contains("mini");
  function collapse(v){
    el("#console").classList.toggle("mini",v);
    const b=el("#collapse"); b.title=v?"展开侧栏":"折叠侧栏";
    b.setAttribute("aria-label",b.title);b.setAttribute("aria-expanded",String(!v));
    save("mini",v);
  }
  collapse(read("mini"));
  el("#collapse").onclick=()=>collapse(!mini());
  el("#menu").querySelectorAll("details").forEach(d=>{
    d.ontoggle=()=>save("fold."+d.dataset.group,!d.open);
    d.querySelector("summary").onclick=e=>{
      if(mini()){e.preventDefault();collapse(false);d.open=true}
    };
  });
  const sheet=el("#sheet"),inner=el("#sheetInner"),stack=SmartHomeUI.backStack;
  let closingLayer=false,disposePanel,active,logged=false,toastTimer;
  const writes=new Set();
  function destroyPanel(){
    if(sheet.open)sheet.close();
    stack.remove("pc-panel");
    disposePanel?.();disposePanel=null;
    inner.replaceChildren();sheet.className="";
  }
  function close(){
    if(!sheet.open)return;
    destroyPanel();
    if(history.state?.pcLayer){closingLayer=true;history.back()}
  }
  function panel(title,body,options={}){
    const replace=sheet.open;
    destroyPanel();
    if(!replace)history.pushState({...history.state,pcLayer:true},"");
    inner.append(SmartHomeUI.createSubpageBar({title,onBack:close}));
    const box=document.createElement("div");
    sheet.className=options.drawer?"drawer":options.wide?"wide":"";
    box.className="pc-panel";box.innerHTML=body;inner.append(box);
    disposePanel=options.onClose;
    stack.push("pc-panel",destroyPanel);sheet.showModal();
    return box;
  }
  sheet.onkeydown=e=>{
    if(e.key==="Escape"&&!e.isComposing){e.preventDefault();e.stopPropagation();close()}
  };
  sheet.oncancel=e=>{e.preventDefault();close()};
  sheet.onclick=e=>{if(e.target===sheet)close()};
  function toast(message,bad=false){
    const node=el("#notice");
    node.className=bad?"red":"blue";node.textContent=message;
    (sheet.open?sheet:document.body).append(node);node.hidden=false;
    clearTimeout(toastTimer);toastTimer=setTimeout(()=>node.hidden=true,3900);
  }
  function leave(){
    destroyPanel();
    active?.abort();active=null;
    stack.remove("pc-detail");
    el("#workspace").replaceChildren();
    el("#workspace").onclick=null;
    el("#workspace").onsubmit=null;
  }
  function lock(){
    leave();logged=false;ui.devices=[];
    el("#console").hidden=true;el("#access").hidden=false;el("#checking").hidden=true;
    el("#login").hidden=false;el("#login input").focus();
  }
  async function api(path,body,method="GET",signal){
    if(!path.startsWith("/api/"))throw Error("无效请求");
    const write=method!=="GET";
    const stopping=body?.action==="stop"&&/^\/api\/(hotata|oven|dreame)\/command$/.test(path);
    const tag=method+":"+path+(stopping?":stop":"");
    if(write && writes.has(tag))throw Error("操作处理中，请勿重复提交");
    if(write)writes.add(tag);
    try{
      const headers={};
      if(body!=null)headers["Content-Type"]="application/json";
      if(path==="/api/purifier/command")headers["X-Control-Surface"]="desktop";
      return await homeRequest(path,{method,headers,body:body==null?undefined:JSON.stringify(body),
        signal:write?undefined:signal,timeoutMs:write?120000:17000},async r=>{
        if(r.status===401 && logged && !signal?.aborted)lock();
        const data=r.status===204?{}:await r.json().catch(()=>null);
        if(!r.ok||data==null)throw Object.assign(Error(SmartHomeUI.formatError(data,"请求未完成 · "+r.status)),{status:r.status});
        return data;
      });
    }finally{writes.delete(tag)}
  }
  const request=(p,b)=>api(p,b,b?"POST":"GET");
  const ui={el,icon,esc,panel,request};
  function go(dest){
    const url=new URL(dest.startsWith("/")?dest:path(dest),location.origin);
    if(url.origin!==location.origin||!/^\/admin(?:\/|$)/.test(url.pathname))return;
    const same=location.href===url.href;
    const wasOpen=sheet.open;
    if(same){if(wasOpen)close();return}
    if(wasOpen)destroyPanel();
    else history.replaceState({...history.state,y:scrollY},"");
    history[wasOpen?"replaceState":"pushState"]({pcNav:true},"",url);
    render();
  }
  function back(){
    if(history.state?.pcNav)history.back();
    else go(location.pathname.split("/")[2]||"");
  }
  document.addEventListener("click",e=>{
    const a=e.target.closest('a[href^="/admin"]');
    if(a&&!e.defaultPrevented&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&e.button===0){
      e.preventDefault();go(a.getAttribute("href"));
    }
  });
  history.scrollRestoration="manual";
  window.addEventListener("popstate",()=>{
    if(closingLayer){closingLayer=false;return}
    if(sheet.open){destroyPanel();return}
    if(document.fullscreenElement){document.exitFullscreen().catch(()=>{});return}
    if(history.state?.pcLayer||history.state?.pcFull)history.replaceState({pcNav:history.state.pcNav},"");
    if(logged)render(history.state?.y||0);
  });
  el("#expand").onclick=async()=>{
    try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen()}
    catch{toast("浏览器未允许全屏",true)}
  };
  document.onfullscreenchange=()=>{
    const b=el("#expand"),full=!!document.fullscreenElement;
    b.title=full?"退出全屏":"全屏";b.setAttribute("aria-label",b.title);
    if(full){
      history.pushState({...history.state,pcFull:true},"");
      stack.push("pc-fullscreen",()=>document.exitFullscreen());
    }else{
      stack.remove("pc-fullscreen");
      if(history.state?.pcFull&&!sheet.open){closingLayer=true;history.back()}
    }
  };
  el("#account").onclick=()=>{
    const box=panel("家庭账户",'<a href="/h5?prefer=mobile">切换到手机版</a><button>退出登录</button><output></output>');
    box.querySelector("button").onclick=async()=>{
      try{await request("/api/auth/logout",{});lock()}
      catch{box.querySelector("output").textContent="退出失败，请重试"}
    };
  };
  function search(){
    const box=panel("全局搜索",'<input type="search" placeholder="搜索菜单、设备或房间" aria-label="搜索"><section></section>');
    const input=box.querySelector("input");input.focus();
    input.oninput=()=>{
      const data=[...Array.from(names,([key,{title}])=>[title,path(key)]),...(ui.devices||[])];
      const found=data.filter(([n])=>n.toLowerCase().includes(input.value.trim().toLowerCase()));
      box.querySelector("section").innerHTML=found.length?found.map(([name,url])=>`<a href="${esc(url)}">${esc(name)}${icon("right")}</a>`).join(""):"没有匹配的项目";
    };
    input.oninput();
    if(!ui.devices?.length)active?.context.catalog().then(()=>input.oninput()).catch(()=>{});
  }
  el("#search").onclick=search;
  window.addEventListener("keydown",e=>{
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"&&logged&&!sheet.open){e.preventDefault();search()}
  });
  el("#bell").onclick=()=>go("alerts");
  const badge=(text,tone="gray")=>`<span class="pc-badge ${esc(tone)}">${esc(text)}</span>`;
  function context(key,id){
    const root=document.createElement("div");root.className="pc-view";
    const owner=active=new AbortController(),{signal}=owner;
    const current=()=>!signal.aborted;
    const inflight=new Map();
    function get(p){
      if(!inflight.has(p))inflight.set(p,api(p,undefined,"GET",signal).finally(()=>inflight.delete(p)));
      return inflight.get(p);
    }
    let directory,metadata;
    const resources=()=>metadata??=get("/api/admin/resources").then(r=>Array.isArray(r?.devices)?r:null)
      .catch(err=>{if(err.status===503||err.status===403)return null;throw err});
    async function catalog(){
      const [result,index]=await Promise.all([directory??=get("/api/capabilities"),resources()]);
      const devices=(result.devices||[]).filter(d=>d.device_id!=="ezviz");
      if(!devices.some(d=>d.device_id==="tmall"))devices.push({device_id:"tmall",device_type:"tmall",name:"天猫精灵",room:"全屋",properties:[],actions:[]});
      if(index){
        const byId=new Map(index.devices.map(d=>[d.device_id,d]));
        const kinds=new Map(index.categories.map(c=>[c.id,c.name]));
        for(let i=devices.length-1;i>=0;i--){
          const row=byId.get(devices[i].device_id);
          if(!row)continue;
          if(row.removed||row.hidden){devices.splice(i,1);continue}
          devices[i]={...devices[i],name:row.name,room:row.room,meta:row,category:kinds.get(row.category_id)};
        }
        devices.sort((a,b)=>Number(!!b.meta?.favorite)-Number(!!a.meta?.favorite)||(a.meta?.sort_order??0)-(b.meta?.sort_order??0));
      }
      if(current())ui.devices=devices.map(d=>[[d.room,d.name].filter(Boolean).join(" · "),path("devices/"+encodeURIComponent(d.device_id))]);
      return devices;
    }
    const send=(p,b={},m="POST")=>current()?api(p,b,m,signal):Promise.reject(Error("页面已离开"));
    owner.context={profile:ui.profile||"family",root,key,id,query:new URLSearchParams(location.search),el,esc,icon,badge,get,send,request:(p,b)=>b&&/^\/api\/ezviz\/[^/]+\/ptz\/stop$/.test(p)?request(p,b):b?send(p,b):get(p),
      signal,current,catalog,resources,cleanup:fn=>signal.addEventListener("abort",fn,{once:true}),
      on:(target,event,fn)=>target.addEventListener(event,fn,{signal}),
      panel:(...args)=>current()?panel(...args):document.createElement("div"),close:()=>current()&&close(),
      toast:(...args)=>current()&&toast(...args),confirm:async msg=>current()&&window.confirm(msg),
      refresh:()=>current()&&render(scrollY),go:k=>current()&&go(k),back};
    return owner.context;
  }
  function highlight(key,id){
    const {title,group}=names.get(key);
    const link=el(`nav a[href="${path(key)}"]`);
    el("nav [aria-current]")?.removeAttribute("aria-current");
    link.setAttribute("aria-current","page");
    const folder=link.closest("details");
    if(folder)folder.open=true;
    if(!mini())link.scrollIntoView({block:"nearest"});
    const sub=id?(id==="new"?"新建":key==="devices"?"设备详情":"编辑"):"";
    document.title=(sub||title)+" · SmartHome 智能家居管理平台";
    el(".pc-crumb").innerHTML=`<span>${group}</span>${icon("right")}<a href="${path(key)}">${title}</a>${sub?icon("right")+sub:""}`;
    const page=el(".pc-title h1");
    page.textContent=title;
    if(id){
      page.replaceChildren(SmartHomeUI.createSubpageBar({title:sub,onBack:back}));
      stack.push("pc-detail",back);
    }
  }
  async function render(y=0){
    leave();
    const [, ,raw="",detail=""]=location.pathname.split("/");
    const key=names.has(raw)?raw:"";
    let id="";try{id=decodeURIComponent(detail)}catch{}
    const ctx=context(key,id);
    highlight(key,id);
    const ws=el("#workspace");
    ws.dataset.page=key;
    ws.replaceChildren(ctx.root);
    ctx.root.innerHTML='<div class="pc-box pc-muted">正在读取数据…</div>';
    window.scrollTo(0,0);
    const stamp=el("#timestamp");
    stamp.textContent="正在更新…";el("#refresh").disabled=true;
    try{
      if(key)await pages[key](ctx);
      else {
        ui.request=ctx.get;
        window.mountAdminOverview(ui);
        const diag=await ctx.get("/api/system/diagnostics");
        if(!ctx.current())return;
        await ui.render(diag,ctx.current);
      }
      if(!ctx.current())return;
      stamp.textContent=document.body.dataset.snapshot?document.body.dataset.snapshot:"更新于 "+new Date().toLocaleTimeString("zh-CN");
      if(y)window.scrollTo(0,y);
    }catch(err){
      if(!ctx.current())return;
      ws.replaceChildren(ctx.root);
      ctx.root.innerHTML='<div class="pc-box" role="alert">暂时无法加载，请稍后重试。 <button class="pc-btn">重新加载</button></div>';
      ctx.root.querySelector("button").onclick=()=>render();
      stamp.textContent="更新失败";
      if(err instanceof TypeError)console.error(err);
    }finally{if(ctx.current())el("#refresh").disabled=false}
  }
  el("#refresh").onclick=()=>render(scrollY);
  window.addEventListener("pagehide",leave);
  function enter(){
    logged=true;
    el("#access").hidden=true;el("#console").hidden=false;
    history.replaceState({pcNav:history.state?.pcNav},"");
    render();
  }
  el("#login").onsubmit=async e=>{
    e.preventDefault();
    const input=el("#login input"),msg=el("#login output"),btn=el("#login button");
    btn.disabled=true;msg.textContent="";
    try{
      const res=await request("/api/auth/login",{password:input.value});
      if(res.authenticated)enter();else throw new Error();
    }catch{msg.textContent="未能登录，请检查密码或稍后再试"}
    finally{btn.disabled=false;input.value=""}
  };
  window.addEventListener("pageshow",e=>{if(e.persisted)location.reload()});
  window.addEventListener("DOMContentLoaded",async()=>{
    try{if((await request("/api/auth/status")).authenticated)enter();else lock()}
    catch{lock();el("#login output").textContent="会话验证失败，请检查连接"}
  });
})();
