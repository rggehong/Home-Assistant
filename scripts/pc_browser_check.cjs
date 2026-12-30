// Default: intercept every request with local test assets. Optional isolated snapshot replay.
const {chromium} = require(process.env.PLAYWRIGHT_PATH || "playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const port=process.env.PC_TEST_PORT;
if(port)assert.match(port,/^\d{1,5}$/);
const base = "http://127.0.0.1:"+(port||"18787");
const pages={"/":"h5.html","/h5":"h5.html","/admin":"admin/index.html","/desktop":"index.html","/favicon.ico":"favicon.ico"};
let revision=0;
function fixture(route,url,noActivity=false){
  const p=url.pathname;
  if(p.startsWith("/api/")){
    const data={
      "/api/auth/status":{authenticated:true},
      "/api/admin/me":{id:"legacy",username:"legacy",role:"super",name:"家庭管理员",all_devices:true,permissions:["device.view","device.control","device.configure","resource.manage","scene.run","automation.manage","timer.manage","data.read","data.export","system.manage","user.manage","role.manage","audit.read","video.live","video.playback","video.privacy","video.ptz","video.audio","video.capture","video.events","video.settings","health.read"]},
      "/api/system/diagnostics":{ok:true,platform:{device_count:2,online_count:1,offline_count:0,unknown_count:1}},
      "/api/capabilities":{devices:["甲","乙"].map(room=>({room,name:"空调",device_id:room,device_type:"ac"}))},
      "/api/automations/activity":{as_of:"2026-04-05T12:00:01+08:00",hours:{"2026-04-05 12":12},
        days:[{day:"2026-04-05",counts:{completed:12}},{day:"2026-04-01",counts:{failed:1}}],
        recent:Array.from({length:12},()=>({name:"<b>规则</b>",started_at:"2026-04-05T04:00:00Z",status:"completed"}))},
      "/api/alerts":{alerts:[],config:{}},
      "/api/overview":{summary:{},alerts:[],active_devices:[],devices:[]},
      "/api/ezviz":{cameras:[]},"/api/automations/capabilities":{devices:[],scenes:[]},
    };
    data["/api/realtime/snapshot"]={stream_id:"mock",revision,
      devices:{"甲":{online:true,observed_at:null,revision:0,quality:"cached",state:{}}},
      system:data["/api/system/diagnostics"],overview:{activity:noActivity?null:data["/api/automations/activity"]},
      alerts:{...data["/api/alerts"],checked_at:"2026-04-05T12:00:01+08:00",count:0}};
    if(revision){
      const snap=data["/api/realtime/snapshot"];
      data["/api/capabilities"].devices[1].room="新房间";
      snap.devices["甲"]={quality:"reported",online:false,observed_at:1,revision,state:{}};
      snap.system.schedulers={automation_enabled:2,timers_v2:{today_pending_count:3}};
      snap.alerts.count=1;snap.alerts.alerts=[{id:"demo",severity:"warning"}];
      snap.overview.activity.days[0].counts.completed=13;
      snap.overview.activity.recent[0].status="failed";
    }
    return route.fulfill({json:data[p]||[]});
  }
  if(p.startsWith("/admin/"))return route.fulfill({path:path.join(__dirname,"../app/static/admin/index.html")});
  const file=pages[p]||p.slice(8);
  if((!pages[p]&&!p.startsWith("/static/"))||file.includes("..")||!/^[\w./-]+$/.test(file))return route.abort();
  return route.fulfill({path:path.join(__dirname,"../app/static",file)});
}
(async()=>{
  const browser=await chromium.launch({channel:"chrome"});
  try {
    const page=await browser.newPage({colorScheme:"dark",serviceWorkers:"block"});
    if(!port)await page.addInitScript(()=>{
      window.EventSource=class{
        constructor(){
          window.testSource=this;
          queueMicrotask(()=>this.onmessage?.({data:JSON.stringify({stream_id:"mock",revision:0,events:[],type:"heartbeat"})}));
        }
        close(){this.onmessage=null}
      };
    });
    const errors=[], blocked=[];
    page.setDefaultTimeout(4600);
    page.on("pageerror",e=>errors.push(e.message));
    await page.route("**/*",route=>{
      const req=route.request();
      const url=new URL(req.url());
      if(url.origin===base && req.method()==="GET")return port?route.continue():fixture(route,url);
      blocked.push(req.method()+" "+new URL(req.url()).pathname);
      return route.abort();
    });
    for(const [width,height] of [[1366,768],[1440,900],[1536,864],[1920,1080],[2560,1440]]){
      await page.setViewportSize({width,height});
      await page.goto(base+"/admin");
      await page.waitForSelector(".pc-stat");
      await page.waitForSelector(".pc-table tbody tr");
      await page.waitForSelector(".pc-legend div");
      const geometry=await page.evaluate(()=>({
        x:document.documentElement.scrollWidth,
        y:document.documentElement.scrollHeight,
        clipped:[...document.querySelectorAll("tbody tr")].some(row=>{
          const bottom=row.closest(".pc-table").getBoundingClientRect().bottom;
          const rect=row.getBoundingClientRect();
          return rect.top<bottom-2 && rect.bottom>bottom+2;
        }),
        overflow:[...document.querySelectorAll("article,.pc-stat strong,.pc-head,td,.pc-tick")].filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>el.className),
        stats:[...document.querySelectorAll(".pc-stat strong")].map(el=>el.textContent)
      }));
      console.log(width,geometry);
      await page.screenshot({path:(process.env.PC_EVIDENCE_DIR||".venv/pc-render")+"/"+width+".png"});
      assert.equal(geometry.x,width);
      assert.equal(geometry.y,height);
      assert.equal(geometry.clipped,false);
      assert.deepEqual(geometry.stats,port?["16","11","3","2","3","0"]:["2","1","0","1","—","—"]);
      assert.deepEqual(geometry.overflow,[]);
    }
    const click=s=>page.locator(s).click();
    const dismiss=async()=>{
      await page.keyboard.press("Escape");
      await page.waitForSelector("dialog",{state:"hidden"});
    };
    if(!port)assert.equal(await page.locator("tbody td b").count(),0);
    assert.equal(await page.innerText(".pc-count b"),port?"57":"12");
    await click("#period button:last-child");
    assert.equal(await page.innerText(".pc-count b"),port?"75":"13");
    await click("#group button:last-child");
    assert.equal(await page.locator(".pc-legend div").count(),port?6:2);
    if(!port){
      revision=1;
      await page.evaluate(()=>{
        const $=s=>document.querySelector(s),table=$(".pc-table");
        table.scrollTop=18;
        window.nodes=[$(".pc-plot svg"),$(".pc-donut"),table,$("#group button:last-child"),table.scrollTop];
        window.testSource.onmessage({data:JSON.stringify({stream_id:"mock",revision:1,type:"events",
          events:[{event_type:"resource.updated",event_id:"mock:1",revision:1}]})});
      });
      await page.waitForFunction(()=>document.querySelector(".pc-legend").textContent.includes("新房间"));
      assert.equal(await page.innerText(".pc-count b"),"14");
      assert.equal(await page.innerText("#activeAlerts"),"告警 1");
      assert.deepEqual(await page.locator(".pc-stat strong").allTextContents(),["2","0","1","1","2","3"]);
      assert.equal(await page.locator("tbody tr .pc-badge").first().innerText(),"失败");
      assert.equal(await page.evaluate(()=>{
        const [svg,ring,table,tab,scroll]=window.nodes;
        return svg.isConnected&&ring.isConnected&&table.isConnected&&table.scrollTop===scroll&&
          document.activeElement===tab&&tab.getAttribute("aria-pressed")==="true"&&
          document.querySelector("#period button:last-child").getAttribute("aria-pressed")==="true";
      }),true);
      revision=0;
    }
    await click("#collapse");await page.reload();await page.waitForSelector(".mini");
    await page.locator("nav summary").first().click();await page.waitForSelector("details[open]");
    await page.reload();await page.waitForSelector("details[open]");
    await page.waitForSelector(".pc-stat");
    await page.keyboard.press("Control+k");
    await page.fill("dialog input","空调");
    assert.equal(await page.locator('dialog section a[href^="/admin/devices/"]').count(),port?3:2);
    await dismiss();
    await click("#account");await page.waitForSelector('dialog a[href="/h5?prefer=mobile"]');await dismiss();
    await click("#bell");await page.waitForURL("**/admin/alerts");
    await page.goBack();await page.waitForSelector(".pc-stat");
    await click("#expand");await page.waitForFunction(()=>!!document.fullscreenElement);
    await click("#expand");await page.waitForFunction(()=>!document.fullscreenElement);
    await page.route("**/api/automations/activity",r=>r.fulfill({status:503,body:"{}"}));
    await page.route("**/api/realtime/snapshot*",r=>fixture(r,new URL(r.request().url()),true));
    await click("#refresh");await page.waitForSelector("#trend .pc-empty");
    await page.waitForFunction(()=>document.querySelector("#trend .pc-empty")?.textContent.includes("暂时无法读取"));
    assert.equal(await page.locator(".pc-stat").count(),6);
    await page.unroute("**/api/automations/activity");
    await page.unroute("**/api/realtime/snapshot*");
    await page.route("**/api/system/diagnostics",r=>r.fulfill({status:401,body:"{}"}));
    await page.route("**/api/realtime/snapshot*",r=>r.fulfill({status:401,body:"{}"}));
    await click("#refresh");await page.waitForSelector("#login");
    assert.equal(await page.locator("#workspace article").count(),0);
    await page.unroute("**/api/system/diagnostics");
    await page.unroute("**/api/realtime/snapshot*");
    await page.goto(base+"/");await page.waitForURL("**/admin");
    await page.goto(base+"/desktop#timers");await page.waitForSelector('.desktop-schedules');
    await page.goto(base+"/desktop#video");await page.waitForSelector("#desktopEzviz");
    await page.goto(base+"/desktop#automations");await page.waitForSelector('#desktopAutomationsHost:not([hidden])');
    await page.goto(base+"/h5?view=schedule");await page.waitForSelector("#timerCenterRoot");
    await page.goto(base+"/admin");await page.waitForSelector(".pc-stat");
    await click("footer a");await page.waitForURL("**/h5");
    await page.goto(base+"/");await page.waitForSelector(".view-nav");
    await page.goto(base+"/admin?prefer=desktop");await page.waitForSelector(".pc-stat");
    await page.goto(base+"/");await page.waitForURL("**/admin");
    await page.evaluate(()=>localStorage.removeItem("smarthome.layout"));
    await page.setViewportSize({width:390,height:844});
    await page.goto(base+"/");await page.waitForSelector(".view-nav");
    await page.setViewportSize({width:1440,height:900});
    await page.addInitScript(()=>Object.defineProperty(navigator,"standalone",{value:true}));
    await page.goto(base+"/");await page.waitForSelector(".view-nav");
    assert.deepEqual(errors,[]);
    assert.deepEqual(blocked,[]);
    console.log("PC browser checks passed");
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
