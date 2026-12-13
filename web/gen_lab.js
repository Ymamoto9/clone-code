// Состояние формы отдельно от ручного описания и черновиков GenTopics.
const GenLab = (() => {
  let schema, draft;
  function restore(sp) {
    draft = {values:{...sp.lab}, engine:sp.engine, seed:sp.seed};
  }

  async function form(host, S, {h, api, run, setAdult, newSeed}) {
    const root = h("div", {class:"lab"}, "Загружаю параметры…");
    host.append(root);
    try { schema ??= await api("x/lab/schema"); }
    catch (e) { root.textContent = e.message; return; }
    if (!root.isConnected) return;
    root.replaceChildren();
    const {controls, defaults, engines} = schema;
    const models = id => S.schema.engines.find(e => e.id === id);
    const modelName = id => models(id)?.name || id;
    const initial = () => ({values:{...defaults}, engine:["animagine",...engines].find(id => models(id)?.available) || "animagine", seed:newSeed()});
    draft ??= initial();
    const d = draft;
    const v = d.values;
    v.content_mode = S.adult ? "nsfw" : "safe";
    let revision = 0, spec;
    const sync = {};
    const fields = {};
    const button = (label, onclick, cls="btn-sm") => h("button",{type:"button",class:cls,onclick},label);
    const group = (title, ...nodes) => h("section",{class:"gb"},h("strong",null,title),...nodes);
    const warning = h("div",{class:"lab-warn"}, S.adult ? schema.warnings.nsfw : "");
    const message = h("div",{class:"lab-warn",role:"alert"});
    const recommendation = h("div",{class:"note"});
    const facts = h("div",{class:"note"});
    const positive = h("p"), negative = h("p");
    const generate = button("Сгенерировать", async () => {
      generate.disabled = true;
      await run(spec);
    }, "btn-gen");
    const save = button("Сохранить как шаблон", () => GenExt.saveCurrent(spec));
    const busy = ["running","queued"].includes(S.job?.state);
    async function update() {
      const current = ++revision;
      generate.disabled = save.disabled = true;
      spec = null;
      positive.textContent = negative.textContent = message.textContent = "";
      recommendation.textContent = facts.textContent = "";
      let validated = false;
      try {
        const r = await api("x/lab/preview", {lab:v,engine:d.engine});
        if (!root.isConnected || current !== revision) return;
        validated = true;
        for (const [id, node] of Object.entries(fields))
          node.hidden = id !== "character_preset" && !r.visible_controls.includes(id);
        const recommended = r.recommended_engines.filter(id => id !== "noobai");
        recommendation.textContent = "Для стиля подходит " + recommended.map(modelName).join(", ") +
          (recommended.includes(d.engine) ? "." : ". С выбранной моделью стиль может отличаться.");
        if (d.engine === "noobai" || r.recommended_engines.includes("noobai"))
          recommendation.textContent += " Для коммерческого использования NoobAI сначала проверь лицензию.";
        const settings = r.settings;
        facts.textContent = settings.width+" × "+settings.height+" · "+settings.steps+" шагов · "+
          (r.family === "natural" ? "описание" : "теги SDXL");
        if (r.error) throw new Error(r.error);
        positive.textContent = r.prompt;
        negative.textContent = r.negative ? "Негативный промпт — "+r.negative : "";
        if (!Number.isSafeInteger(d.seed) || d.seed < 0) throw new Error("Введи целое зерно от 0 до 9007199254740991.");
        spec = {kind:"t2i", lab:r.values, engine:d.engine, seed:d.seed, adult:r.adult, prompt:r.prompt, negative:r.negative};
        save.disabled = false;
        if (!models(d.engine)?.available) throw new Error("Модель не установлена. Выбери доступную модель или сохрани шаблон.");
        generate.disabled = busy;
      } catch (e) {
        if (current !== revision) return;
        if (!validated) {
          for (const [id, node] of Object.entries(fields)) node.hidden = controls[id].conditional;
        }
        message.textContent = e.message;
      }
    }

    function change(id, value) {
      if (id === "content_mode") {
        if (!setAdult(value === "nsfw")) sync[id]();
        return;
      }
      v[id] = value;
      if (id === "character_preset") {
        const preset = controls[id].options.find(o => o.id === value);
        Object.assign(v, preset.values);
        for (const refresh of Object.values(sync)) refresh();
      } else sync[id]();
      update();
    }
    function field(id) {
      const c = controls[id];
      const name = "lab-"+id;
      const label = h("label",{for:name},c.label);
      const box = fields[id] = h("div",{class:"lab-field",hidden:c.conditional},label);
      const opts = c.options;
      if (c.type === "select") {
        const input = h("select",{id:name,onchange:e => change(id,e.target.value)},
          opts.map(o => h("option",{value:o.id},o.label)));
        sync[id] = () => input.value = v[id];
        box.append(input);
      } else if (c.type === "visual_select") {
        const grid = h("div",{class:"lab-styles",role:"group","aria-label":c.label});
        const cards = opts.map((o,i) => {
          const tile = h("span",{class:"lab-art",style:"--h:"+((i*137)%360)+"deg"});
          if (schema.examples) {
            // 5 × 4 кадра по 208 × 346, нижняя подпись не видна.
            tile.classList.add("lab-example");
            tile.style.backgroundPosition = (i%5*25)+"% "+((Math.floor(i/5)*346+4)/1080*100)+"%";
          }
          return h("button",{type:"button","data-style":o.id,onclick:()=>change(id,o.id)},tile,o.label);
        });
        grid.append(...cards);
        const selected = h("span",{class:"note"});
        box.replaceChildren(h("strong",null,c.label),selected,grid);
        sync[id] = () => {
          selected.textContent = opts.find(o=>o.id===v[id])?.label;
          cards.forEach(b => b.setAttribute("aria-pressed",String(b.dataset.style === v[id])));
        };
        requestAnimationFrame(()=>{
          const current = grid.querySelector('[aria-pressed="true"]');
          if (current) grid.scrollTop = current.getBoundingClientRect().top-grid.getBoundingClientRect().top-4;
        });
      } else {
        const range = h("input",{id:name,type:"range",min:c.min ?? 0,max:c.max ?? opts.length-1,step:c.step || 1,
          oninput:e => change(id,opts ? opts[e.target.value].id : e.target.valueAsNumber)});
        const out = opts ? h("output",{for:name}) : h("input",{type:"number",min:c.min,max:c.max,step:c.step,
          "aria-label":c.label+" числом",oninput:e => change(id,e.target.valueAsNumber)});
        sync[id] = () => {
          const i = opts ? opts.findIndex(o => o.id === v[id]) : v[id];
          range.value = i;
          if (opts) { out.value = opts[i]?.label || ""; range.setAttribute("aria-valuetext",out.value); }
          else if (document.activeElement !== out) out.value = i;
        };
        box.append(out,range);
      }
      sync[id]();
      return box;
    }
    const engine = h("select",{id:"lab-engine",onchange:e=>{d.engine=e.target.value; update();}},
      engines.map(id=>h("option",{value:id},modelName(id)+(models(id)?.available ? "" : " · нет файлов"))));
    engine.value = d.engine;
    const seed = h("input",{id:"lab-seed",type:"number",min:0,max:Number.MAX_SAFE_INTEGER,value:d.seed,
      oninput:e=>{d.seed=e.target.valueAsNumber; update();}});
    const reset = () => {
      draft = initial();
      if (S.adult) setAdult(false);
      else Gen.renderForm();
      host.scrollTop = 0;
      document.getElementById("lab-character_preset")?.focus();
    };
    root.append(
      group("Персонаж",field("character_preset"),field("content_mode"),warning,
        h("div",{class:"lab-grid"},["age","gender","species","ethnicity","skin","body","breast","penis"].map(field))),
      group("Сцена",h("div",{class:"lab-grid"},["pose","location","outfit"].map(field))),
      h("section",{class:"gb"},field("style"),
        h("div",{class:"lab-field"},h("label",{for:"lab-engine"},"Модель"),engine),recommendation,facts),
      group("Повторяемость",h("div",{class:"lab-row"},h("label",{for:"lab-seed"},"Зерно"),seed,
        button("Случайный seed",()=>{seed.value=d.seed=newSeed(); update();})),
        h("details",null,h("summary",null,"Показать собранный промпт"),positive,negative),
        h("div",{class:"note"},"Лицо и видимый возраст могут меняться. При крайних параметрах груди одежда иногда получается более открытой."),
        h("div",{class:"lab-row"},save,button("Сбросить параметры",reset))),
      h("div",{class:"lab-actions"},message,generate));
    update();
  }
  return {form,restore};
})();
