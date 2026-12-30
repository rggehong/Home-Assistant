// Real ASGI + temporary migrated DB, with all hardware routes denied at the sandbox boundary.
const {chromium}=require(process.env.PLAYWRIGHT_PATH||"playwright");
const {spawn}=require("node:child_process");
const {randomBytes}=require("node:crypto");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const root=path.resolve(__dirname,"..");
const out=process.env.PC_EVIDENCE_DIR||".venv/admin-integration";
(async()=>{
  const server=spawn(process.env.PC_PYTHON||(process.platform==="win32"?".venv/Scripts/python.exe":"python"),
    ["-B","-X","utf8","scripts/pc_sandbox.py","0"],{cwd:root,stdio:["pipe","pipe","inherit"]});
  const secret=randomBytes(32).toString("hex");
  server.stdin.end(secret+"\n");
  let browser;
  try{
    const origin=await new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>reject(Error("sandbox timeout")),13000);
      server.once("exit",()=>{clearTimeout(timeout);reject(Error("sandbox failed"))});
      server.stdout.on("data",chunk=>{
        const match=chunk.toString().match(/READY (\d+)/);
        if(match){clearTimeout(timeout);resolve("http://127.0.0.1:"+match[1])}
      });
    });
    browser=await chromium.launch({channel:"chrome"});
    const page=await browser.newPage({locale:"zh-CN",timezoneId:"Asia/Shanghai",serviceWorkers:"block"});
    page.setDefaultTimeout(5200);
    await page.route("**/*",r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
    const errors=[];
    page.on("pageerror",e=>errors.push(e.name));
    page.on("response",r=>{if(r.status()>=400)errors.push([new URL(r.url()).pathname,r.status()])});
    await page.goto(origin+"/admin/rooms");
    await page.locator("#login input[type=password]").fill(secret);
    await page.locator("#login button").click();
    await page.waitForSelector('#workspace [data-rs=new]');
    const go=async key=>{
      await page.goto(origin+"/admin/"+key);
      await page.waitForFunction(()=>/同步于|更新失败/.test(document.querySelector("#timestamp").innerText));
      assert.equal(await page.locator("#workspace [role=alert]").count(),0,key);
    };
    await page.locator("#workspace [data-rs=new]").first().click();
    await page.locator("dialog [name=name]").fill("验收书房");
    await page.locator("dialog [name=name]").press("Enter");
    await page.waitForSelector("dialog",{state:"hidden"});
    await go("rooms");
    assert.match(await page.locator("#workspace").innerText(),/验收书房/);
    for(const [width,height] of [[1366,768],[1440,900],[1920,1080],[2560,1440]]){
      await page.setViewportSize({width,height});
      fs.mkdirSync(path.join(out,String(width)),{recursive:true});
      for(const key of ["ledger","rooms","categories","brands","onboarding","capabilities","realtime","history","energy","performance","users","roles","audit"]){
        await go(key);
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),key);
        await page.screenshot({path:path.join(out,String(width),key+".png"),animations:"disabled"});
      }
    }
    await go("history");
    const [csv]=await Promise.all([page.waitForEvent("download"),page.locator("[data-an=export]").click()]);
    assert.equal(await csv.failure(),null);
    assert.match(fs.readFileSync(await csv.path(),"utf8"),/electric_power/);
    await go("energy");
    assert.match(await page.locator("#workspace").innerText(),/已接入设备用电量/);
    await go("users");
    await page.locator("#adminUsers [data-id-action=new]").click();
    const form=page.locator(".id-form"),pwd=randomBytes(20).toString("hex")+"Uu!";
    await form.locator("[name=username]").fill("reviewer");
    await form.locator("[name=name]").fill("只读测试");
    await form.locator("[name=role]").selectOption("viewer");
    await form.locator("[name=devices][value=plug]").check();
    for(const k of ["password","repeat"])await form.locator("[name="+k+"]").fill(pwd);
    page.once("dialog",d=>d.accept());
    await form.locator("[type=submit]").click();
    await page.getByText("只读测试",{exact:true}).first().waitFor();
    await go("audit");
    await page.locator("[data-id-action=detail]").first().click();
    await page.waitForSelector("dialog[open]");
    await page.screenshot({path:path.join(out,"audit-detail.png")});
    const viewer=await browser.newPage({locale:"zh-CN",timezoneId:"Asia/Shanghai",serviceWorkers:"block"});
    viewer.setDefaultTimeout(5200);
    await viewer.route("**/*",r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
    viewer.on("pageerror",e=>errors.push(e.name));
    await viewer.goto(origin+"/admin/devices");
    await viewer.locator("#login [name=username]").fill("reviewer");
    await viewer.locator("#login input[type=password]").fill(pwd);
    await viewer.locator("#login button").click();
    await viewer.waitForSelector("#listing [data-more]");
    assert.equal(await viewer.locator("#listing [data-more]").count(),1);
    assert.equal(await viewer.locator("#menu a[href='/admin/users']").count(),0);
    assert.equal(await viewer.locator("#exportRows").isVisible(),false);
    assert.equal((await viewer.request.get(origin+"/api/admin/users")).status(),403);
    await viewer.screenshot({path:path.join(out,"scoped-viewer.png")});
    await viewer.close();
    assert.deepEqual(errors,[]);
    console.log("ASGI isolated room write/read and 4 widths OK");
  } finally {if(browser)await browser.close();server.kill()}
})().catch(e=>{console.error(e);process.exitCode=1});
