// Edge, временный профиль, локальная докачка. Никаких внешних моделей.
const {chromium} = require("playwright");
const {spawn} = require("node:child_process");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const server = spawn(".venv/Scripts/python.exe", ["-X","utf8","-u","-c",`
import tempfile,threading,time,json,http.server
from pathlib import Path
from klod import config,gen,genaddons,genmodels as gm,gensolutions,webui,windialogs
import sys
sys.path.insert(0,"installer")
import core
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    config.ROOT = tmp
    config.CFG.clear()
    plan = core.build_plan(dict(local_only=True, install_dir=tmp, models_dir=str(root/"models"), data_dir=tmp),
                           dict(ram_gb_round=32,vram_gb=12,cpu={"name":"Test CPU"}))
    config.CFG.update(core.make_config(plan))
    (root/"config.json").write_text(json.dumps(config.CFG), encoding="utf8")
    gen.comfy_alive = lambda: False
    gm.hardware = lambda: {"ram":32,"vram":12}
    gm.hf_token = lambda: ""
    genaddons._hardware = lambda: {"comfy_variant":"nvidia","llama_backend":"cpu"}
    portable = root/"Моя студия"
    models = portable/"ComfyUI/models"
    second = root/"Вторая студия"
    for folder in (portable,second):
        for path in [folder/"ComfyUI/main.py",folder/"python_embeded/python.exe"]:
            path.parent.mkdir(parents=True,exist_ok=True)
            path.touch()
    choices = iter([models,second,portable])
    windialogs.pick_folder = lambda start: str(next(choices))
    params = dict.fromkeys(gensolutions.GROUPS,"auto")
    params.update(id="urban",kind="t2i",engine="animagine",version=1,seed=723,strength=58,light="rim")
    (root/"in.json").write_text(json.dumps(gensolutions.package(params)))
    action = dict(params,id="action",kind="edit",engine="ideogram",seed=812)
    (root/"action.json").write_text(json.dumps(gensolutions.package(action)))
    photo = Path(gen.gen_root())/"demo.jpg"
    photo.parent.mkdir(parents=True,exist_ok=True)
    photo.write_bytes(Path("web/demo/ideogram-cat.jpg").read_bytes())
    job = gen.new_job("edit","Тест повтора")
    job.update(state="done",files=[dict(path=str(photo))],spec=gensolutions.prepare(
        dict(solution=action,photos=[str(photo)],description="Из галереи")))
    gen._save_meta(job)
    rel = gen.engine_by_id("animagine")["files"][0]
    target = models/rel
    target.parent.mkdir(parents=True)
    data = b"demo-" * 10000
    Path(str(target)+".part").write_bytes(data[:137])
    class Source(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            (root/"range").write_text(self.headers.get("Range",""))
            self.send_response(206)
            self.send_header("Content-Length",str(len(data)-137))
            self.end_headers()
            self.wfile.write(data[137:])
    def serve(handler):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1",0),handler)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        return srv
    src = serve(Source)
    gm._url = lambda s: "http://127.0.0.1:%d/demo"%src.server_port
    start = gm.start
    def small(key, token=""):
        assert key == rel
        s = gm.SRC[key]
        gm.SRC[key] = (*s[:4],len(data),*s[5:])
        return start(key,token)
    gm.start = small
    srv = serve(webui.Handler)
    print(json.dumps([srv.server_port,tmp,str(target),str(models/gen.engine_by_id("sdxl")["files"][0])]))
    while not (root/"done").exists():
        time.sleep(.1)
    srv.shutdown()
    src.shutdown()
`], {stdio:["ignore","pipe","inherit"]});
server.stdout.once("data", async message => {
  const [port,root,target,other] = JSON.parse(String(message));
  let browser;
  try {
    browser = await chromium.launch({channel:"msedge",headless:true});
    const p = await browser.newPage({viewport:{width:1280,height:800},deviceScaleFactor:1.5});
    p.setDefaultTimeout(9000);
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    p.on("dialog", d => {
      if(d.type()==="alert") errors.push(d.message());
      d.accept(d.type()==="prompt"?"Вариант 723":undefined);
    });
    await p.route("**/api/**", r => {
      const path = new URL(r.request().url()).pathname;
      if(path === "/api/gen/x/civitai/works") return r.fulfill({json:{items:[]}});
      if(path === "/api/state") return r.continue();
      if(path === "/api/gen/models/start" && !allowDownload) {
        errors.push("unexpected download");
        return r.abort();
      }
      if(path === "/api/gen/run") errors.push("unexpected generation");
      return path.startsWith("/api/gen/") && path !== "/api/gen/run" ? r.continue() :
        r.fulfill({json:path === "/api/sessions" ? [] : {}});
    });
    const click = text => p.getByText(text,{exact:true}).first().click();
    const go = p.locator("#sol-create .btn-gen");
    const modal = p.locator(".gx-modal");
    let allowDownload = false;
    await p.goto("http://127.0.0.1:"+port);
    await p.locator("#gb-photos").waitFor();
    assert.equal(await p.innerText("#studio-title"),"Редактор фото");
    await p.locator("#studio-models").click();
    await modal.locator("article").first().waitFor();
    await p.locator(".gx-modal-x").click();
    await p.locator('.gen-tab[title="Готовые решения"]').click();
    const details = p.locator("#sol-options textarea");
    const input = p.locator('#sol-example input[accept=".json"]');
    const card = i => p.locator(".sol-cards button").nth(i).click();
    await details.fill("Погоня");
    await card(1);
    assert.equal(await details.inputValue(),"");
    await details.fill("Аниме");
    await card(0);
    assert.equal(await details.inputValue(),"Погоня");
    await card(1);
    assert.equal(await details.inputValue(),"Аниме");
    await input.setInputFiles(root+"/action.json");
    await p.getByText(/Зерно 812/).waitFor();
    assert.equal(await details.inputValue(),"");
    await details.fill("Не терять при ошибке");
    await input.setInputFiles({name:"broken.json",mimeType:"application/json",buffer:Buffer.from("{")});
    await p.getByText(/Нужен файл решения JSON/).waitFor();
    assert.equal(await details.inputValue(),"Не терять при ошибке");
    await input.setInputFiles(root+"/in.json");
    await p.getByText(/Зерно 723/).waitFor();
    assert.equal(await details.inputValue(),"");
    assert.ok(await go.isDisabled());
    await p.getByText(/Animagine XL 4.0 · скачать 6.5 ГБ/).waitFor();
    await p.locator("#sol-options textarea").fill("Вечерний город");
    await click("Сохранить вариант");
    await p.getByText("★ Вариант 723").waitFor();
    await p.reload();
    await p.locator('.gen-tab[title="Готовые решения"]').click();
    await click("★ Вариант 723");
    await p.getByText(/Зерно 723/).waitFor();
    await click("＋ Добавить модель");
    await click("Функции");
    await modal.locator("article b").filter({hasText:"ComfyUI"}).waitFor();
    await click("Для решения");
    await click("Выбрать папку ComfyUI");
    await modal.getByText(/Моя студия/).waitFor();
    assert.equal(await modal.locator("article").count(),3);
    const first = modal.locator("article").first();
    allowDownload = true;
    await first.getByText(/Скачать 6.5/).click();
    await first.getByText("Установлена").waitFor();

    await p.locator(".gx-modal-x").click();
    await p.getByText("Animagine XL 4.0 ✓",{exact:true}).waitFor();
    assert.ok(await go.isEnabled());
    assert.equal(fs.readFileSync(root+"/range","utf8"),"bytes=137-");
    assert.equal(fs.readFileSync(target,"utf8"),"demo-".repeat(10000));
    await click("Модели и папка");
    await click("Выбрать папку ComfyUI");
    await modal.getByText(/Вторая студия/).waitFor();
    assert.ok(await go.isDisabled());
    assert.ok(fs.existsSync(target));
    await click("Выбрать папку ComfyUI");
    await modal.getByText(/Моя студия/).waitFor();
    assert.ok(await go.isEnabled());
    await p.locator(".gx-modal-x").click();
    fs.renameSync(target,other);
    await p.waitForFunction(()=>document.querySelector("#sol-create .btn-gen")?.disabled);
    await click("＋ Добавить модель");
    await modal.getByText("✓ Выбрать для работы").click();
    await p.locator("#sol-create .btn-gen:enabled").waitFor();
    assert.equal(await p.locator("#sol-options textarea").inputValue(),"Вечерний город");
    const download = p.waitForEvent("download");
    await click("Экспорт JSON");
    const pkg = JSON.parse(fs.readFileSync(await (await download).path(),"utf8"));
    assert.deepEqual(pkg.parameters,{...JSON.parse(fs.readFileSync(root+"/in.json")).parameters,engine:"sdxl"});
    assert.ok(!JSON.stringify(pkg).includes("Вечерний город"));
    await p.locator('.gg-item[title="Тест повтора"]').click();
    await click("↻ Повторить с этими настройками");
    await p.getByText(/Зерно 812/).waitFor();
    assert.equal(await details.inputValue(),"Из галереи");
    await p.locator("#gb-photos .thumb").first().waitFor();
    await p.locator('.gg-item[title="Тест повтора"]').click();
    await click("↻ Другое фото");
    await p.locator("#gb-photos .thumb").first().waitFor({state:"detached"});
    assert.equal(await details.inputValue(),"Из галереи");
    await details.fill("Текст не из файла");
    await input.setInputFiles(root+"/action.json");
    await p.waitForFunction(()=>document.querySelector("#sol-options textarea")?.value==="");
    await click("★ Вариант 723");
    await p.getByText(/Зерно 723/).waitFor();
    assert.equal(await details.inputValue(),"Вечерний город");
    await details.fill("Несохранённые изменения");
    await p.locator('.gen-tab[title="Шаблоны"]').click();
    await p.locator(".gx-template-modes").getByText("Мои промпты",{exact:true}).click();
    await p.locator(".gx-my-card").filter({hasText:"Вариант 723"}).locator(".btn-gen").click();
    await p.getByText(/Зерно 723/).waitFor();
    assert.equal(await details.inputValue(),"Вечерний город");
    assert.deepEqual(errors,[]);
    console.log("OK · черновики сцен, JSON, галерея, другое фото, личный вариант, Portable, Range 137 и смена модели");
  } catch(e) {console.error(e);process.exitCode=1;}
  finally {if(browser) await browser.close(); fs.writeFileSync(root+"/done","");}
});
