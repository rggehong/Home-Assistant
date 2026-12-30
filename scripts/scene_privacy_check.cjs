"use strict";
// Chrome uses only an in-memory fake API. No real camera, login, media or network.
const {chromium}=require(process.env.PLAYWRIGHT_PATH||"playwright");
const path=require("node:path"), assert=require("node:assert/strict");
(async()=>{
  const browser=await chromium.launch({channel:"chrome"});
  try {
    const page=await browser.newPage({viewport:{width:320,height:700},serviceWorkers:"block"});
    const errors=[],requests=[];
    page.on("pageerror",err=>errors.push(err.message));
    await page.route("**/*",r=>{requests.push(r.request().url());return r.abort()});
    await page.setContent('<body data-view="ezviz"><div id="ezvizGrid"></div></body>');
    await page.addScriptTag({path:path.resolve(__dirname,"../app/static/ezviz_center.js")});
    await page.evaluate(()=>{
      window.calls=[];
      const camera={id:"mock",name:"客厅摄像头",online:true,cloud_linked:true,capabilities:{privacy_mask:true}};
      const model=privacy_mask=>({cloud_configured:true,cameras:[{...camera,privacy_mask}]});
      EzvizCenter.init({api:async (url,opts)=>{
        calls.push([opts.method||"GET",url]);
        return opts.method==="POST"?{ok:true}:model(true);
      }});
      EzvizCenter.render(model(null));
    });
    const key=page.locator(".ezc-quick-card").filter({hasText:"隐私保护"});
    assert.match(await key.innerText(),/点击核实/);
    await key.click();
    assert.deepEqual(await page.evaluate(()=>calls),[["GET","/api/ezviz?force=1"]]);
    assert.match(await key.innerText(),/已开启/);
    await key.click();
    assert.match(await key.innerText(),/点击核实/);
    assert.deepEqual(await page.evaluate(()=>calls.slice(1)),[["POST","/api/ezviz/mock/privacy"]]);
    assert.match(await page.locator(".ezc-shield").innerText(),/待确认/);
    assert.deepEqual(requests,[]);assert.deepEqual(errors,[]);
    console.log("H5 unknown, read-only verification, unconfirmed ACK, no media: OK");
  } finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
