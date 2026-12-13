// Edge + настоящий локальный HTTP, сборка графов и файлы. Подмена только на границе ComfyUI.
const {chromium} = require("playwright");
const {spawn} = require("node:child_process");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const server = spawn(".venv/Scripts/python.exe", ["-u","-c",`
import tempfile,threading,os,time
from klod import gen,webui
with tempfile.TemporaryDirectory() as root:
    gen.gen_root=lambda:root
    webui.allowed_media_dirs=lambda:[root.lower()]
    gen.status=lambda:{"running":True}
    gen.engines=lambda:[dict(e,available=e["id"]!="qwen",missing=[]) for e in gen.ENGINES]
    gen.ensure_listener=gen.ensure_comfy=gen.free_llm=gen._unload_other_family=lambda *a,**kw:None
    gen.submit_and_wait=lambda *a,**kw:([dict(filename=os.path.abspath("web/demo/urban-421.png"))],None)
    srv=webui.ThreadingHTTPServer(("127.0.0.1",0),webui.Handler)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    print(str(srv.server_port)+"|"+root)
    while not os.path.exists(os.path.join(root,"done")): time.sleep(.1)
    srv.shutdown()
`], {stdio:["ignore","pipe","inherit"]});
server.stdout.once("data", async message => {
  const [port,root] = String(message).trim().split("|");
  let browser;
  try {
    browser = await chromium.launch({channel:"msedge",headless:true});
    const p = await browser.newPage({viewport:{width:1366,height:840},deviceScaleFactor:1.5});
    p.setDefaultTimeout(6000);
    const errors = [], runs = [];
    p.on("pageerror", e => {console.error(e); errors.push(e.message);});
    p.on("dialog", d=>d.accept());
    await p.route("**/api/**", r => {
      const path = new URL(r.request().url()).pathname;
      if (path === "/api/gen/run") runs.push(r.request().postDataJSON());
      if (path.includes("/civitai/")) return r.fulfill({json:{items:[],list:[]}});
      return path.startsWith("/api/gen/") ? r.continue() : r.fulfill({json:path === "/api/sessions" ? [] : {}});
    });
    const text = s=>p.getByText(s,{exact:true}).first();
    const el = key=>p.locator("#lab-"+key);
    const select = (key,id)=>el(key).selectOption(id);
    const ready = ()=>p.locator(".lab-actions button:enabled").waitFor();
    const run = async () => {
      await ready();
      await text("Сгенерировать").click();
      await p.locator("#gen-result .r-img").waitFor();
      await ready();
    };
    await p.goto("http://127.0.0.1:"+port);
    await p.locator("[data-mode=gen]").click();
    await p.locator('.gen-tab[title="По описанию"]').click();
    await text("Конструктор · без ручного промпта").click();
    await ready();
    assert.equal(await p.locator("[data-style]").count(),20);
    await select("character_preset","elf_proven");
    await select("location","rain_cafe");
    await el("body").focus();
    await p.keyboard.press("ArrowRight");
    await p.keyboard.press("Tab");
    assert.equal(await p.evaluate(()=>document.activeElement.id),"lab-breast");
    await p.locator('[data-style="watercolor"]').click();
    await text("Случайный seed").click();
    await el("seed").fill("440001");
    await text("Показать собранный промпт").click();
    await ready();
    const prompt = await p.locator(".lab details p").first().innerText();
    assert.match(prompt,/watercolor/);
    await run();
    assert.equal(runs[0].prompt,prompt);
    assert.equal(runs[0].lab.species,"elf");
    assert.equal(runs[0].lab.body,"athletic");
    await text("Сохранить как шаблон").click();
    await p.locator("#gx-prompt-name").fill("Дождь");
    await p.locator(".gx-modal .btn-gen").click();
    await p.locator("#gx-prompt-name").waitFor({state:"detached"});
    await p.reload();
    if (!(await p.locator("#gen-tabs").isVisible())) await p.locator("[data-mode=gen]").click();
    await p.locator('.gen-tab[title="Шаблоны"]').click();
    await p.getByRole("button",{name:"Мои промпты",exact:true}).click();
    await text("▶ Применить").click();
    await run();
    assert.deepEqual(runs[1],runs[0]);
    await text("Сбросить параметры").click();
    await p.locator(".gg-item").first().click();
    await text("↻ Повторить с этими настройками").click();
    await run();
    assert.deepEqual(runs[2],runs[0]);
    await p.setViewportSize({width:410,height:720});
    await select("engine","ideogram");
    await ready();
    assert.match(await p.locator(".lab details p").first().textContent(),/Single standalone/);
    await select("engine","qwen");
    await p.locator(".lab-actions").getByText(/не установлена/).waitFor();
    await select("engine","noobai");
    await select("gender","male");
    await el("breast").waitFor({state:"hidden"});
    await select("content_mode","nsfw");
    await el("penis").waitFor();
    assert.ok(!await el("outfit").isVisible());
    await p.getByText(/NSFW предназначен/).waitFor();
    const age = p.getByLabel("Возраст числом");
    await age.fill("17");
    await p.locator(".lab-actions").getByText(/только для взрослых/).waitFor();
    assert.ok(await text("Сгенерировать").isDisabled());
    assert.ok(!await el("penis").isVisible());
    await select("species","rock");
    await ready();
    assert.ok(!await el("penis").isVisible());
    await select("content_mode","safe");
    await el("outfit").waitFor();
    await ready();
    assert.equal(await p.evaluate(()=>document.querySelector(".lab").scrollWidth <= document.querySelector(".lab").clientWidth+1),true);
    assert.deepEqual(errors,[]);
    console.log("OK · конструктор, шаблон, галерея, 3 совпавших запроса, смена модели и режима, 410 px, 150%");
  } catch(e) {console.error(e);process.exitCode=1;}
  finally {if (browser) await browser.close(); fs.writeFileSync(root+"/done","");}
});
