// Запуск из корня проекта через Node и Playwright. Локальный обработчик работает без ComfyUI.
const {chromium} = require("playwright");
const {spawn} = require("node:child_process");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const server = spawn(".venv/Scripts/python.exe", ["-u", "-c", `
import os,tempfile,threading,time
from klod import webui, gen
with tempfile.TemporaryDirectory() as root:
    from PIL import Image, ImageDraw
    from klod import report_channel, config
    from pathlib import Path
    report_channel.inbox_path = lambda: Path(root) / "feedback"
    report_channel.retry = lambda *a: None
    config.CFG["feedback_dir"] = os.path.join(root, "feedback")
    os.mkdir(os.path.join(root, "shoot"))
    for i in range(3):
        frame = Image.new("RGB", (2400,1600), "#506090")
        ImageDraw.Draw(frame).line((500+i,0,500+i,1599),fill="white")
        frame.save(os.path.join(root, "shoot", str(i)+".png"))
    gen.gen_root = lambda: root
    gen.status = lambda: {"running":False}
    webui.allowed_media_dirs = lambda: [root.lower()]
    def forbidden(*args, **kwargs):
        raise AssertionError("Unexpected call to ComfyUI")
    gen.ensure_listener = gen.ensure_comfy = forbidden
    run = gen.run
    def simulate_model(spec):
        if spec.get("localHeal") or spec.get("refine"):
            return run(spec)
        j = gen.new_job("edit", "demo")
        src = spec["photos"][0]
        with open("web/demo/urban-421.png", "rb") as f:
            gen._EDIT_LAYER = (j["id"], src, f.read(), dict(kind="edit", prompt=spec["prompt"], photos=[src], seed=421))
        j.update(state="done", spec=dict(kind="edit", prompt=spec["prompt"], layer_id=j["id"]),
                 files=[dict(name="demo.png", path=src, url="/demo/urban-421.png", type="images")])
        return j["id"]
    gen.run = simulate_model
    srv = webui.ThreadingHTTPServer(("127.0.0.1",0),webui.Handler)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    print(str(srv.server_port)+"|"+root)
    while not os.path.exists(os.path.join(root,"done")):
        time.sleep(.1)
    srv.shutdown()
`], {stdio:["ignore","pipe","inherit"]});
server.stdout.once("data", async message => {
  const [port,root] = String(message).trim().split("|");
  let browser;
  try {
    browser = await chromium.launch({channel:"msedge",headless:true});
    const p = await browser.newPage({viewport:{width:1366,height:840},deviceScaleFactor:1.5});
    p.setDefaultTimeout(7500);
    const errors = [], runs = [];
    p.on("pageerror", e => errors.push(e.message));
    await p.route("**/api/**", r => {
      const path = new URL(r.request().url()).pathname;
      if (path === "/api/gen/run") {
        const sp = r.request().postDataJSON();
        runs.push(sp);
      }
      return (path.startsWith("/api/gen/") || path.startsWith("/api/feedback")) ? r.continue() : r.fulfill({json:path === "/api/sessions" ? [] : {}});
    });
    await p.goto("http://127.0.0.1:"+port);
    const click = text => p.getByText(text,{exact:true}).first().click();
    await p.locator("[data-mode=gen]").click();
    await p.locator("#gen-feedback").click();
    await p.locator("#feedback-text").fill("Тест обратной связи");
    await p.locator("#feedback-file").setInputFiles("web/demo/ideogram-cat.jpg");
    await p.locator("#feedback-preview img").waitFor();
    await p.locator("#feedback-submit").click();
    await p.locator("#feedback-status.ok").waitFor();
    const dir=root+"/feedback/";
    const data=JSON.parse(fs.readFileSync(dir+fs.readdirSync(dir).find(n=>n.endsWith(".json")),"utf8"));
    assert(data.screenshot && data.delivery.status==="pending" && data.text==="Тест обратной связи");
    await p.locator("#feedback-cancel").click();
    await p.locator('.gen-tab[title="Редактор фото"]').click();
    const drop = async (target,name,bad=false) => {
      const dt = await p.evaluateHandle(async ({name,bad}) => {
        const blob = bad ? new Blob(["broken"]) : await (await fetch("/demo/"+name)).blob();
        const data = new DataTransfer();
        data.items.add(new File([blob],name,{type:"image/png"}));
        return data;
      },{name,bad});
      await p.dispatchEvent(target,"dragover",{dataTransfer:dt});
      await p.dispatchEvent(target,"drop",{dataTransfer:dt});
      await dt.dispose();
    };
    const mask = p.locator(".edit-mask-canvas");
    const ready = name => p.waitForFunction(n => document.querySelector(".pd-film button.on")?.title === n &&
      document.querySelector(".pd-paint")?.dataset.ready, name);
    await drop("#gen-result","ideogram-cat.jpg");
    await ready("ideogram-cat.jpg");
    await mask.click();
    await p.locator("#pd-apply").waitFor();
    const emptyPaint = () => p.locator(".pd-paint").evaluate(c =>
      !c.getContext("2d").getImageData(0,0,c.width,c.height).data.some(Boolean));
    assert(await emptyPaint());
    assert(await p.locator("#pd-save").isDisabled());
    await p.keyboard.press("Escape");
    assert(await emptyPaint());
    const box = await mask.boundingBox();
    await p.mouse.move(box.x+box.width/2,box.y+box.height/2);
    await p.mouse.down();
    await p.mouse.move(box.x+box.width/2+24,box.y+box.height/2,{steps:10});
    assert(await emptyPaint());
    await p.mouse.up();
    await mask.click();
    assert(await emptyPaint());
    assert.equal(await p.locator("#pd-count").textContent(),"Мазков · 2");
    await p.keyboard.press("Control+z");
    assert.equal(await p.locator("#pd-count").textContent(),"Мазков · 1");
    await p.keyboard.press("Control+y");
    await p.keyboard.press("Enter");
    await p.locator("#pd-save:enabled").waitFor();
    assert(!await emptyPaint());
    assert.equal(runs.length,0);
    await p.keyboard.press("Control+z");
    assert(await p.locator("#pd-save").isDisabled());
    await p.keyboard.press("Control+y");
    await p.keyboard.press("s");
    await mask.click({position:{x:50,y:50},modifiers:["Alt"]});
    await mask.click();
    await p.locator("#pd-save").click();
    await p.locator('#gen-result a[download],#gen-result a[href*="download"]').first().waitFor();
    assert(runs[0].localHeal && runs[0].patch);
    await drop("#gen-result .r-body","urban-421.png");
    await ready("urban-421.png");
    await p.locator('.pd-film button[title="ideogram-cat.jpg"]').click();
    await ready("ideogram-cat.jpg");
    assert.equal(await p.evaluate(()=>PhotoDesk.patch()),runs[0].patch);
    await p.locator('.pd-film button[title="urban-421.png"]').click();
    await ready("urban-421.png");
    assert(await emptyPaint());
    await drop(".edit-mask-canvas","bad.png",true);
    await p.locator(".form-error").waitFor();
    await ready("urban-421.png");
    await drop(".edit-mask-canvas","action-421.png");
    await ready("action-421.png");
    await click("Цвет");
    await p.locator("#gb-colorlab input[type=range]").first().evaluate(e => {
      e.value=20; e.dispatchEvent(new Event("input",{bubbles:true}));
    });
    await p.locator(".pd-color").waitFor();
    await click("ИИ-правка");
    const prompt = p.locator("#gb-ai textarea").first();
    await prompt.fill("Убери у него руку у рта, добавь улыбку и очки");
    await click("В карман");
    assert.match(await prompt.inputValue(),/карман брюк, добавь улыбку и очки/);
    assert(await p.locator(".pd-pose").isHidden());
    await click("Проверенные сценарии Ideogram");
    await click("Верхом на страусе");
    assert(await p.locator("#gb-ai textarea").first().inputValue().then(v=>v.includes("ostrich")));
    await click("Проверенные сценарии Ideogram");
    await click("Улыбка и авиаторы");
    await mask.click();
    let warning = "";
    p.once("dialog", async d=>{ warning=d.message(); await d.dismiss(); });
    await click("Применить ИИ-правку");
    assert.match(warning,/оба глаза/);
    assert.equal(runs.length,1);
    await click("👗 Поменять одежду");
    await p.locator('[data-topic=people]').click();
    await click("Одежда и аксессуары");
    await p.locator('[data-detail=dye]').selectOption({label:"Синий"});
    await click("Запрос перед запуском");
    assert(await p.locator(".topic-panel").evaluate(el=>{
      const form = el.closest("#gen-form");
      return el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().right <= form.getBoundingClientRect().right + 1;
    }));
    await click("Применить ИИ-правку");
    assert.equal(runs.length,1);
    await mask.click();
    await click("Применить ИИ-правку");
    const refine = p.locator("#gen-result button").filter({hasText:"Уточнить границы"});
    await refine.click();
    await p.waitForFunction(() => document.querySelector(".pd-layer")?.width > 300 &&
      document.querySelector(".edit-mask-canvas")?.dataset.loading === "");
    const fullLayer=p.locator(".pd-full-layer");
    await p.getByText("Удерживай · весь слой ИИ").hover();
    await p.mouse.down();
    assert(await fullLayer.isVisible());
    await p.mouse.up();
    await fullLayer.waitFor({state:"hidden"});
    assert.equal(runs.length,2);
    await mask.click({position:{x:50,y:50}});
    await click("Сохранить границы без ИИ");
    await refine.waitFor();
    assert(runs[2].refine && runs[2].mask !== runs[1].mask);
    assert(runs[1].maskRequired && runs[1].mask && !runs[1].localHeal);
    assert(runs[1].photos.length && runs[1].topic.values.dye === "blue outfit");
    assert.match(runs[1].prompt,/blue outfit/);
    if (process.argv[2]) await p.screenshot({path:process.argv[2]});
    await p.locator('.gen-tab[title="По описанию"]').click();
    await p.locator('[data-topic=animals]').click();
    await p.locator('[data-detail=species]').selectOption({label:"Кошка"});
    await p.locator('[data-detail=breed]').fill("Мейн-кун");
    await p.locator('#gb-prompt textarea').fill("На крыше");
    await p.locator('#gb-prompt .gx-prompt-tools button').click();
    await p.locator('#gx-prompt-name').fill("Кошка на крыше");
    await click("💾 Сохранить");
    await p.locator('#gx-prompt-name').waitFor({state:"hidden"});
    await p.locator('[data-topic=people]').click();
    const saved = await p.evaluate(async () => (await Gen.api("x/prompts/list?adult=0")).list[0]);
    assert.equal(saved.opts.topic.values.species,"cat");
    await p.evaluate(t => Gen.applySpec({...t.opts,kind:t.kind,engine:t.engine,prompt:t.prompt}),saved);
    assert.equal(await p.locator('[data-detail=breed]').inputValue(),"Мейн-кун");
    assert.equal(await p.locator('#gb-prompt textarea').inputValue(),"На крыше");
    assert.equal(await p.locator('.topic-preview').textContent(),saved.prompt);
    console.log("OK · сохранение темы в локальном шаблоне и восстановление");
    await p.locator('.gen-tab[title="Съёмка"]').click();
    await p.getByLabel("Исходная папка").fill(root+"/shoot");
    await click("Разобрать съёмку");
    await click("Два кадра");
    const tiles = p.locator(".sh-tile img");
    await tiles.nth(1).waitFor();
    await p.locator(".sh-map img").first().click({position:{x:30,y:20}});
    await p.waitForFunction(() => [...document.querySelectorAll(".sh-tile img")].every(i =>
      i.naturalWidth === 768 && !i.hidden && !i.src.includes("x=50000&")));
    const details = await tiles.evaluateAll(imgs => imgs.map(i => [
      i.src.split("&x=")[1], Math.round(i.getBoundingClientRect().width * devicePixelRatio)]));
    assert.deepEqual(details[0],details[1]);
    assert.equal(details[0][1],768);
    await click("Сделать текущим");
    await p.keyboard.press("Digit1");
    await p.locator(".sh-item.current.keep").waitFor();
    assert.equal(await p.locator(".sh-panel strong").first().textContent(),"1.png");
    await p.setViewportSize({width:720,height:800});
    const boxes = await p.locator(".sh-panel").evaluateAll(nodes => nodes.map(n=>n.getBoundingClientRect()));
    assert.ok(boxes[0].bottom <= boxes[1].top);
    await p.keyboard.press("Escape");
    await click("Резкость 1:1");
    await tiles.first().waitFor();
    assert.equal(await tiles.count(),1);
    await click("К коррекции");
    await p.locator("#sh-stage").waitFor();
    console.log("OK · сравнение исходников, масштаб 1:1 при 150%, метка, узкое окно");
    assert.deepEqual(errors,[]);
    console.log("OK · ретушь, штамп, история, сохранение, замена файла, цвет, обязательная маска и уточнение границ");
  } catch(e) { console.error(e); process.exitCode=1; }
  finally { if(browser) await browser.close(); fs.writeFileSync(root+"/done",""); }
});
