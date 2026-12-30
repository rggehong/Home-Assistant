// Real cookie auth + unmodified SSE and snapshot transport. Local test input through stdin only.
const {chromium}=require(process.env.PLAYWRIGHT_PATH||"playwright");
const {spawn}=require("node:child_process");
const {randomBytes}=require("node:crypto");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const out=process.env.PC_EVIDENCE_DIR||".venv/pc15-live";
const root=path.resolve(__dirname,"..");

(async()=>{
  const fixture=fs.mkdtempSync(path.join(require("node:os").tmpdir(),"pc15-check-"));
  const secret=randomBytes(32).toString("hex");
  let sandbox,browser;
  const startServer=port=>{
    sandbox=spawn(process.env.PC_PYTHON||"python",["-B","-X","utf8","scripts/pc_sandbox.py",String(port),"--pc15"],
      {cwd:root,stdio:["pipe","pipe","inherit"],env:{...process.env,PC15_FIXTURE:fixture}});
    sandbox.stdin.write(secret+"\n");
    return new Promise((resolve,reject)=>{
      const t=setTimeout(()=>reject(Error("sandbox timeout")),13000);
      sandbox.once("exit",()=>{clearTimeout(t);reject(Error("sandbox exit"))});
      sandbox.stdout.on("data",buf=>{
        const m=String(buf).match(/READY (\d+)/);
        if(m){clearTimeout(t);resolve("http://127.0.0.1:"+m[1])}
      });
    });
  };
  const shutdown=async()=>{
    if(!sandbox||sandbox.exitCode!=null||sandbox.signalCode!=null)return;
    await new Promise(resolve=>{sandbox.once("exit",resolve);sandbox.stdin.end();sandbox.kill()});
  };
  try{
    const origin=await startServer(0);
    fs.mkdirSync(out,{recursive:true});
    browser=await chromium.launch({channel:"chrome"});
    const errors=[],requests={};
    const userPass=randomBytes(20).toString("hex")+"Ww!";
    const context=async()=>{
      const ctx=await browser.newContext({locale:"zh-CN",timezoneId:"Asia/Shanghai",
        serviceWorkers:"block",viewport:{width:1366,height:768}});
      ctx.setDefaultTimeout(7000);
      await ctx.route("**/*",route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
      await ctx.addInitScript(()=>{
        window.stats={streams:0,opened:0,maximum:0,timers:new Set(),events:[]};
        const native=window.EventSource;
        window.EventSource=class extends native{
          constructor(...args){
            super(...args);
            stats.opened++;stats.streams++;
            stats.maximum=Math.max(stats.maximum,stats.streams);
            this.addEventListener("message",event=>stats.events.push(...JSON.parse(event.data).events));
          }
          close(){if(!this.stopped)stats.streams--;this.stopped=true;super.close()}
        };
        const start=window.setInterval,stop=window.clearInterval;
        window.setInterval=(...args)=>{const id=start(...args);stats.timers.add(id);return id};
        window.clearInterval=id=>{stats.timers.delete(id);stop(id)};
      });
      ctx.on("page",page=>{
        page.on("pageerror",error=>errors.push(error.message));
        page.on("request",req=>{
          const p=new URL(req.url()).pathname;
          if(p.startsWith("/api/"))requests[p]=(requests[p]||0)+1;
        });
      });
      return ctx;
    };
    const admin=await context(),reader=await context();
    const ready=p=>p.waitForSelector('#syncSettings[data-mode="实时同步中"]');
    const login=async(ctx,name="",key=secret)=>{
      const p=await ctx.newPage();
      await p.goto(origin+"/admin/devices");
      await p.locator("#login [name=username]").fill(name);
      await p.locator("#login input[type=password]").fill(key);
      await p.locator("#login button").click();
      await ready(p);
      await p.waitForSelector("#listing [data-more]");
      return p;
    };
    const p=await login(admin);
    const created=await admin.request.post(origin+"/api/admin/users",{
      headers:{Origin:origin},data:{name:"隔离只读",role:"viewer",username:"pc15view",devices:["plug"],password:userPass}});
    assert.equal(created.status(),200);
    const {id}=await created.json();
    const q=await login(reader,"pc15view",userPass);
    const snapshot=async ctx=>(await ctx.request.get(origin+"/api/realtime/snapshot")).json();
    const report=n=>sandbox.stdin.write(n+"\n");
    const power=(page,n)=>page.waitForFunction(w=>document.querySelector("#listing")?.innerText.includes(w+" W"),n);
    const search=p.locator(".pc-filter input[type=search]");
    await search.fill("插座");
    const start=Date.now();
    report(137);
    await Promise.all([power(p,137),power(q,137)]);
    const latency=Date.now()-start;
    assert.ok(latency<2000,"target 2s");
    assert.equal(await search.inputValue(),"插座");
    const data=await snapshot(reader);
    assert.deepEqual(Object.keys(data.devices),["plug"]);
    for(const key of ["alerts","overview","system"])assert.ok(!(key in data));
    const items=await q.evaluate(()=>stats.events);
    assert.ok(items.some(e=>e.resource_id==="plug"));
    assert.ok(!items.some(e=>e.resource_id==="tv"||e.event_type==="audit.created"));
    await p.screenshot({path:path.join(out,"devices.png")});
    await q.screenshot({path:path.join(out,"viewer.png")});
    const mode=(value)=>p.locator('#syncSettings[data-mode="'+value+'"]').waitFor();
    await p.click("#syncSettings");await p.click("#syncToggle");await mode("已暂停");
    await p.selectOption("#sheet select","15");
    report(146);
    await power(q,146);
    await p.click("#syncNow");await power(p,146);
    await mode("已暂停");
    await p.click("#syncToggle");await ready(p);
    await p.keyboard.press("Escape");
    await p.waitForSelector("dialog[open]",{state:"hidden"});
    const navigate=async key=>{
      await p.evaluate(k=>{
        const a=document.querySelector('nav a[href="/admin/'+k+'"]');
        a.click();
      },key);
      await p.waitForFunction(k=>document.querySelector("#workspace").dataset.page===k&&
        document.querySelector("#timestamp").textContent.includes("同步于")&&
        !document.querySelector("#refresh").disabled,key);
    };
    await navigate("rooms");
    await p.locator("#workspace [data-rs=new]").first().click();
    const field=p.locator("dialog [name=name]");
    await field.fill("未保存的房间");
    await field.focus();
    const written=await admin.request.post(origin+"/api/admin/resources/rooms",
      {headers:{Origin:origin},data:{name:"其他页面修改"}});
    assert.equal(written.status(),200);
    await p.waitForFunction(()=>document.querySelector("#notice")?.textContent.includes("台账有更新"));
    assert.equal(await field.inputValue(),"未保存的房间");
    assert.ok(await field.evaluate(el=>el===document.activeElement));
    await p.keyboard.press("Escape");
    await p.waitForSelector("dialog[open]",{state:"hidden"});
    await p.click("#refresh");
    await p.getByText("其他页面修改",{exact:true}).waitFor();
    const stats=page=>page.evaluate(()=>({streams:window.stats.streams,maximum:window.stats.maximum,
      intervals:window.stats.timers.size,opened:window.stats.opened}));
    const before=await stats(p);
    const keys=["ledger","devices","roles","audit","categories","history","realtime","users","rooms","brands"];
    for(let i=0;i<100;i++)await navigate(keys[i%keys.length]);
    const after=await stats(p);
    assert.deepEqual(after,before);
    assert.equal(after.maximum,1);
    await navigate("devices");
    await p.locator(".pc-filter input[type=search]").fill("插座");
    await admin.setOffline(true);
    await mode("连接异常");
    report(178);
    await power(q,178);
    await admin.setOffline(false);
    await ready(p);await power(p,178);
    const old=(await snapshot(admin)).stream_id;
    await shutdown();
    await startServer(new URL(origin).port);
    assert.notEqual((await snapshot(admin)).stream_id,old);
    await ready(p);await ready(q);
    await p.waitForFunction(()=>!document.querySelector("#listing").innerText.includes("178 W"));
    assert.equal(await search.inputValue(),"插座");
    report(191);
    await Promise.all([power(p,191),power(q,191)]);
    const revoke=await admin.request.patch(origin+"/api/admin/users/"+id,{headers:{Origin:origin},data:{enabled:false}});
    assert.equal(revoke.status(),200);
    await q.waitForSelector("#login:visible");
    assert.equal((await stats(q)).streams,0);
    assert.equal((await reader.request.get(origin+"/api/realtime/snapshot")).status(),401);
    assert.deepEqual(errors,[]);
    assert.ok(!Object.keys(requests).some(p=>/^\/api\/(plug|tv|ezviz|hotata|purifier)/.test(p)));
    const result={latency,before,after,requests,errors};
    console.log(JSON.stringify(result));
  } finally {
    await shutdown();if(browser)await browser.close();
    if(path.basename(fixture).startsWith("pc15-check-")&&path.dirname(fixture)===require("node:os").tmpdir())
      fs.rmSync(fixture,{recursive:true,maxRetries:3});
  }
})().catch(err=>{console.error(err);process.exitCode=1});
