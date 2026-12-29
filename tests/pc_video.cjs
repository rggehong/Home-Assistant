// Standalone browser contract: PLAYWRIGHT_PATH=<local module> node tests/pc_video.cjs
// Never connect to a backend. All requests must resolve to in-memory fixtures or local assets.
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");

async function checkVideo() {
  const {chromium}=require(process.env.PLAYWRIGHT_PATH||"playwright");
  const browser=await chromium.launch({channel:"chrome"});
  try {
    const page=await browser.newPage({serviceWorkers:"block",viewport:{width:1366,height:768}});
    page.setDefaultTimeout(3800);
    const base="http://127.0.0.1:19872";
    const root=path.resolve(__dirname,"../app/static");
    const traffic=[],errors=[];
    const cameras=["客厅","卧室"].map((room,i)=>({
      id:"cam"+i,name:room+"摄像头",online:true,cloud_linked:true,cloud_online:true,defence:true,
      privacy_mask:false,indicator_light:true,sd_card_ok:true,cloud_storage_active:false,
      capabilities:{ptz:true,ptz_left_right:!i,ptz_top_bottom:true,zoom:!i,ptz_presets:true,ptz_mirror:true,defence:true,privacy_mask:true,live_sub:true,
        live_hd:true,local_capture:true,indicator_light:true,audio_listen:true},
      presets:[{name:"测试点",preset_index:1}],
    }));
    const sample={id:"photo",camera_id:"cam0",camera_name:"客厅摄像头"};
    const responses={
      "/api/auth/status":{authenticated:true},
      "/api/admin/me":{id:"legacy",username:"legacy",role:"super",all_devices:true,permissions:["device.view","device.control","device.configure","resource.manage","scene.run","automation.manage","timer.manage","data.read","data.export","system.manage","user.manage","role.manage","audit.read","video.live","video.playback","video.privacy","video.ptz","video.audio","video.capture","video.events","video.settings","health.read"]},
      "/api/ezviz":{cameras},
      "/api/ezviz/templates":{templates:[]},
      "/api/ezviz/stats":{rows:[{day:"2026-02-01",call_count:4,error_count:0},{day:"2026-02-01",call_count:5,error_count:1}]},
      "/api/ezviz/cam0/stream-info":{camera_id:"cam0",quality:"sub",resolution:"640x360",video_codec:"h264",has_audio:false},
      "/api/ezviz/captures":{captures:[{...sample,created_at:"2026-02-01T00:00:00Z"}]},
      "/api/ezviz/events":{events:[{...sample,summary:"测试消息",occurred_at:"2026-02-01T00:00:00Z",acknowledged:false}]},
    };
    page.on("pageerror",e=>errors.push(e.message));
    page.on("dialog",dialog=>dialog.accept());
    await page.route("**/*",route=>{
      const req=route.request(),url=new URL(req.url()),p=url.pathname;
      if(url.origin!==base){errors.push("Unexpected outbound request");return route.abort()}
      if(p.startsWith("/admin")){
        const body=fs.readFileSync(path.join(root,"admin/index.html"),"utf8");
        return route.fulfill({body,contentType:"text/html"});
      }
      if(p.startsWith("/static/")||p==="/favicon.ico"){
        const file=path.join(root,p==="/favicon.ico"?"favicon.ico":p.slice(8));
        if(!file.startsWith(root+path.sep)||!fs.existsSync(file))return route.abort();
        return route.fulfill({path:file});
      }
      if(!p.startsWith("/api/"))return route.abort();
      traffic.push([req.method(),p]);
      if(p.endsWith("live.mjpeg")||p.endsWith("image")){
        return route.fulfill({contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><text y="16">TEST</text></svg>'});
      }
      if(p.endsWith("/privacy"))cameras[0].privacy_mask=req.postDataJSON().enabled;
      return route.fulfill({json:responses[p]||{ok:true}});
    });
    const click=op=>page.locator("[data-v='"+op+"']").first().click();
    const count=suffix=>traffic.filter(([,p])=>p.endsWith(suffix)).length;
    const navigate=async name=>{
      await page.locator("nav a[href='/admin/"+name+"']").click();
      await page.waitForURL("**/admin/"+name);
    };
    await page.goto(base+"/admin/video");
    await page.waitForSelector(".vc-studio");
    for(const [width,height] of [[1366,768],[1440,900],[1920,1080],[2560,1440]]){
      await page.setViewportSize({width,height});
      const result=await page.evaluate(()=>({
        width:document.documentElement.scrollWidth,
        bottom:document.querySelector(".vc-studio").getBoundingClientRect().bottom,
        overflow:[...document.querySelectorAll(".vc-studio .pc-box")].filter(n=>n.scrollWidth>n.clientWidth+2).map(x=>x.className)
      }));
      assert.equal(result.width,width);
      assert.ok(result.bottom<=height);
      assert.deepEqual(result.overflow,[]);
      if(process.env.PC_VIDEO_SHOTS)await page.screenshot({path:path.join(process.env.PC_VIDEO_SHOTS,width+".png")});
    }
    await page.locator("[data-v=layout][data-value='4']").click();
    assert.equal(await page.locator(".vc-cell").count(),4);
    assert.equal(count("live.mjpeg"),0);
    assert.equal(count("stream-info"),0);
    assert.equal(await page.locator(".vc-retry input").isChecked(),false);
    await click("start");await page.waitForSelector(".vc-cell img");
    await click("codec");
    await page.locator(".vc-info").getByText(/640x360/).waitFor();
    assert.equal(await page.locator("[data-v=sound]").isDisabled(),true);
    assert.equal(count("live.mp3"),0);
    await click("zoom");await click("zoom");
    await click("fullscreen");await page.waitForSelector(".vc-stage:fullscreen");
    await click("fullscreen");await page.waitForFunction(()=>!document.fullscreenElement&&!history.state?.pcFull);
    assert.equal(await page.locator(".vc-cell img").count(),1);
    await page.locator("[data-v=layout][data-value='2']").click();
    await page.locator("[data-v=start]").click();
    await page.waitForSelector(".vc-cell:nth-child(2) img");
    await click("layout");
    assert.equal(count("live.mjpeg"),2);
    assert.equal(await page.locator(".vc-cell img").count(),1);
    await click("choose");
    assert.equal(await page.locator(".vc-cell img").count(),0);
    await click("settings");await page.waitForSelector(".vc-settings");
    assert.equal(count("/stats"),0);
    await page.locator(".vc-stats summary").click();
    await page.locator(".vc-stats tbody").waitFor();
    assert.deepEqual(await page.locator(".vc-stats td").allTextContents(),["2026-02-01","9","1"]);
    await page.keyboard.press("Escape");await page.waitForSelector("dialog",{state:"hidden"});
    await Promise.all([
      page.waitForResponse(r=>r.url().endsWith("/ptz/stop")),
      page.locator("[data-dir=left]").click(),
    ]);
    assert.equal(count("/ptz/start"),1);assert.equal(count("/ptz/stop"),1);
    await click("play");await page.waitForSelector(".vc-cell img");
    await click("settings");await page.waitForSelector(".vc-settings");
    await page.keyboard.press("Escape");
    await page.waitForFunction(()=>!document.querySelector("dialog").open&&!history.state?.pcLayer);
    assert.equal(await page.locator(".vc-cell img").count(),1);
    await click("privacy");await page.waitForSelector(".vc-still");
    assert.equal(count("/privacy"),1);
    assert.equal(await page.locator("[data-v=play]").isDisabled(),true);
    assert.equal(await page.locator("[data-v=capture]").isDisabled(),true);
    assert.equal(await page.locator("[data-dir=left]").isDisabled(),true);
    await navigate("gallery");await click("view");await page.waitForSelector(".vc-viewer img");
    await click("scale");await page.goBack();await page.waitForSelector("dialog",{state:"hidden"});
    await navigate("events");
    await Promise.all([page.waitForResponse(r=>r.url().endsWith("/events/ack")),click("ack")]);
    assert.equal(count("/events/ack"),1);
    await navigate("playback");await page.locator(".vc-playback button").click();
    await page.getByText("未返回可播放的录像").waitFor();
    assert.equal(await page.locator(".vc-playback video").evaluate(v=>v.muted),true);
    await page.goBack();await page.waitForSelector(".vc-events");
    assert.equal(count("live.mjpeg"),3);assert.equal(count("/playback"),1);
    await navigate("video");
    await page.locator("[data-v=layout][data-value='4']").click();
    await page.locator("[data-v=choose][data-value=cam1]").click();
    await page.reload();await page.waitForSelector(".vc-grid[data-layout='4']");
    assert.equal(await page.locator(".vc-selected").getAttribute("data-value"),"cam1");
    assert.equal(count("live.mjpeg"),3);
    assert.equal(await page.locator("[data-dir=left]:enabled,[data-dir=up_left]:enabled").count(),0);
    assert.equal(await page.locator("[data-dir=up]:enabled").count(),1);
    assert.equal(await page.locator("[data-dir=zoom_in]").count(),0);
    await page.locator("[data-dir=up]").focus();
    await page.keyboard.down("Space");
    await Promise.all([page.waitForResponse(r=>r.url().endsWith("/ptz/stop")),navigate("gallery")]);
    await page.keyboard.up("Space");
    assert.equal(count("/ptz/start"),2);assert.equal(count("/ptz/stop"),2);
    cameras[1].privacy_mask=null;
    cameras[1].sd_card_ok=false;
    await page.goto(base+"/admin/video?device=ezviz:cam1");
    await page.waitForSelector(".vc-studio");
    assert.equal(await page.locator("[data-v=play]").isDisabled(),true);
    assert.equal(await page.locator("[data-v=capture]").isDisabled(),true);
    assert.equal(await page.locator("[data-dir=up]").isDisabled(),true);
    await page.locator(".vc-flags").getByText(/未检测到存储卡/).waitFor();
    assert.equal(count("live.mjpeg"),3);
    assert.equal(count("live.mp3"),0);
    assert.equal(count("/capture"),0);
    assert.equal(count("/privacy"),1);
    // Render detached workspaces without the shell permission router. Denied routes must not fetch.
    const permissions=await page.evaluate(async cameras=>{
      const root=document.createElement("div");
      const ctx={root,can:key=>key==="video.live",query:new URLSearchParams(),catalog:async()=>[],
        get:async path=>{if(path!=="/api/ezviz")throw Error("Unexpected read");return {cameras}},
        current:()=>true,on:()=>{},icon:()=>"",badge:()=>"",cleanup:()=>{}};
      await window.AdminPages.video(ctx);
      const controls=root.querySelectorAll("[data-v=sound],[data-v=capture],[data-v=privacy],[data-v=settings],[data-dir],.vc-links a").length;
      const allowed=root.querySelectorAll("[data-v=start]").length;
      ctx.can=()=>false;
      ctx.get=async()=>{throw Error("Unauthorized read")};
      for(const key of ["video","events","gallery","playback"])await window.AdminPages[key](ctx);
      return {controls,allowed};
    },cameras.map(c=>({...c,privacy_mask:false})));
    assert.deepEqual(permissions,{controls:0,allowed:1});
    assert.deepEqual(errors,[]);
    console.log("PC-05: four layouts, stream ownership, privacy, PTZ, gallery, events and playback passed");
  } finally {await browser.close()}
}
if(require.main===module&&!process.env.NODE_TEST_CONTEXT)checkVideo().catch(e=>{console.error(e);process.exitCode=1});
module.exports={checkVideo};
