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
  const links = [
    ["系统概览","grid","/admin"],["设备控制","device","/desktop"],
    ["智能场景","scene","/desktop#scenes"],["自动化规则","flow","/desktop#automations"],
    ["定时任务","clock","#schedules"],["视频监控","camera","/desktop#video"],
    ["告警与消息","bell","#alerts"],["系统状态","pulse","#status"],
  ];
  const controls = [["空调与电视","/desktop#climate"],["厨卫家电","/desktop#kitchen"],["全屋与影音","/desktop#living"]];
  const anchor = ([name,key,url],i) => `<a href="${esc(url)}" title="${esc(name)}" ${i===0?'aria-current="page"':""}>${icon(key)}<span>${esc(name)}</span></a>`;
  const remember = (key,val) => {try {localStorage.setItem("pc."+key,String(val))} catch {}};
  const read = key => {try {return localStorage.getItem("pc."+key)==="true"}catch{return false}};
  el("#menu").innerHTML = `<small>工作台</small>${anchor(links[0],0)}
    <small>设备与联动</small><details ${read("devices")?"open":""}>
    <summary title="设备控制">${icon("device")}<span>设备控制</span>${icon("down")}</summary>
    ${[["全部控制","/desktop"],...controls].map(([name,url])=>`<a href="${url}">${name}</a>`).join("")}</details>
    ${links.slice(2,5).map(x=>anchor(x)).join("")}<small>监控与运维</small>${links.slice(5).map(x=>anchor(x)).join("")}`;
  const folder=el("details");
  folder.ontoggle=()=>remember("devices",folder.open);
  function collapse(value){
    el("#console").classList.toggle("mini",value);
    const button=el("#collapse");
    button.title=value?"展开侧栏":"折叠侧栏";
    button.setAttribute("aria-label",button.title);
    button.setAttribute("aria-expanded",String(!value));
  }
  collapse(read("mini"));
  el("#collapse").onclick=()=>{const next=!el("#console").classList.contains("mini");collapse(next);remember("mini",next)};
  el("summary").onclick=()=>{if(el("#console").classList.contains("mini")){collapse(false);remember("mini",false);folder.open=false}};
  const sheet=el("#sheet"), inner=el("#sheetInner");
  function close(){
    if(history.state?.pcLayer) history.back();
    else sheet.close();
  }
  function panel(title,body){
    inner.replaceChildren(SmartHomeUI.createSubpageBar({title,onBack:close}));
    const content=document.createElement("div");
    content.className="pc-panel";content.innerHTML=body;inner.append(content);
    if(!sheet.open){
      history.pushState({pcLayer:true},"");
      SmartHomeUI.backStack.push("pc-panel",()=>sheet.close());
      sheet.showModal();
    }
    return content;
  }
  sheet.oncancel=e=>{e.preventDefault();close()};
  sheet.onkeydown=e=>{
    if(e.key==="Escape"&&!e.isComposing){e.preventDefault();close()}
  };
  sheet.onclick=e=>{if(e.target===sheet)close()};
  sheet.onclose=()=>SmartHomeUI.backStack.remove("pc-panel");
  window.addEventListener("popstate",()=>{if(sheet.open) SmartHomeUI.backStack.popTop()});
  el("#expand").onclick=async()=>{
    try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen()}
    catch{el("#timestamp").textContent="浏览器未允许全屏"}
  };
  document.onfullscreenchange=()=>{
    const button=el("#expand");
    button.title=document.fullscreenElement?"退出全屏":"全屏";
    button.setAttribute("aria-label",button.title);
    if(document.fullscreenElement)SmartHomeUI.backStack.push("pc-fullscreen",()=>document.exitFullscreen());
    else SmartHomeUI.backStack.remove("pc-fullscreen");
  };
  let session=0;
  function lock(){
    session++;
    ui.devices=[];ui.status=null;
    if(sheet.open)sheet.close();
    el("#workspace").replaceChildren();inner.replaceChildren();
    el("#console").hidden=true;el("#access").hidden=false;el("#checking").hidden=true;
    el("#login").hidden=false;el("#login input").focus();
  }
  const request=(path,body)=>homeRequest(path,{timeoutMs:10000,...(body?{
    method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body),
  }:{})},async response=>{
    if(response.status===401)lock();
    if(!response.ok)throw new Error(String(response.status));
    return response.json();
  });
  const ui={el,icon,esc,panel,request,links,controls};
  el("#account").onclick=()=>{
    const box=panel("家庭账户",`<a href="/h5?prefer=mobile">切换到手机版</a><a href="/desktop">打开原版控制台</a><button>退出登录</button><output></output>`);
    box.querySelector("button").onclick=async()=>{
      try{await request("/api/auth/logout",{});lock()}
      catch{box.querySelector("output").textContent="退出失败，请重试"}
    };
  };
  function search(){
    const box=panel("全局搜索",'<input type="search" placeholder="搜索菜单、设备或房间" aria-label="搜索"><section></section>');
    const input=box.querySelector("input");input.focus();
    input.oninput=()=>{
      const data=[...links.map(([name,,url])=>[name,url]),...controls,...(ui.devices||[])];
      const found=data.filter(([n])=>n.toLowerCase().includes(input.value.trim().toLowerCase()));
      box.querySelector("section").innerHTML=found.length?found.map(([name,url])=>`<a href="${esc(url)}">${esc(name)}${icon("right")}</a>`).join(""):"没有匹配的项目";
    };input.oninput();
  }
  el("#search").onclick=search;
  window.addEventListener("keydown",e=>{
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"&&!el("#console").hidden){e.preventDefault();search()}
  });
  const alerts=()=>panel("告警与消息",`<a href="/desktop#scenes">全屋告警与通知设置${icon("right")}</a>
    <a href="/desktop#automations">自动化规则与执行记录${icon("right")}</a>`);
  el("#bell").onclick=alerts;
  document.addEventListener("click",e=>{
    if(e.target.closest('a[href="#schedules"]')){
      e.preventDefault();
      panel("定时任务",`<a href="/h5?view=schedule">定时中心 V2 与工作流（手机版）${icon("external")}</a>
        <a href="/desktop#timers">旧版定时计划（桌面版）${icon("right")}</a>`);
    }else if(e.target.closest('a[href="#alerts"]')){
      e.preventDefault();alerts();
    }else if(e.target.closest('a[href="#status"]')){
      e.preventDefault();
      if(ui.status)ui.status();else panel("系统状态","暂无运行数据，请刷新概览");
    }
  });
  async function refresh(){
    const button=el("#refresh");
    const current=++session;
    button.disabled=true;
    el("#timestamp").textContent="正在更新…";
    try{
      const data=await request("/api/system/diagnostics");
      if(current!==session)return;
      await ui.render(data,()=>session===current);
      if(current===session)el("#timestamp").textContent=document.body.dataset.snapshot?
        "脱敏快照 · "+document.body.dataset.snapshot:"更新于 "+new Date().toLocaleTimeString("zh-CN");
    }catch{
      if(current===session){
        ui.devices=[];ui.status=null;
        el("#workspace").innerHTML='<article role="alert">暂时无法读取概览，请重试。<button>重新加载</button></article>';
        el("#workspace button").onclick=refresh;el("#timestamp").textContent="更新失败";
      }
    }finally{button.disabled=false}
  }
  el("#refresh").onclick=refresh;
  function enter(){
    el("#access").hidden=true;el("#console").hidden=false;
    refresh();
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
    window.mountAdminOverview?.(ui);
    try{if((await request("/api/auth/status")).authenticated)enter();else lock()}
    catch{lock();el("#login output").textContent="会话验证失败，请检查连接"}
  });
})();
