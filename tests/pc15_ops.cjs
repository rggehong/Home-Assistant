// Offline projections. No browser, server or hardware required for these unit tests.
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const source=file=>fs.readFileSync(path.join(__dirname,"../app/static/admin",file+".js"),"utf8");

function page(){
  const gridUpdates=[],subscriptions=[];
  const window={AdminPages:{},AdminGrid:{
    grid(_ctx,_title,_headers,rows,options){
      const draw={update(rows,before){gridUpdates.push({rows,before})}};
      draw.update(rows,options.before);
      return draw;
    },facts:(_ctx,values)=>JSON.stringify(values),dt:x=>x||"—",status:(_ctx,value)=>value,clean:String
  }};
  vm.runInNewContext(source("ops"),{window});
  const root={addEventListener(){},querySelector(){return {}},querySelectorAll(){return []}};
  const ctx={root,query:new URLSearchParams(),live:{watch:sub=>subscriptions.push(sub)},current:()=>true,
    on:(el,key,fn)=>el[key]=fn,esc:x=>String(x).replaceAll("<","&lt;"),badge:x=>x,
    catalog:async()=>[{device_id:"dev",room:"测试",name:"测试设备",properties:[]}],can:()=>true};
  return {pages:window.AdminPages,subscriptions,ctx,gridUpdates};
}

test("alerts subscribe without scans, distinguish no sample, errors and warnings",async()=>{
  const {ctx,pages,subscriptions,gridUpdates}=page();
  await pages.alerts(ctx);
  const sub=subscriptions[0];
  assert.ok(sub.events.includes("alert.*"));
  const sample=(alerts,checked_at)=>sub.run({events:[],snapshot:{alerts:{alerts,count:checked_at?alerts.length:null,checked_at,config:{}}}});
  await sample([],null);
  assert.match(gridUpdates.at(-1).before,/待检测|尚未检测|等待检测/);
  await sample([{id:"low",severity:"warning",title:"低",device:"一"},{id:"high",severity:"error",title:"<高>",device:"二"}],"2026-04-05T12:00:00Z");
  assert.equal(gridUpdates.at(-1).rows[0].tag,"异常");
  assert.doesNotMatch(gridUpdates.at(-1).rows[0].cells.join(""),/<高>/);
  await sample([],"2026-04-05T12:05:00Z");
  assert.equal(gridUpdates.at(-1).rows.length,0);
});

test("diagnostics uses catalog and cache; stale and missing are not offline",async()=>{
  const {ctx,pages,subscriptions,gridUpdates}=page();
  await pages.diagnostics(ctx);
  const sub=subscriptions[0];
  assert.equal(sub.seconds,15);
  for(const [quality,online,tag] of [["reported",true,"在线"],["reported",false,"离线"],["cached",true,"在线"],["stale",false,"未知"],["unknown",null,"未知"]]){
    await sub.run({events:[],snapshot:{devices:{dev:{quality,online,observed_at:1}}}});
    assert.equal(gridUpdates.at(-1).rows[0].tag,tag);
  }
});

test("out-of-order catalog results and aborted requests cannot repaint an abandoned view",async()=>{
  const {ctx,pages,subscriptions,gridUpdates}=page();
  await pages.diagnostics(ctx);
  const load=ctx.catalog;
  let release;
  ctx.catalog=()=>new Promise(resolve=>release=resolve);
  const update=online=>subscriptions[0].run({events:[],snapshot:{devices:{dev:{quality:"reported",online}}}});
  const first=update(false);
  ctx.catalog=load;
  await update(true);
  release(await load());await first;
  assert.equal(gridUpdates.at(-1).rows[0].tag,"在线");
  const count=gridUpdates.length;
  ctx.current=()=>false;
  await update(false);
  assert.equal(gridUpdates.length,count);
});

test("alert details follow one stable id and do not conflate unavailable with recovered",async()=>{
  const {ctx,subscriptions,gridUpdates}=page();
  const detail={};
  ctx.panel=()=>detail;
  const window={AdminPages:{},AdminGrid:{
    patch:(host,html)=>host.html=html,clean:String,dt:x=>x||"—",status:(_,v)=>v,
    facts:()=>"",grid:()=>({update:rows=>gridUpdates.push(rows)})
  }};
  vm.runInNewContext(source("ops"),{window});
  await window.AdminPages.alerts(ctx);
  const row={id:"aa",severity:"warning",device:"测试",title:"读数",detail:"说明"};
  const update=(alerts,checked_at="2026-04-05T12:00:00Z")=>subscriptions[0].run({snapshot:{alerts:{checked_at,alerts}}});
  update([row,row]);assert.equal(gridUpdates.at(-1).length,1);
  ctx.root.click({target:{closest:()=>({dataset:{alert:"aa"}})}});
  assert.match(detail.html,/说明/);
  update([{...row,detail:"新说明"}]);assert.match(detail.html,/新说明/);
  update([],null);assert.match(detail.html,/待检测/);
  update([{...row,id:"other"}]);assert.match(detail.html,/已恢复/);
});

test("no automatic hardware, heavy diagnostic route or private polling loop",()=>{
  for(const mod of ["overview","ops"]){
    assert.doesNotMatch(source(mod),/["']\/api\/(?:alerts["']|overview|system\/diagnostics|devices|discover|ezviz)|\b(?:setInterval|setTimeout)\(|location\.reload/);
  }
});
