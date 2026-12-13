/* Clone Code — пакетная обработка, ComfyUI и Civitai, свои промпты и докачка моделей. */
const GenExt = (() => {
  "use strict";
  const S = Gen.S, h = Gen.h;
  let timer = null, modelTimer = null, templateTimer = null, cvTimer = null;

  const freshBatch = () => ({
    kind: "edit", source: { folder: "", files: [], recursive: false, videos: false },
    prompt: "", negative: "", engine: S.engine || "ideogram", variants: 2, seed: "",
    output: { mode: "auto", folder: "", format: "jpg", quality: 95, overwrite: false },
    orig_size: true, resume: true, max_errors: 5, pause_sec: 0, after: "nothing",
    keep: 15, denoise: 0.6, steps: "", magic: false, limit: 0, adult: S.adult,
    ratio: S.ratio || "2:3", mp: S.mp || null, collage: JSON.parse(JSON.stringify(S.collage || {})),
    color: { auto: true }, upscale: { factor: 4, model: "" },
  });
  const X = {
    batch: freshBatch(), batchOpen: false, batchOrigin: "t2i", scan: null, batches: [], batchView: null, upscaleModels: [],
    tplMode: "civitai", tplCat: "all", tplQuery: "", tplApi: false, tplData: null, tplPage: 0, mine: [],
    readyCat: "all", readyQuery: "", readyData: null,
    modelCap: "t2i", modelData: null, hfToken: "", busy: false, dialogBusy: false, scanSeq: 0, error: "",
    cvMode: "works", cvModels: null, cvWorks: null, cvQ: "", cvBase: "", cvSort: "Most Downloaded",
    cvType: "image", cvWorkSort: "Most Reactions", cvTheme: "all", cvVersion: 0, cvModel: null, cvBusy: false,
  };

  async function api(path, body) {
    let r;
    try {
      r = await fetch("/api/gen/x/" + path, body === undefined ? undefined : {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
    } catch (e) {
      throw new Error("Нет связи с Clone Code. Перезапусти приложение и повтори: " + e.message);
    }
    const text = await r.text();
    let d;
    try { d = JSON.parse(text); } catch (e) { throw new Error(`Clone Code вернул некорректный ответ (HTTP ${r.status}).`); }
    if (!r.ok || d.ok === false) throw new Error(d.msg || `HTTP ${r.status}`);
    return d;
  }
  const post = (path, body) => api(path, body || {});
  const fmtGB = b => b == null ? "—" : `${(Number(b) / 1073741824).toFixed(b >= 10737418240 ? 0 : 1)} ГБ`;
  const fmtTime = sec => {
    sec = Math.max(0, Math.round(sec || 0));
    if (sec >= 3600) return `${Math.floor(sec / 3600)} ч ${Math.floor(sec % 3600 / 60)} мин`;
    if (sec >= 60) return `${Math.floor(sec / 60)} мин ${sec % 60} с`;
    return `${sec} с`;
  };
  const clone = o => JSON.parse(JSON.stringify(o));
  const refresh = () => { Gen.renderForm(); Gen.renderResult(); };
  const isExt = tab => tab === "templates" || X.batchOpen;

  function input(value, oninput, opts) {
    const e = h("input", Object.assign({ class: "gt sm", spellcheck: "false" }, opts || {}));
    e.value = value == null ? "" : String(value);
    e.addEventListener("input", () => oninput(e.value, e));
    return e;
  }
  function area(value, oninput, placeholder) {
    const e = h("textarea", { class: "gt", rows: 4, placeholder: placeholder || "", spellcheck: "false" });
    e.value = value || "";
    e.addEventListener("input", () => oninput(e.value));
    return e;
  }
  function select(value, options, onchange, opts) {
    const e = h("select", Object.assign({ class: "gsel" }, opts || {}));
    for (const [v, label, disabled] of options) {
      const o = h("option", { value: String(v), disabled: disabled ? "1" : null }, label);
      if (String(v) === String(value)) o.selected = true;
      e.append(o);
    }
    e.addEventListener("change", () => onchange(e.value));
    return e;
  }
  function check(value, label, onchange, title) {
    return h("label", { class: "check", title: title || "" },
      h("input", { type: "checkbox", ...(value ? { checked: "1" } : {}), onchange: e => onchange(e.target.checked) }),
      h("span", null, label));
  }
  function button(label, onclick, cls, title, disabled) {
    return h("button", { class: cls || "btn-sm", type: "button", title: title || "", disabled: disabled ? "1" : null, onclick }, label);
  }
  function errorBox() {
    return X.error ? h("div", { class: "form-error" }, X.error, h("button", { class: "gx-error-x", onclick: () => { X.error = ""; refresh(); } }, "✕")) : null;
  }
  function fail(e) { X.error = e && e.message ? e.message : String(e); refresh(); }
  function closeModal() {
    modelRequest++;
    modelSolution = null;
    document.querySelectorAll(".gx-modal-overlay").forEach(e => e.remove());
    clearInterval(modelTimer); modelTimer = null;
  }
  function modal(title, wide) {
    closeModal();
    const box = h("section", { class: "gx-modal" + (wide ? " wide" : ""), role: "dialog", "aria-label": title });
    const overlay = h("div", { class: "gx-modal-overlay", onclick: e => { if (e.target === overlay) closeModal(); } },
      h("div", { class: "gx-modal-head" }, h("b", null, title), button("✕", closeModal, "gx-modal-x")), box);
    document.body.append(overlay);
    return box;
  }

  /* ---------------------------------------------------------- вход и вкладки */
  function enter() {
    clearInterval(timer);
    timer = setInterval(() => {
      if (X.batchOpen && X.batchView && ["queued", "running"].includes(X.batchView.state)) pollBatch(X.batchView.id, false);
    }, 1600);
    if (X.batchOpen) loadBatches();
    if (S.tab === "templates") {
      if (X.tplMode === "mine") loadMine();
      else if (X.tplMode === "civitai") loadCivitai();
      else if (X.tplMode === "ready") loadReady();
      else loadTemplates();
    }
  }
  function leave() {
    clearInterval(timer); timer = null;
    clearTimeout(templateTimer); templateTimer = null;
    clearTimeout(cvTimer); cvTimer = null;
    closeModal();
  }
  function renderForm(f) {
    if (X.batchOpen) {
      renderBatchForm(f);
      if (!X.batchLoaded) { X.batchLoaded = true; loadBatches(); }
    } else if (S.tab === "templates") {
      renderTemplates(f);
      if (X.tplMode === "ready" && !X.readyData) loadReady();
      if (X.tplMode === "comfy" && !X.tplData) loadTemplates();
      if (X.tplMode === "mine" && !X.mineLoaded) loadMine();
      if (X.tplMode === "civitai" && !(X.cvMode === "models" ? X.cvModels : X.cvWorks)) loadCivitai();
    }
  }
  function renderResult(R) {
    R.innerHTML = "";
    if (X.batchOpen) renderBatchResult(R);
    else renderTemplateResult(R);
  }

  /* ---------------------------------------------------------- пакетная обработка */
  function batchSpec() {
    const b = clone(X.batch);
    b.variants = Number(b.variants) || 1;
    b.seed = b.seed === "" ? null : Number(b.seed);
    b.steps = b.steps || null;
    b.limit = Number(b.limit) || 0;
    b.max_errors = Number(b.max_errors) || 5;
    b.pause_sec = Number(b.pause_sec) || 0;
    b.adult = !!S.adult;
    b.output.quality = Number(b.output.quality) || 95;
    return b;
  }
  async function loadBatches() {
    try {
      const d = await api("batch/list");
      X.batches = d.list || [];
      X.upscaleModels = d.upscale_models || [];
      if (X.batch.kind === "upscale" && !X.batch.upscale.model && X.upscaleModels.length) X.batch.upscale.model = X.upscaleModels[0];
      const active = d.summary && d.summary.active;
      if (active && (!X.batchView || X.batchView.id !== active.id)) await pollBatch(active.id, false);
      if (X.batchOpen) Gen.renderResult();
    } catch (e) { /* ComfyUI ещё не поднят — форма остаётся доступной */ }
  }
  async function pickFolder(target) {
    if (X.dialogBusy) return;
    const b = X.batch;
    X.dialogBusy = true; X.error = ""; refresh();
    try {
      const start = target === "output" ? b.output.folder : b.source.folder;
      const d = await post("batch/pickfolder", { start });
      if (!d.folder) return;
      if (target === "output") b.output.folder = d.folder;
      else { b.source.folder = d.folder; b.source.files = []; X.scan = null; X.scanSeq++; X.busy = false; }
      refresh();
      if (target === "source") scanBatch();
    } catch (e) { fail(e); }
    finally { X.dialogBusy = false; if (X.batchOpen) Gen.renderForm(); }
  }
  async function pickFiles() {
    if (X.dialogBusy) return;
    X.dialogBusy = true; X.error = ""; refresh();
    try {
      const d = await post("batch/pickfiles", { start: X.batch.source.folder });
      if (!d.files || !d.files.length) return;
      X.batch.source.files = d.files;
      if (!X.batch.source.folder) X.batch.source.folder = String(d.files[0]).split(/[\\/]/).slice(0, -1).join("\\");
      X.scan = null; X.scanSeq++; X.busy = false; refresh(); scanBatch();
    } catch (e) { fail(e); }
    finally { X.dialogBusy = false; if (X.batchOpen) Gen.renderForm(); }
  }
  async function scanBatch() {
    if (X.busy || X.dialogBusy) return;
    X.busy = true; X.error = "";
    const seq = ++X.scanSeq;
    try {
      const data = await post("batch/scan", batchSpec());
      if (seq !== X.scanSeq) return;
      X.scan = data;
      if (X.batchOpen) Gen.renderResult();
    } catch (e) { if (seq === X.scanSeq) fail(e); }
    finally { if (seq === X.scanSeq) X.busy = false; if (X.batchOpen) Gen.renderForm(); }
  }
  async function startBatch() {
    if (X.busy) return;
    X.busy = true; X.error = "";
    try {
      const d = await post("batch/start", batchSpec());
      X.scan = null;
      await pollBatch(d.id, true);
      await loadBatches();
    } catch (e) { fail(e); }
    finally { X.busy = false; refresh(); }
  }
  async function pollBatch(id, redraw) {
    try {
      const previous = X.batchView && X.batchView.id === id ? X.batchView.state : null;
      X.batchView = await api("batch/view?id=" + encodeURIComponent(id));
      if (redraw !== false && X.batchOpen) Gen.renderResult();
      if (X.batchView.state !== "running" && X.batchView.state !== "queued") {
        if (previous === "running" || previous === "queued") Gen.loadGallery();
        loadBatches();
      }
    } catch (e) { if (redraw !== false) fail(e); }
  }
  async function batchAction(action, id) {
    try {
      const d = await post("batch/" + action, { id });
      if (action === "remove") { X.batchView = null; await loadBatches(); }
      else await pollBatch(id, true);
      if (d.msg) X.error = d.msg;
      refresh();
    } catch (e) { fail(e); }
  }
  function openBatch(kind) {
    X.batchOrigin = S.tab;
    X.batchOpen = true;
    X.batch.kind = kind || ({ t2i: "t2i", video: "video", collage: "collage" }[S.tab] || "edit");
    X.batch.prompt = S.prompt || X.batch.prompt;
    X.batch.negative = S.negative || X.batch.negative;
    X.batch.engine = S.engine || X.batch.engine;
    X.batch.ratio = S.ratio;
    X.batch.collage = clone(S.collage || {});
    X.scan = null; S.job = null; S.view = null;
    refresh(); loadBatches();
  }
  function closeBatch() {
    X.batchOpen = false; X.scan = null;
    S.tab = X.batchOrigin || "t2i";
    refresh();
  }
  function batchButton(tab) {
    const labels = { t2i: "Несколько промптов и вариантов в одной очереди", edit: "Обработать папку фотографий",
      video: "Оживить сразу несколько кадров", collage: "Сделать коллажи из папки фото" };
    return h("div", { class: "gx-batch-launch" }, h("span", null, labels[tab] || "Одна настройка для нескольких файлов"),
      button("📦 Пакетный режим", () => openBatch(tab === "t2i" ? "t2i" : tab), "btn-tutor"));
  }
  function applyBatchSpec(sp) {
    X.batch = Object.assign(freshBatch(), clone(sp || {}));
    X.batch.source = Object.assign(freshBatch().source, (sp && sp.source) || {});
    X.batch.output = Object.assign(freshBatch().output, (sp && sp.output) || {});
    X.batch.color = Object.assign({ auto: true }, (sp && sp.color) || {});
    X.batch.upscale = Object.assign(freshBatch().upscale, (sp && sp.upscale) || {});
    X.batch.collage = Object.assign(freshBatch().collage, (sp && sp.collage) || {});
    X.scan = null; X.batchView = null;
    X.batchOrigin = { t2i: "t2i", video: "video", collage: "collage" }[X.batch.kind] || "edit";
    X.batchOpen = true; S.tab = X.batchOrigin; S.view = null; S.job = null;
    Gen.renderTabs(); refresh(); loadBatches();
    if (X.batch.source.folder || X.batch.source.files.length) scanBatch();
  }

  function renderBatchForm(f) {
    const b = X.batch;
    f.append(h("div", { class: "gx-batch-head" }, button("← Вернуться к одиночной работе", closeBatch, "btn-sm"),
      h("span", { class: "pill" }, "Пакет внутри режима · не отдельная вкладка")));
    const err = errorBox();
    if (err) f.append(err);
    const kinds = [["t2i", "✨ Текст → картинки"], ["edit", "🖼 Править фото"], ["video", "🎬 Оживить в видео"],
      ["color", "🎛 Цвет и свет"], ["upscale", "🔍 Увеличить"], ["collage", "📇 Коллажи"]];
    const kindButtons = h("div", { class: "chips gx-batch-kinds" });
    for (const [id, label] of kinds) kindButtons.append(button(label, () => {
      b.kind = id; X.scan = null; X.error = "";
      if (id === "edit" || id === "t2i") b.engine = (Gen.enginesFor(id).find(e => e.available) || {}).id || S.engine;
      if (id === "upscale" && !b.upscale.model) b.upscale.model = X.upscaleModels[0] || "";
      refresh(); if (b.source.folder) scanBatch();
    }, "chip" + (b.kind === id ? " on" : "")));
    f.append(Gen.block("gx-batch-kind", 1, "🗂", "Что сделать со всеми файлами", "одна операция на всю папку", kindButtons,
      "Для ночной обработки фотографа выбери «Править фото». «Цвет и свет» работает без нейросети и закончится за секунды."));

    const srcBody = h("div", { class: "gx-stack" },
      h("div", { class: "fld-label" }, h("b", null, "Папка с исходниками"), " — исходные файлы не изменяются"),
      h("div", { class: "gx-path-row" },
        input(b.source.folder, v => { b.source.folder = v.trim(); b.source.files = []; X.scan = null; X.scanSeq++; X.busy = false; }, { placeholder: "D:\\Фото\\Свадьба", id: "gx-source-path" }),
        button(X.dialogBusy ? "Открываю…" : (b.source.folder ? "📁 Изменить…" : "📁 Выбрать…"), () => pickFolder("source"), "btn-sm", "Можно выбрать другую папку в любой момент", X.dialogBusy)),
      h("div", { class: "row" },
        button("Выбрать отдельные файлы…", pickFiles, "btn-sm", "Можно вместо папки или поверх текущего выбора", X.dialogBusy),
        button(X.busy ? "Сканирую…" : "Проверить файлы", scanBatch, "btn-sm", "Посчитать файлы и показать превью", X.busy || X.dialogBusy),
        b.source.folder || b.source.files.length ? button("✕ Очистить источник", () => { b.source.folder = ""; b.source.files = []; X.scan = null; X.scanSeq++; X.busy = false; refresh(); }, "btn-sm") : null),
      b.source.files.length ? h("div", { class: "note" }, `Выбрано отдельных файлов: ${b.source.files.length}`) : null,
      check(b.source.recursive, "Включая вложенные папки", v => { b.source.recursive = v; X.scan = null; }),
      b.kind === "video" ? check(b.source.videos, "Брать также видеофайлы — первый кадр каждого станет началом ролика", v => { b.source.videos = v; X.scan = null; }) : null,
      X.scan ? h("div", { class: "gx-scan-line" }, `Найдено: ${X.scan.n} · фото ${X.scan.images} · видео ${X.scan.videos} · ≈ ${X.scan.est.text}`) : null);
    if (b.kind === "t2i") {
      f.append(Gen.block("gx-batch-source", 2, "📝", "Список заданий", "один промпт на строку",
        h("div", { class: "note" }, "Папка не нужна: каждая непустая строка в блоке «Общий промпт» станет отдельным заданием. До 5000 строк, 1–4 варианта каждой."),
        "Пример: первая строка — «рыжий кот на подоконнике», вторая — «комикс-панель с космическим роботом»."));
    } else {
      f.append(Gen.block("gx-batch-source", 2, "📂", "Файлы", "папка или несколько выбранных снимков", srcBody,
        "Можно до 5000 файлов. Папка «обработанные» и прошлые результаты автоматически пропускаются. {имя} в промпте заменится на имя файла."));
    }

    let modelBody = null;
    if (["t2i", "edit", "video"].includes(b.kind)) {
      const engines = b.kind === "video" ? (S.schema.engines || []).filter(e => e.id === "wan") : Gen.enginesFor(b.kind);
      if (b.kind === "video") b.engine = "wan";
      const opts = engines.map(e => [e.id, `${e.name}${e.available ? "" : " — не скачана"}`, !e.available]);
      if (!opts.some(o => o[0] === b.engine && !o[2])) b.engine = (engines.find(e => e.available) || engines[0] || {}).id || b.engine;
      modelBody = h("div", { class: "gx-stack" }, h("div", { class: "row" },
        select(b.engine, opts, v => { b.engine = v; S.engine = v; refresh(); }),
        button("＋ Добавить модель", () => openModels(b.kind))));
    } else if (b.kind === "upscale") {
      modelBody = h("div", { class: "gx-stack" },
        X.upscaleModels.length ? h("div", { class: "row" },
          select(b.upscale.model, X.upscaleModels.map(x => [x, x]), v => { b.upscale.model = v; }),
          select(b.upscale.factor, [[2, "×2"], [4, "×4"]], v => { b.upscale.factor = Number(v); }),
          button("＋ Добавить модель", () => openModels("upscale"))) :
          h("div", null, h("div", { class: "note" }, "Модель увеличения ещё не установлена."), button("＋ Скачать модель увеличения", () => openModels("upscale"))));
    } else if (b.kind === "collage") {
      const c = b.collage || (b.collage = clone(S.collage || {}));
      modelBody = h("div", { class: "gx-stack" }, h("div", { class: "row" },
        select(c.layout, (S.schema.layouts || []).map(x => [x.id, x.name]), v => { c.layout = v; }),
        select(c.style, (S.schema.styles || []).filter(x => x.id !== "ai").map(x => [x.id, x.name]), v => { c.style = v; }),
        select(c.format, (S.schema.pages || []).map(x => [x.id, x.name]), v => { c.format = v; })),
        input(c.title, v => { c.title = v; }, { placeholder: "Заголовок; {имя} заменится именем файла" }),
        input(c.subtitle, v => { c.subtitle = v; }, { placeholder: "Подпись (необязательно)" }),
        h("div", { class: "note" }, "Каждая фотография станет отдельной страницей коллажа. Без нейросети и без изменения исходников."));
    } else {
      const presets = (S.schema.color_presets || []).filter(p => p.id);
      modelBody = h("div", { class: "gx-stack" }, h("div", { class: "chips" },
        presets.map(p => button(p.name, () => { b.color = Object.assign({}, p.adj); }, "chip"))),
        h("div", { class: "note" }, "Обычная цветокоррекция через Pillow: быстро, без ComfyUI и без перерисовки лиц."));
    }
    if (modelBody) f.append(Gen.block("gx-batch-model", 3, "🧠", "Модель и способ обработки", "что будет работать ночью", modelBody));

    if (["t2i", "edit", "video"].includes(b.kind)) {
      const eng = (S.schema.engines || []).find(e => e.id === b.engine) || {};
      const promptBody = h("div", { class: "gx-stack" },
        area(b.prompt, v => { b.prompt = v; X.scan = null; }, b.kind === "video" ? "Что должно двигаться в каждом ролике?" :
          b.kind === "t2i" ? "По одному описанию на строку:\nРыжий кот на подоконнике\nКосмический робот в стиле комикса" :
            "Что изменить на каждом фото? Например: естественная ретушь кожи, убрать блеск, лицо и фон не менять"),
        h("div", { class: "row" }, button("☆ Сохранить как шаблон", () => saveCurrent({ kind: "batch", batch: batchSpec() }))),
        h("div", { class: "row" },
          h("label", null, "Вариантов на файл:"),
          select(b.variants, [[1, "1"], [2, "2"], [3, "3"], [4, "4"]], v => { b.variants = Number(v); }),
          h("label", null, "Зерно:"),
          input(b.seed, v => { b.seed = v.trim(); }, { placeholder: "случайное", inputmode: "numeric", style: "width:10rem" }),
          b.kind === "t2i" ? select(b.ratio || S.ratio, (S.schema.ratios || []).map(x => [x.id, x.name]), v => { b.ratio = v; }) : null,
          b.kind === "t2i" ? button("Проверить список", scanBatch, "btn-sm") : null));
      f.append(Gen.block("gx-batch-prompt", 4, "📝", b.kind === "video" ? "Общее движение" : b.kind === "t2i" ? "Промпты — по одному на строку" : "Общий промпт", b.kind === "t2i" ? "одна строка = одно задание" : "применится к каждому файлу", promptBody));
      if (b.kind === "edit" || b.kind === "t2i") {
        const neg = area(b.negative || eng.default_negative || "", v => { b.negative = v; }, eng.negative ? "Что не должно появиться: watermark, blurry, bad hands…" : "У этой модели негативного промпта нет");
        neg.disabled = !eng.negative;
        f.append(Gen.block("gx-batch-negative", 5, "🚫", "Негативный промпт", eng.negative ? "для всех результатов" : "модель его не использует", neg));
      }
    }

    const out = b.output;
    const outBody = h("div", { class: "gx-stack" }, h("div", { class: "row" },
      h("label", null, "Куда сохранить:"),
      select(out.mode, [["auto", "Рядом: обработанные / дата и время"], ["custom", "В свою папку"]], v => { out.mode = v; refresh(); }),
      select(out.format, [["jpg", "JPG"], ["png", "PNG"]], v => { out.format = v; }),
      h("label", null, "Качество:"), input(out.quality, v => { out.quality = Number(v) || 95; }, { type: "number", min: 70, max: 100, style: "width:5rem" })),
      out.mode === "custom" ? h("div", { class: "gx-path-row" }, input(out.folder, v => { out.folder = v.trim(); }, { placeholder: "D:\\Фото\\Готово" }), button("📁 Выбрать…", () => pickFolder("output"))) : null,
      check(out.overwrite, "Перезаписывать уже готовые результаты", v => { out.overwrite = v; }, "Выключено — готовые файлы пропускаются, поэтому пакет можно продолжить."));
    f.append(Gen.block("gx-batch-output", 6, "💾", "Результаты", "структура подпапок сохранится", outBody));

    const night = h("div", { class: "gx-stack" },
      check(b.resume, "Продолжить после перезапуска Clone Code", v => { b.resume = v; }),
      b.kind === "edit" ? check(b.orig_size, "Сохранять исходное разрешение фото", v => { b.orig_size = v; }, "Нетронутые участки по возможности берутся из оригинала в полном размере.") : null,
      h("div", { class: "row" },
        h("label", null, "Останов после ошибок подряд:"), input(b.max_errors, v => { b.max_errors = Number(v) || 5; }, { type: "number", min: 1, max: 50, style: "width:4.5rem" }),
        h("label", null, "Пауза между файлами, с:"), input(b.pause_sec, v => { b.pause_sec = Number(v) || 0; }, { type: "number", min: 0, max: 120, style: "width:4.5rem" }),
        h("label", null, "Не более файлов (0 = все):"), input(b.limit, v => { b.limit = Number(v) || 0; }, { type: "number", min: 0, max: 5000, style: "width:5rem" })),
      h("div", { class: "row" }, h("label", null, "Когда всё готово:"),
        select(b.after, [["nothing", "Ничего"], ["sleep", "Сон компьютера"], ["shutdown", "Выключить через минуту"]], v => { b.after = v; })),
      h("div", { class: "row gx-night-actions" },
        button(X.busy ? "Запускаю…" : "📦 Запустить пакет", startBatch, "btn-gen", "Один пакет за раз. Можно закрыть окно — работа продолжится после перезапуска.", X.busy),
        button("Сохранить настройки как шаблон", () => saveCurrent({ kind: "batch", batch: batchSpec() }), "btn-tutor")));
    f.append(Gen.block("gx-batch-run", 7, "🌙", "Ночная очередь", "пауза, продолжение и отчёт", night,
      "Состояние записывается после каждого варианта. В отчёте рядом с результатами будут промпт, ошибки и список файлов."));
  }

  function batchStateName(st) {
    return { queued: "В очереди", running: "Работает", paused: "На паузе", stopped: "Остановлен", done: "Готово", error: "Ошибка" }[st] || st;
  }
  function renderBatchResult(R) {
    const box = h("div", { class: "gx-result" });
    R.append(box);
    const v = X.batchView;
    if (v) {
      const cur = v.cur;
      const card = h("section", { class: "gx-progress-card" },
        h("div", { class: "gx-progress-head" }, h("b", null, v.title), h("span", { class: "gx-state " + v.state }, batchStateName(v.state))),
        cur ? h("div", { class: "gx-current" }, cur.thumb ? h("img", { src: cur.thumb, alt: "" }) : h("span", { class: "big" }, "✨"), h("div", null, h("b", null, cur.name), h("div", null, `Задание ${cur.i} из ${cur.n} · вариант ${cur.v} из ${cur.V}`))) : null,
        h("div", { class: "gx-big-progress" }, h("div", { style: `width:${v.pct}%` })),
        h("div", { class: "gx-progress-numbers" }, h("b", null, `${v.pct}%`), h("span", null, `${v.stats.done} из ${v.units} результатов · ${fmtTime(v.elapsed)}${v.eta ? " · осталось ≈ " + fmtTime(v.eta) : ""}`)),
        v.error ? h("div", { class: "form-error" }, v.error) : null,
        h("div", { class: "r-btns" },
          v.state === "running" || v.state === "queued" ? button("⏸ Пауза", () => batchAction("pause", v.id)) : null,
          v.resumable ? button("▶ Продолжить", () => batchAction("resume", v.id), "btn-sm") : null,
          v.state === "running" || v.state === "queued" ? button("■ Стоп", () => batchAction("stop", v.id), "r-btn stop") : null,
          button("📁 Открыть результаты", () => batchAction("open", v.id)),
          v.state !== "running" && v.state !== "queued" ? button("🗑 Убрать запись", () => { if (confirm("Убрать запись о пакете? Файлы результатов останутся.")) batchAction("remove", v.id); }) : null));
      if (v.recent && v.recent.length) {
        const recent = h("div", { class: "gx-recent" });
        for (const f of v.recent) recent.append(f.video ? h("video", { src: f.url, controls: "1" }) : h("img", { src: f.url, alt: f.name, onclick: () => Gen.openImage(f.url, f.name) }));
        card.append(h("h3", null, "Последние результаты"), recent);
      }
      if (v.errors && v.errors.length) card.append(h("details", { class: "gx-log" }, h("summary", null, `Ошибки (${v.errors.length})`), v.errors.map(e => h("div", null, `${e.name}: ${e.error}`))));
      if (v.log && v.log.length) card.append(h("details", { class: "gx-log" }, h("summary", null, "Журнал"), v.log.map(x => h("div", null, x))));
      box.append(card);
    }
    if (X.scan) {
      const samples = h("div", { class: "gx-sample-grid" });
      for (const it of X.scan.sample || []) samples.append(h("figure", null,
        it.video ? h("div", { class: "gx-video-thumb" }, "🎬") : it.prompt ? h("div", { class: "gx-prompt-sample" }, it.name) : h("img", { src: it.thumb, alt: it.name }),
        h("figcaption", { title: it.rel }, it.name)));
      box.append(h("section", { class: "gx-scan-card" }, h("h3", null, X.batch.kind === "t2i" ? `Проверка списка: ${X.scan.n} заданий` : `Проверка источника: ${X.scan.n} файлов`),
        h("div", { class: "note" }, `${X.scan.root} · оценка: ${X.scan.est.text} · ${X.scan.est.units} результатов`),
        X.scan.dropped ? h("div", { class: "form-error" }, `Показаны первые 5000, пропущено: ${X.scan.dropped}`) : null,
        X.scan.heic ? h("div", { class: "note" }, `HEIC/HEIF: ${X.scan.heic} — сначала конвертируй в JPG.` ) : null,
        samples));
    }
    if (X.batches.length) {
      const list = h("section", { class: "gx-history" }, h("h3", null, "Пакеты"));
      for (const b of X.batches) {
        const pct = b.units ? Math.round(100 * b.done / b.units) : 100;
        list.append(h("button", { class: "gx-history-row" + (v && v.id === b.id ? " on" : ""), onclick: () => { X.scan = null; pollBatch(b.id, true); } },
          h("span", { class: "gx-state " + b.state }, batchStateName(b.state)),
          h("span", { class: "gx-history-main" }, h("b", null, `${b.files} файлов · ${b.prompt || b.kind}`), h("small", null, b.out_dir || "")),
          h("span", null, `${pct}%`), b.err ? h("span", { class: "gx-err-count" }, `ошибок ${b.err}`) : null));
      }
      box.append(list);
    }
    if (!v && !X.scan && !X.batches.length) box.append(h("div", { class: "r-empty" }, h("span", { class: "big" }, "📦"), h("b", null, "Здесь появится пакетная обработка"), h("br"), "Выбери папку слева, проверь файлы и запусти очередь. Прогресс сохраняется после каждого результата."));
  }

  /* ---------------------------------------------------------- библиотека шаблонов */
  function renderTemplates(f) {
    const modes = h("div", { class: "chips gx-template-modes" },
      button("Тренды", () => openCivitai("works"), "chip" + (X.tplMode === "civitai" ? " on" : "")),
      button("Подборки Clone Code", () => { X.tplMode = "ready"; refresh(); loadReady(); }, "chip" + (X.tplMode === "ready" ? " on" : "")),
      button("Шаблоны ComfyUI", () => { X.tplMode = "comfy"; refresh(); loadTemplates(); }, "chip" + (X.tplMode === "comfy" ? " on" : "")),
      button("Мои промпты", () => { X.tplMode = "mine"; X.mineLoaded = false; refresh(); loadMine(); }, "chip" + (X.tplMode === "mine" ? " on" : "")));
    f.append(modes);
    if (X.tplMode === "mine") return renderMine(f);
    if (X.tplMode === "civitai") return renderCivitai(f);
    if (X.tplMode === "ready") return renderReady(f);
    renderComfyTemplates(f);
  }
  async function loadReady() {
    try {
      const q = new URLSearchParams({ cat: X.readyCat, q: X.readyQuery, adult: S.adult ? "1" : "0" });
      X.readyData = await api("ready/list?" + q);
      if (S.tab === "templates" && X.tplMode === "ready") refresh();
    } catch (e) { X.readyData = { ok: false, msg: e.message, items: [], categories: [] }; if (S.tab === "templates") refresh(); }
  }
  function renderReady(f) {
    const d = X.readyData;
    const controls = h("div", { class: "gb gx-template-controls" },
      h("div", { class: "gx-path-row" },
        input(X.readyQuery, v => { X.readyQuery = v; }, { placeholder: "Поиск: аниме, портрет, ретушь…", id: "gx-ready-search" }),
        button("Найти", () => loadReady())),
      h("div", { class: "row" },
        select(X.readyCat, [["all", "Все категории"]].concat((d && d.categories || []).map(c => [c.id, `${c.title} (${c.count})`])), v => { X.readyCat = v; loadReady(); })),
      d && d.ok === false ? h("div", { class: "form-error" }, d.msg) : null,
      h("p", { class: "note" }, (d && d.preview_note) || "Выбери категорию и примени готовый промпт. Текст можно изменить перед генерацией."));
    f.append(controls);
    if (!d) { f.append(h("div", { class: "note" }, "Загружаю готовые промпты…")); return; }
    const grid = h("div", { class: "gx-template-grid", id: "gx-ready-templates" });
    for (const t of d.items || []) {
      grid.append(h("article", { class: "gx-template-card" },
        h("button", { class: "gx-template-preview", onclick: () => readyDetail(t), title: "Открыть промпт" },
          h("img", { src: "/api/gen/x/ready/preview?id=" + encodeURIComponent(t.id), alt: "Художественное превью стиля", loading: "lazy" })),
        h("div", { class: "gx-template-body" }, h("b", null, t.title), h("p", null, t.prompt),
          h("div", { class: "gx-template-tags" }, h("span", null, { t2i: "Картинка", edit: "Правка", video: "Видео" }[t.kind] || t.kind), t.ratio ? h("span", null, t.ratio) : null, t.adult ? h("span", null, "18+") : null),
          h("div", { class: "row" }, button("Подробнее", () => readyDetail(t)), button("▶ Применить", () => applyReady(t), "btn-gen")))));
    }
    if (!(d.items || []).length) grid.append(h("div", { class: "note" }, "По этому запросу ничего не найдено."));
    f.append(grid);
  }
  function applyReady(t) {
    Gen.applySpec({ kind: t.kind, prompt: t.prompt, negative: t.negative || "", ratio: t.ratio || undefined,
      adult: !!t.adult, seed: null, count: 1 });
  }
  function readyDetail(t) {
    const box = modal(t.title, true);
    box.append(h("img", { class: "gx-ready-detail-img", src: "/api/gen/x/ready/preview?id=" + encodeURIComponent(t.id), alt: "Художественное превью стиля" }),
      h("p", { class: "note" }, "Это художественное превью стиля, не обещание попиксельного результата. Примени промпт и при необходимости поменяй детали под себя."),
      h("h3", null, "Промпт"), h("pre", { class: "gx-template-prompt" }, t.prompt),
      t.negative ? h("h3", null, "Негативный промпт") : null, t.negative ? h("pre", { class: "gx-template-prompt" }, t.negative) : null,
      h("div", { class: "row gx-modal-actions" },
        button("☆ Сохранить в мои", () => { closeModal(); saveCurrent({ kind: t.kind, prompt: t.prompt, negative: t.negative, adult: t.adult, ratio: t.ratio }); }, "btn-tutor"),
        button("▶ Применить", () => { closeModal(); applyReady(t); }, "btn-gen")));
  }
  async function loadTemplates() {
    clearTimeout(templateTimer);
    try {
      const q = new URLSearchParams({ cat: X.tplCat, q: X.tplQuery, api: X.tplApi ? "1" : "0" });
      X.tplData = await api("templates/list?" + q);
      if (S.tab === "templates" && X.tplMode === "comfy") refresh();
      if (X.tplData.ok && !X.tplData.ready) templateTimer = setTimeout(loadTemplates, 1400);
    } catch (e) { X.tplData = { ok: false, msg: e.message, items: [], modules: [] }; if (S.tab === "templates") refresh(); }
  }
  function renderComfyTemplates(f) {
    const d = X.tplData;
    const controls = h("div", { class: "gb gx-template-controls" },
      h("div", { class: "gx-path-row" },
        input(X.tplQuery, v => { X.tplQuery = v; }, { placeholder: "Поиск: Wan, портрет, апскейл…", id: "gx-template-search" }),
        button("Найти", () => { X.tplPage = 0; loadTemplates(); })),
      h("div", { class: "row" },
        select(X.tplCat, [["all", "Все категории"]].concat((d && d.modules || []).map(m => [String(m.i), `${m.icon || "📁"} ${m.title} (${m.local})`])), v => { X.tplCat = v; X.tplPage = 0; loadTemplates(); }),
        check(X.tplApi, "Показывать облачные API-шаблоны", v => { X.tplApi = v; X.tplPage = 0; loadTemplates(); })),
      d && d.ok === false ? h("div", { class: "form-error" }, d.msg) : null,
      d && d.ok && !d.ready ? h("div", { class: "note" }, `Анализирую модели и ноды: ${d.analyzed || 0} из ${d.total || "…"}. Список уже можно открывать.`) : null);
    f.append(controls);
    if (!d || !d.ok) { if (!d) f.append(h("div", { class: "note" }, "Загружаю библиотеку ComfyUI…")); return; }
    const per = 18, items = d.items || [], pages = Math.max(1, Math.ceil(items.length / per));
    X.tplPage = Math.min(X.tplPage, pages - 1);
    const visible = items.slice(X.tplPage * per, (X.tplPage + 1) * per);
    const grid = h("div", { class: "gx-template-grid", id: "gx-comfy-templates" });
    for (const t of visible) {
      const status = t.ready == null ? "Проверяется" : t.ready ? "✓ Модели и ноды на месте" : "Не всё установлено";
      grid.append(h("article", { class: "gx-template-card" },
        h("button", { class: "gx-template-preview", onclick: () => templateDetail(t.name), title: "Подробнее и промпты" },
          h("img", { src: `templates/thumb?name=${encodeURIComponent(t.name)}&n=1`, alt: "", loading: "lazy", onerror: e => { e.target.style.display = "none"; } })),
        h("div", { class: "gx-template-body" }, h("b", null, t.title), h("p", null, t.desc || t.name),
          h("div", { class: "gx-template-tags" }, (t.tags || []).slice(0, 4).map(x => h("span", null, x))),
          h("small", { class: t.ready ? "ok" : "muted" }, `${status}${t.size ? " · " + fmtGB(t.size) : ""}`),
          h("div", { class: "row" }, button("Подробнее", () => templateDetail(t.name)), button("Открыть в ComfyUI ↗", () => openTemplate(t.name), "btn-sm")))));
    }
    f.append(grid);
    if (pages > 1) f.append(h("div", { class: "row gx-pager" },
      button("← Назад", () => { X.tplPage--; refresh(); }, "btn-sm", "", X.tplPage <= 0),
      h("span", null, `${X.tplPage + 1} / ${pages} · всего ${items.length}`),
      button("Вперёд →", () => { X.tplPage++; refresh(); }, "btn-sm", "", X.tplPage >= pages - 1)));
  }
  async function templateDetail(name) {
    try {
      const t = await api("templates/detail?name=" + encodeURIComponent(name));
      const box = modal(t.title, true);
      box.append(h("p", { class: "note" }, t.desc || ""),
        h("div", { class: "row" }, button("Открыть в ComfyUI ↗", () => openTemplate(name), "btn-gen"), button("Закрыть", closeModal, "btn-tutor")),
        h("div", { class: "gx-detail-status" },
          h("div", null, h("b", null, "Состояние: "), t.ready ? "готов к запуску" : "нужно доустановить файлы или ноды"),
          t.missing && t.missing.length ? h("div", null, h("b", null, "Нет моделей: "), t.missing.join(", ")) : null,
          t.nodes_missing && t.nodes_missing.length ? h("div", null, h("b", null, "Нет нод: "), t.nodes_missing.join(", ")) : null,
          h("div", null, h("b", null, "Нод в схеме: "), String(t.nodes_n || 0))),
        t.prompts && t.prompts.length ? h("details", { open: "1" }, h("summary", null, "Промпты из шаблона"), t.prompts.map(p => h("pre", { class: "gx-template-prompt" }, p))) : h("p", { class: "note" }, "Текстовых промптов в схеме не найдено."));
    } catch (e) { fail(e); }
  }
  async function openTemplate(name) {
    try {
      const d = await post("templates/open", { name });
      window.open(d.url, "_blank");
      if (d.starting) X.error = "ComfyUI запускается — шаблон откроется, когда движок будет готов.";
    } catch (e) { fail(e); }
  }
  function renderTemplateResult(R) {
    const d = X.tplData;
    if (X.tplMode === "civitai") {
      const cv = X.cvMode === "models" ? X.cvModels : X.cvWorks;
      R.append(h("div", { class: "gx-template-side" }, h("span", { class: "big" }, S.adult ? "🔞" : "🖼"),
        h("h2", null, X.cvMode === "models" ? "Совместимые модели Civitai" : "Сначала результат — потом промпт"),
        h("p", null, S.adult ? "Взрослый каталог после подтверждения возраста. Только совместимые чекпойнты; LoRA и чужие workflow автоматически не запускаются." : "Публичные обычные работы по популярности. Открой результат, чтобы увидеть промпт, модель и проверку своего железа."),
        h("div", { class: "gx-lib-stats" }, h("b", null, `${(cv && cv.items || []).length} карточек загружено`),
          h("span", null, (cv && cv.source) || "civitai.red"), h("span", null, "Кэш: модели 15 мин · работы 10 мин")),
        h("p", { class: "note" }, "Перед коммерческим использованием открой страницу автора и проверь условия. Импорт промпта не гарантирует точное повторение без исходных LoRA и sampler.")));
      return;
    }
    if (X.tplMode === "ready") {
      const ready = X.readyData;
      R.append(h("div", { class: "gx-template-side" }, h("span", { class: "big" }, "✨"),
        h("h2", null, "Готовые идеи по категориям"),
        h("p", null, "Тренды, мультики, аниме, соло-портреты, фотография, правка и видео. В режиме 18+ появляется отдельная взрослая категория."),
        h("div", { class: "gx-lib-stats" }, h("b", null, `${(ready && ready.items || []).length} карточек в текущем списке`),
          h("span", null, "Авторские промпты Clone Code"), h("span", null, "Превью локальные — без скачивания чужих изображений")),
        h("p", { class: "note" }, "Для реальных работ других авторов с исходными настройками открой Civitai. Права на использование таких изображений проверяй у автора.")));
      return;
    }
    R.append(h("div", { class: "gx-template-side" }, h("span", { class: "big" }, X.tplMode === "mine" ? "📝" : "📚"),
      h("h2", null, X.tplMode === "mine" ? "Твои проверенные промпты" : "Вся локальная библиотека ComfyUI"),
      h("p", null, X.tplMode === "mine" ? "Сохраняй описание, негативный промпт, модель и настройки. Применение подставит их обратно в нужную вкладку." : "Официальные шаблоны с русскими названиями, превью и проверкой моделей и нод на этом компьютере."),
      X.tplMode === "comfy" && d && d.ok ? h("div", { class: "gx-lib-stats" },
        h("b", null, `${d.local_total || 0} локальных шаблонов`), h("span", null, `Всего с API: ${d.total || 0}`),
        d.version ? h("span", null, `Библиотека: ${d.version}`) : null,
        d.hw && d.hw.vram ? h("span", null, `VRAM: ${d.hw.vram} ГБ · ОЗУ: ${d.hw.ram || "—"} ГБ`) : null) : null,
      X.tplMode === "mine" ? button("＋ Новый шаблон", () => editPrompt(), "btn-gen") : button("Открыть профессиональный ComfyUI ↗", () => window.open((d && d.url) || "http://127.0.0.1:8188", "_blank"), "btn-tutor")));
  }

  /* ---------------------------------------------------------- мои шаблоны */
  async function loadMine() {
    X.mineLoaded = true;
    try { const d = await api("prompts/list?adult=" + (S.adult ? "1" : "0")); X.mine = d.list || []; if (S.tab === "templates" && X.tplMode === "mine") refresh(); }
    catch (e) { fail(e); }
  }
  function renderMine(f) {
    const head = h("div", { class: "row gx-mine-head" }, button("＋ Новый шаблон", () => editPrompt(), "btn-gen"),
      button("Сохранить текущий промпт", () => saveCurrent({ kind: "t2i", engine: S.engine, prompt: S.prompt, negative: S.negative }), "btn-tutor"));
    f.append(head);
    const list = h("div", { class: "gx-my-list", id: "gx-my-templates" });
    if (!X.mine.length) list.append(h("div", { class: "r-empty" }, h("span", { class: "big" }, "☆"), h("b", null, "Пока нет своих шаблонов"), h("br"), "Напиши хороший промпт в любой вкладке и нажми «Сохранить промпт как шаблон»."));
    for (const t of X.mine) {
      list.append(h("article", { class: "gx-my-card" },
        t.thumb_url ? h("img", { src: t.thumb_url, alt: "" }) : h("div", { class: "gx-my-placeholder" }, "📝"),
        h("div", { class: "gx-my-body" }, h("b", null, t.name), h("small", null, `${t.kind_title} · применений: ${t.used || 0}`),
          h("p", null, t.prompt || "Без основного промпта"), t.negative ? h("p", { class: "gx-neg" }, "Не: " + t.negative) : null,
          h("div", { class: "row" },
            button("▶ Применить", () => applyPrompt(t), "btn-gen"),
            button("✎ Изменить", () => editPrompt(t)),
            button("Переименовать", () => renamePrompt(t)),
            button("🗑", () => deletePrompt(t), "btn-sm", "Удалить шаблон")))));
    }
    f.append(list);
  }
  function saveCurrent(sp) {
    sp = sp || {};
    let draft;
    if (sp.kind === "batch") {
      const b = clone(sp.batch || batchSpec());
      draft = { kind: "batch", prompt: b.prompt || "", negative: b.negative || "", engine: b.engine || "", batch: b, opts: {}, adult: S.adult };
    } else {
      const opts = {};
      if (sp.lab) opts.lab = clone(sp.lab);
      for (const k of ["ratio", "mp", "count", "seed", "steps", "cfg", "keep", "denoise", "magic", "maskRequired", "focusEdit", "recompose", "collage", "color", "topic", "civitai"]) if (sp[k] != null) opts[k] = clone(sp[k]);
      draft = { kind: sp.kind || S.tab, prompt: sp.prompt || "", negative: sp.negative || "", engine: sp.engine || S.engine, opts, batch: null, adult: !!sp.adult };
    }
    editPrompt(draft);
  }
  function editPrompt(t) {
    t = Object.assign({ id: null, name: "", kind: "t2i", prompt: "", negative: "", engine: S.engine, opts: {}, batch: null, adult: S.adult }, t || {});
    const box = modal(t.id ? "Изменить шаблон" : "Новый шаблон промпта");
    const name = input(t.name, () => {}, { placeholder: "Например: Портрет, тёплый закат", id: "gx-prompt-name" });
    const kind = select(t.kind, [["t2i", "Картинка по описанию"], ["edit", "Правка фото"], ["video", "Видео"], ["batch", "Пакет"], ["collage", "Коллаж"]], () => {});
    const prompt = area(t.prompt, () => {}, "Основной промпт");
    const negative = area(t.negative, () => {}, "Негативный промпт (можно пусто)");
    const engines = (S.schema.engines || []).map(e => [e.id, e.name]);
    const engine = select(t.engine || S.engine, engines, () => {});
    const opts = h("textarea", { class: "gt gx-json", rows: 4, spellcheck: "false", title: "Необязательно: JSON настроек, например {\"ratio\":\"1:1\",\"seed\":42}" });
    opts.value = JSON.stringify(t.opts || {}, null, 1);
    if (t.opts?.lab) {
      kind.disabled = engine.disabled = true;
      prompt.readOnly = negative.readOnly = opts.readOnly = true;
      box.append(h("p", {class:"note"}, "Параметры меняются в Конструкторе. Примени шаблон, внеси изменения и сохрани новую версию."));
    }
    box.append(h("label", { class: "gx-field" }, h("b", null, "Твоё имя шаблона"), name),
      h("div", { class: "row" }, h("label", null, "Вкладка:"), kind, h("label", null, "Модель:"), engine),
      h("label", { class: "gx-field" }, h("b", null, "Промпт"), prompt),
      h("label", { class: "gx-field" }, h("b", null, "Негативный промпт"), negative),
      h("details", null, h("summary", null, "Настройки (JSON, необязательно)"), opts),
      h("div", { class: "row gx-modal-actions" }, button("Отмена", closeModal, "btn-tutor"), button("💾 Сохранить", async () => {
        try {
          let parsed = {};
          try { parsed = JSON.parse(opts.value || "{}"); } catch (e) { throw new Error("Настройки должны быть JSON-объектом."); }
          if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") throw new Error("Настройки должны быть JSON-объектом.");
          const d = await post("prompts/save", { id: t.id, name: name.value, kind: kind.value, prompt: prompt.value, negative: negative.value, engine: engine.value, opts: parsed, batch: t.batch || null, adult: !!t.adult });
          closeModal(); await loadMine();
          if (S.tab === "templates") { X.tplMode = "mine"; refresh(); }
          return d;
        } catch (e) { alert(e.message); }
      }, "btn-gen")));
    name.focus();
  }
  async function renamePrompt(t) {
    const name = prompt("Новое имя шаблона:", t.name);
    if (name == null) return;
    try { await post("prompts/rename", { id: t.id, name }); await loadMine(); } catch (e) { fail(e); }
  }
  async function deletePrompt(t) {
    if (!confirm(`Удалить шаблон «${t.name}»?`)) return;
    try { await post("prompts/delete", { id: t.id }); await loadMine(); } catch (e) { fail(e); }
  }
  function applyPrompt(t) {
    post("prompts/touch", { id: t.id }).catch(() => {});
    if (t.kind === "batch") {
      const b = Object.assign({}, t.batch || {}, { prompt: t.prompt, negative: t.negative, engine: t.engine || (t.batch || {}).engine });
      applyBatchSpec(b);
      return;
    }
    const sp = Object.assign({}, t.opts || {}, { kind: t.kind, prompt: t.prompt, negative: t.negative, engine: t.engine || S.engine, adult: !!t.adult });
    // У личного варианта в prompt хранится текст пользователя. В галерее там уже собранный запрос.
    if (sp.solution) sp.description = t.prompt;
    Gen.applySpec(sp);
  }

  /* ---------------------------------------------------------- Civitai 18+ */
  function openCivitai(mode) {
    X.tplMode = "civitai";
    X.batchOpen = false;
    X.cvMode = mode === "works" ? "works" : "models";
    S.tab = "templates"; S.job = null; S.view = null; S.formError = "";
    Gen.renderTabs(); refresh();
    loadCivitai();
  }
  function loadCivitai() {
    if (X.cvMode === "models" && !X.cvModels) loadCvModels(false);
    if (X.cvMode === "works" && !X.cvWorks) loadCvWorks(false);
  }
  async function loadCvModels(append) {
    if (X.cvBusy) return;
    X.cvBusy = true; X.error = "";
    clearTimeout(cvTimer); cvTimer = null;
    try {
      const previous = append && X.cvModels ? X.cvModels.items || [] : [];
      const q = new URLSearchParams({ q: X.cvQ, base: X.cvBase, sort: X.cvSort, adult: S.adult ? "1" : "0" });
      if (append && X.cvModels && X.cvModels.next_cursor) q.set("cursor", X.cvModels.next_cursor);
      const d = await api("civitai/models?" + q);
      d.items = previous.concat(d.items || []);
      X.cvModels = d;
      if ((d.items || []).some(m => m.dl && ["downloading", "queued", "pausing"].includes(m.dl.state))) {
        cvTimer = setTimeout(() => { if (S.tab === "templates" && X.tplMode === "civitai" && X.cvMode === "models") loadCvModels(false); }, 2500);
      }
    } catch (e) {
      X.cvModels = { ok: false, msg: e.message, items: (X.cvModels && X.cvModels.items) || [], bases: ["SDXL 1.0", "Illustrious", "Pony", "SD 1.5"] };
    } finally {
      X.cvBusy = false;
      if (S.tab === "templates" && X.tplMode === "civitai") refresh();
    }
  }
  async function loadCvWorks(append) {
    if (X.cvBusy) return;
    X.cvBusy = true; X.error = "";
    try {
      const previous = append && X.cvWorks ? X.cvWorks.items || [] : [];
      const q = new URLSearchParams({ type: X.cvType, sort: X.cvWorkSort, adult: S.adult ? "1" : "0" });
      if (X.cvModel) q.set("model_id", X.cvModel.id);
      if (X.cvVersion) q.set("version_id", X.cvVersion);
      if (append && X.cvWorks && X.cvWorks.next_cursor) q.set("cursor", X.cvWorks.next_cursor);
      const d = await api("civitai/works?" + q);
      d.items = previous.concat(d.items || []);
      X.cvWorks = d;
    } catch (e) {
      X.cvWorks = { ok: false, msg: e.message, items: (X.cvWorks && X.cvWorks.items) || [] };
    } finally {
      X.cvBusy = false;
      if (S.tab === "templates" && X.tplMode === "civitai") refresh();
    }
  }
  function renderCivitai(f) {
    const modes = h("div", { class: "chips gx-cv-modes" },
      button("🧠 Модели", () => { X.cvMode = "models"; refresh(); loadCivitai(); }, "chip" + (X.cvMode === "models" ? " on" : "")),
      button("🖼 Готовые работы", () => { X.cvMode = "works"; refresh(); loadCivitai(); }, "chip" + (X.cvMode === "works" ? " on" : "")));
    f.append(modes);
    if (X.cvMode === "models") renderCvModels(f);
    else renderCvWorks(f);
  }
  function renderCvModels(f) {
    const d = X.cvModels;
    const search = input(X.cvQ, v => { X.cvQ = v; }, { placeholder: "Поиск по названию или описанию…", id: "gx-cv-search" });
    search.addEventListener("keydown", e => { if (e.key === "Enter") { X.cvModels = null; loadCvModels(false); } });
    const controls = h("div", { class: "gb gx-template-controls" },
      h("div", { class: "gx-path-row" }, search, button(X.cvBusy ? "Загружаю…" : "Найти", () => { X.cvModels = null; loadCvModels(false); }, "btn-sm", "", X.cvBusy)),
      h("div", { class: "row" },
        select(X.cvBase, [["", "Все совместимые архитектуры"]].concat(((d && d.bases) || ["SDXL 1.0", "Illustrious", "Pony", "SD 1.5"]).map(x => [x, x])), v => { X.cvBase = v; X.cvModels = null; loadCvModels(false); }),
        select(X.cvSort, [["Most Downloaded", "Самые скачиваемые"], ["Highest Rated", "С высоким рейтингом"], ["Most Liked", "Самые любимые"], ["Newest", "Новые"]], v => { X.cvSort = v; X.cvModels = null; loadCvModels(false); }),
        button("Обновить", () => { X.cvModels = null; loadCvModels(false); }, "btn-sm")),
      h("p", { class: "note" }, "Только публичные SafeTensor-чекпойнты с совместимой архитектурой. Автоматическая установка требует размер и SHA256 из API."));
    f.append(controls);
    if (!d) { f.append(h("div", { class: "note" }, "Загружаю каталог Civitai…")); return; }
    if (d.ok === false) f.append(h("div", { class: "form-error" }, d.msg || "Каталог недоступен"));
    const list = h("div", { class: "gx-model-catalog gx-cv-models" });
    for (const m of d.items || []) {
      const dl = m.dl || {};
      const active = ["downloading", "queued", "pausing"].includes(dl.state);
      const fit = m.fit || { level: "ok", text: "Проверка железа недоступна" };
      const stats = `${Number((m.stats || {}).downloadCount || 0).toLocaleString("ru-RU")} скачиваний · ♥ ${Number((m.stats || {}).thumbsUpCount || 0).toLocaleString("ru-RU")}`;
      list.append(h("article", { class: "gx-model-card" + (fit.level === "no" && !m.installed ? " off" : "") },
        h("div", { class: "gx-model-card-head" }, h("div", null,
          h("b", null, m.name + (m.version_name ? " · " + m.version_name : "")),
          h("small", null, `${m.base} · ${m.creator || "автор Civitai"}${m.curated ? " · выбор Clone Code" : ""}`)),
          h("span", { class: "gx-model-size" }, m.installed ? "Установлена" : fmtGB(m.size))),
        h("p", null, m.desc || "Описание на странице автора."),
        h("p", { class: "note" }, stats),
        h("div", { class: "gx-fit " + fit.level }, fit.text),
        active ? h("div", { class: "gx-dl" }, `${dl.pct || 0}% · ${dl.speed ? (dl.speed / 1048576).toFixed(1) + " МБ/с" : dl.state}`) : null,
        dl.state === "error" ? h("div", { class: "gx-dl err" }, dl.error || "Ошибка загрузки") : null,
        h("div", { class: "row" },
          m.installed ? button("✓ Выбрать", () => selectCvModel(m), "btn-gen") :
            button(active ? "Скачивается…" : (dl.state === "paused" || dl.state === "error" ? "▶ Продолжить" : `⬇ Скачать ${fmtGB(m.size)}`),
              () => installCvModel(m), "btn-gen", m.downloadable ? "Скачать с проверкой SHA256" : "API не дал размер или SHA256", active || fit.level === "no" || !m.downloadable),
          button("Готовые работы", () => showCvWorks(m), "btn-sm"),
          h("a", { class: "btn-sm gx-link", href: m.page, target: "_blank", rel: "noreferrer" }, "Автор и лицензия ↗")),
        h("details", null, h("summary", null, "Условия и сведения"),
          h("div", { class: "gx-detail-status" },
            h("div", null, "Файл: " + m.file),
            h("div", null, "Коммерческое использование: " + ((m.usage || {}).commercial || "смотри страницу автора")),
            h("div", null, "Производные работы: " + ((m.usage || {}).derivatives ? "разрешены" : "не указаны / запрещены")),
            m.trained_words && m.trained_words.length ? h("div", null, "Trigger words: " + m.trained_words.join(", ")) : null,
            h("div", null, "SHA256: " + (m.sha256 || "не указан"))))));
    }
    if (!(d.items || []).length) list.append(h("div", { class: "note" }, "Подходящих карточек не найдено. Измени запрос или архитектуру."));
    f.append(list);
    if (d.next_cursor) f.append(h("div", { class: "row gx-pager" }, button("Загрузить ещё", () => loadCvModels(true), "btn-tutor", "", X.cvBusy)));
  }
  async function installCvModel(m) {
    try {
      await post("civitai/install", { version: m.version });
      await loadCvModels(false);
    } catch (e) { alert(e.message); }
  }
  async function selectCvModel(m) {
    X.batchOpen = false;
    S.tab = "t2i"; S.job = null; S.view = null;
    await Gen.loadSchema();
    S.engine = m.engine_id;
    Gen.renderTabs(); refresh();
  }
  function showCvWorks(m) {
    X.cvMode = "works"; X.cvModel = { id: m.id, name: m.name }; X.cvVersion = m.version; X.cvWorks = null;
    refresh(); loadCvWorks(false);
  }
  const CV_THEMES = [
    ["all", "Все"], ["usable", "С промптом"], ["local", "Моя модель без LoRA"], ["photo", "Реализм и фото"], ["anime", "Аниме и мультфильмы"],
    ["fantasy", "Фэнтези и игры"], ["portrait", "Портреты"], ["nature", "Природа и архитектура"],
  ];
  const CV_THEME_RE = {
    photo: /photo|realistic|cinematic|35mm|85mm|фото|реалист/i,
    anime: /anime|manga|cartoon|pony|illustrious|аниме|мульт/i,
    fantasy: /fantasy|game|dragon|magic|warrior|creature|rpg|фэнтези|игр/i,
    portrait: /portrait|face|woman|man|girl|boy|портрет|лицо/i,
    nature: /nature|forest|landscape|city|architecture|building|mountain|природ|лес|город|архитект/i,
  };
  function cvLocal(w) {
    return w.spec?.engine && Gen.enginesFor("t2i").some(e => e.id === w.spec.engine && e.available);
  }
  function cvThemeMatch(w) {
    if (X.cvTheme === "local") return cvLocal(w) && !w.has_lora && w.has_prompt;
    if (X.cvTheme === "usable") return !!w.has_prompt;
    return X.cvTheme === "all" || (CV_THEME_RE[X.cvTheme] || /./).test(`${w.base || ""} ${(w.spec || {}).prompt || ""}`);
  }
  function renderCvWorks(f) {
    const d = X.cvWorks;
    const controls = h("div", { class: "gb gx-template-controls" },
      h("div", { class: "row" },
        select(X.cvType, [["image", "Картинки"], ["video", "Видео"]], v => { X.cvType = v; X.cvWorks = null; loadCvWorks(false); }),
        select(X.cvWorkSort, [["Most Reactions", "С наибольшей реакцией"], ["Most Comments", "Обсуждаемые"], ["Newest", "Новые"]], v => { X.cvWorkSort = v; X.cvWorks = null; loadCvWorks(false); }),

        button("Обновить", () => { X.cvWorks = null; loadCvWorks(false); }, "btn-sm")),
      X.cvModel ? h("div", { class: "row" }, h("span", { class: "pill" }, "Модель: " + X.cvModel.name),
        button("Показать все модели", () => { X.cvModel = null; X.cvVersion = 0; X.cvWorks = null; loadCvWorks(false); }, "btn-sm")) : null,
      h("div", { class:"chips gx-themes" }, CV_THEMES.map(([id,label]) =>
        button(label, () => { X.cvTheme=id; refresh(); }, "chip" + (X.cvTheme===id ? " on" : "")))));
    f.append(h("div",{class:"gx-feed-title"},h("b",null,"Вдохновение"),h("span",null,"Работы сообщества Civitai")));
    f.append(controls);
    if (!d) { f.append(h("div", { class: "note" }, "Загружаю работы Civitai…")); return; }
    if (d.ok === false) f.append(h("div", { class: "form-error" }, d.msg || "Галерея недоступна"));
    const grid = h("div", { class: "gx-template-grid gx-cv-works" });
    const visibleWorks = (d.items || []).filter(cvThemeMatch);
    for (const w of visibleWorks) {
      const preview = w.thumb ? h("img", { src: w.thumb, alt: S.adult ? "18+ работа Civitai" : "Работа Civitai", loading: "lazy", onerror: e => { e.target.replaceWith(h("span", {class:"gx-cv-no-preview"},"Превью недоступно")); } }) : h("div", { class: "gx-cv-no-preview" }, w.type === "video" ? "🎬" : "🖼");
      grid.append(h("article", { class: "gx-template-card" },
        h("button", { class: "gx-template-preview", "aria-label":"Подробнее · "+(w.username || w.id), onclick: () => cvWorkDetail(w) }, preview),
        h("span",{class:"gx-hearts"},"♥ "+Number(w.stats?.likeCount || 0).toLocaleString("ru-RU")),
        h("div", { class: "gx-template-body" }, h("b", null, `${w.username || "Civitai"} · #${w.id}`),
          h("p", null, w.has_prompt ? w.spec.prompt : "Промпт не опубликован — доступен только просмотр."),
          h("div", { class: "gx-template-tags" }, h("span", null, w.type === "video" ? "Видео" : "Картинка"), w.base ? h("span", null, w.base) : null, w.has_lora ? h("span", null, "Есть LoRA") : null),
          w.spec?.kind === "t2i" ? h("small", null, cvLocal(w) ? "Модель автора доступна" : "На другой модели · результат изменится") : null,
          h("div", { class: "row" }, button("Подробнее", () => cvWorkDetail(w)),
            w.has_prompt ? button("▶ Применить", () => applyCvWork(w), "btn-gen") : null))));
    }
    if (!visibleWorks.length) grid.append(h("div", { class: "note" }, X.cvTheme === "local"
      ? "Среди загруженных работ нет совпадений. В «Моделях» открой «Готовые работы» установленной версии."
      : "Работы не найдены. Попробуй другую тематику, тип или сортировку."));
    f.append(grid);
    if (d.next_cursor) f.append(h("div", { class: "row gx-pager" }, button("Загрузить ещё", () => loadCvWorks(true), "btn-tutor", "", X.cvBusy)));
  }
  async function cvWorkDetail(w) {
    const box = modal(`Civitai · ${w.username || "работа"} · #${w.id}`, true);
    const media = w.type === "video" ? h("video", { class: "gx-cv-detail-media", src: w.url, controls: "1" }) :
      h("img", { class: "gx-cv-detail-media", src: w.url, alt: S.adult ? "18+ работа Civitai" : "Работа Civitai", loading: "lazy" });
    const modelBox = h("div", { class: "gx-detail-status" }, "Проверяю модель оригинала…");
    const actions = h("div", { class: "row gx-modal-actions" },
      h("a", { class: "btn-sm gx-link", href: w.page, target: "_blank", rel: "noreferrer" }, "Оригинал ↗"),
      w.has_prompt ? button("⧉ Копировать промпт", async () => {
        try { await navigator.clipboard.writeText(w.spec.prompt); } catch (e) { alert("Не удалось скопировать: " + e.message); }
      }, "btn-sm") : null,
      w.has_prompt ? button("☆ Сохранить шаблон", () => saveCvWork(w), "btn-tutor") : null,
      w.has_prompt ? button("↻ Повторить и изменить", () => applyCvWork(w), "btn-gen") : null);
    box.append(media, h("p", { class: "note" }, w.note), modelBox,
      w.has_prompt ? h("details", { open: "1" }, h("summary", null, "Промпт"), h("pre", { class: "gx-template-prompt" }, w.spec.prompt),
        w.spec.negative ? h("pre", { class: "gx-template-prompt" }, "Негативный: " + w.spec.negative) : null) : null,
      h("div", { class: "gx-detail-status" },
        h("div", null, `Размер: ${w.width || "—"}×${w.height || "—"}`),
        w.spec && w.spec.steps ? h("div", null, "Шаги: " + w.spec.steps) : null,
        w.spec && w.spec.cfg != null ? h("div", null, "CFG: " + w.spec.cfg) : null,
        w.spec && w.spec.seed != null ? h("div", null, "Зерно: " + w.spec.seed) : null,
        w.sampler ? h("div", null, "Sampler оригинала: " + w.sampler) : null), actions);
    if (!w.version_id) {
      modelBox.textContent = "Версия модели в метаданных не указана — автоматически скачать её нельзя.";
      return;
    }
    try {
      const d = await api(`civitai/version?id=${w.version_id}&adult=${S.adult ? "1" : "0"}`);
      const m = d.item;
      w.model_info = m;
      modelBox.innerHTML = "";
      const fit = m.fit || { level: "ok", text: "Проверка железа недоступна" };
      modelBox.append(h("b", null, `Модель: ${m.name} · ${m.version_name}`),
        h("span", null, `${m.base} · ${m.installed ? "уже установлена" : fmtGB(m.size)}`),
        h("div", { class: "gx-fit " + fit.level }, fit.text));
      if (m.installed && w.spec) {
        w.spec.engine = m.engine_id;
        if (w.spec.civitai) w.spec.civitai.engine = m.engine_id;
      }
      if (m.installed) actions.prepend(button("✓ Выбрать эту модель", () => {
        applyCvWork(w);
      }, "btn-gen"));
      else actions.prepend(button(fit.level === "no" ? "Модель не помещается" : `⬇ Скачать модель ${fmtGB(m.size)}`, async () => {
        try {
          await post("civitai/install", { version: m.version });
          closeModal(); X.cvMode = "models"; X.cvModels = null; refresh(); loadCvModels(false);
        } catch (e) { alert(e.message); }
      }, "btn-gen", fit.text, fit.level === "no" || !m.downloadable));
    } catch (e) {
      modelBox.textContent = "Не удалось получить модель оригинала: " + e.message;
    }
  }
  function applyCvWork(w) {
    if (!w.spec) {
      closeModal();
      if (w.model_info && w.model_info.installed) selectCvModel(w.model_info);
      return;
    }
    closeModal();
    Gen.applySpec(Object.assign({}, w.spec, { adult: !!w.adult }));
  }
  async function saveCvWork(w) {
    if (!w.spec) return;
    const opts = {};
    for (const k of ["ratio", "mp", "seed", "steps", "cfg", "engine", "civitai"]) if (w.spec[k] != null) opts[k] = w.spec[k];
    try {
      await post("prompts/save", { name: `Civitai · ${w.username || "работа"} · #${w.id}`, kind: w.spec.kind,
        prompt: w.spec.prompt, negative: w.spec.negative || "", engine: w.spec.engine || S.engine, opts, adult: !!w.adult });
      X.mineLoaded = false;
      alert(w.adult ? "Шаблон сохранён в «Мои промпты» 18+." : "Шаблон сохранён в «Мои промпты».");
    } catch (e) { alert(e.message); }
  }

  /* ---------------------------------------------------------- докачка моделей */
  let modelRequest = 0, modelSolution = null;
  async function openModels(cap, solution = null) {
    X.modelCap = cap || "t2i";
    const box = modal(["agent", "vision", "features"].includes(X.modelCap) ? "Модели и компоненты" : "Добавить модель", true);
    modelSolution = solution && { ...solution, cap: X.modelCap };
    X.modelData = null;
    await loadModels();
    if (!box.isConnected) return;
    clearInterval(modelTimer);
    modelTimer = setInterval(async () => {
      const active = (X.modelData && X.modelData.groups || []).some(g => g.downloading);
      if (active) await loadModels(false);
    }, 2500);
  }
  async function loadModels(showLoading) {
    const request = ++modelRequest;
    try {
      const data = await api("models/catalog?cap=" + encodeURIComponent(X.modelCap));
      if (request !== modelRequest) return;
      X.modelData = data;
      renderModels();
    } catch (e) {
      if (request !== modelRequest) return;
      const box = document.querySelector(".gx-modal");
      if (box) { box.innerHTML = ""; box.append(h("div", { class: "form-error" }, e.message), button("Повторить", () => loadModels(), "btn-gen")); }
    }
  }
  async function pickComfy(btn) {
    if (!confirm("Выбери свою доверенную установку ComfyUI Portable. При генерации будет запускаться Python из этой папки. Файлы останутся на месте.")) return;
    btn.disabled = true;
    try {
      const result = await post("models/pickcomfy");
      if (!result.changed) return;
      await Gen.refreshSolutionModels();
      refresh();
      if (btn.isConnected) await loadModels();
    } catch (e) { alert(e.message); }
    finally { btn.disabled = false; }
  }
  function capMatch(g) {
    if (X.modelCap === "agent") return g.kind === "llm";
    if (X.modelCap === "vision") return g.kind === "vlm";
    if (X.modelCap === "features") return g.kind === "feature";
    if (X.modelCap === "upscale") return g.id === "upscale";
    if (X.modelCap === "video") return g.id === "wan";
    return g.kind === "image" && (g.caps || []).includes(X.modelCap);
  }
  function renderModels() {
    const box = document.querySelector(".gx-modal");
    const d = X.modelData;
    if (!box || !d) return;
    const scroll = box.scrollTop;
    box.innerHTML = "";
    const categories = modelSolution ? [[modelSolution.cap, "Для решения"], ["features", "Функции"]]
      : [["agent", "Агент"], ["vision", "Зрение"], ["t2i", "Картинки"], ["edit", "ИИ-правка"],
        ["video", "Видео"], ["upscale", "Увеличение"], ["features", "Функции"]];
    box.append(h("div", { class: "chips gx-model-tabs" }, categories.map(([id, label]) =>
      button(label, async () => { X.modelCap = id; X.modelData = null; await loadModels(); }, "chip" + (X.modelCap === id ? " on" : "")))));
    box.append(h("div", { class: "gx-models-summary" },
      h("span", null, `ОЗУ: ${d.hw.ram == null ? "—" : d.hw.ram + " ГБ"}`),
      h("span", null, `VRAM: ${d.hw.vram == null ? "не определена" : d.hw.vram + " ГБ"}`),
      h("span", null, `Свободно: ${fmtGB(d.disk_free)}`),
      h("span", { class: "note" }, d.dir),
      button("📁 Папка моделей", async () => { try { await post("models/openfolder", { cap: X.modelCap }); } catch (e) { alert(e.message); } })));
    if (!["agent", "vision", "features"].includes(X.modelCap)) {
      const pick = button("Выбрать папку ComfyUI", () => pickComfy(pick));
      box.append(h("div", { class: "row" }, pick, button("Проверить файлы", async () => {
        await loadModels();
        await Gen.refreshSolutionModels();
        refresh();
      })));
      if (d.comfy_installed === false) box.append(h("p", { class: "note" },
        "Сначала подключи ComfyUI Portable или скачай ComfyUI во вкладке «Функции»."));
    }
    const token = h("input", { class: "gt sm", type: "password", placeholder: d.token ? "Токен Hugging Face сохранён" : "Токен Hugging Face — только для закрытой Ideogram" });
    token.value = X.hfToken;
    token.addEventListener("input", () => { X.hfToken = token.value; });
    box.append(h("details", { class: "gx-token" }, h("summary", null, "Доступ к закрытым моделям (Ideogram)"),
      h("p", { class: "note" }, "Бесплатный Read-токен с huggingface.co/settings/tokens. На странице модели нужно принять лицензию."),
      h("div", { class: "gx-path-row" }, token, button("Сохранить токен", async () => {
        try { await post("models/token", { token: X.hfToken }); X.hfToken = ""; await loadModels(); } catch (e) { alert(e.message); }
      }))));
    const groups = (d.groups || []).filter(capMatch).filter(g => !modelSolution ||
      (X.modelCap === "features" ? g.id === "component_comfy" : modelSolution.ids.includes(g.id)));
    if (modelSolution) groups.sort((a, b) => Number(b.id === modelSolution.selected) - Number(a.id === modelSolution.selected));
    const list = h("div", { class: "gx-model-catalog" });
    if (!groups.length) list.append(h("div", { class: "note" }, "Для этого режима нет совместимых моделей."));
    for (const g of groups) {
      const fit = g.fit || { level: "ok", text: "" };
      const files = h("div", { class: "gx-model-files" });
      for (const f of g.items || []) {
        const dl = f.dl;
        const dlText = dl && (dl.state === "queued" ? "В очереди" : dl.state === "pausing" ? "Пауза…" :
          `${dl.pct || 0}% · ${dl.speed ? (dl.speed / 1048576).toFixed(1) + " МБ/с" : dl.got ? "Скачивание" : "Соединение…"}`);
        files.append(h("div", { class: "gx-file-row" },
          h("span", { class: f.installed ? "ok" : "muted" }, f.installed ? "✓" : "○"),
          h("span", { class: "gx-file-name", title: f.rel }, f.addon && f.kind !== "file" ? f.title : f.file),
          h("span", null, f.size ? fmtGB(f.size) : (f.kind === "file" ? "—" : "архив")),
          dl && ["downloading", "queued", "pausing"].includes(dl.state) ? h("span", { class: "gx-dl" }, dl.verify ? "Проверка файла…" : dlText,
            button("⏸", async () => { await post("models/pause", { key: f.key }); await loadModels(); }, "btn-sm", "Пауза")) : null,
          dl && ["paused", "error"].includes(dl.state) ? h("span", { class: "gx-dl err" }, dl.error || "Пауза",
            button("▶", async () => { await post("models/start", { key: f.key, token: X.hfToken }); await loadModels(); }, "btn-sm", "Продолжить")) : null,
          dl && ["downloading", "queued", "paused", "error"].includes(dl.state) ? button("✕", async () => { await post("models/cancel", { key: f.key }); await loadModels(); }, "btn-sm", "Отменить и удалить .part") : null));
      }
      const needsComfy = modelSolution && g.kind === "image" && d.comfy_installed === false;
      const canSelect = !needsComfy && capMatch(g) && g.installed && g.kind === "image" && g.id !== "upscale";
      const canSelectAgent = g.kind === "llm" && g.installed;
      const canConnect = g.installed && (g.kind === "vlm" || g.kind === "feature");
      const downloadLabel = g.id === "telegram" ? "Включить" : (fit.level === "no" ? "Не подходит этому ПК" : `⬇ Скачать ${fmtGB(g.need)}`);
      list.append(h("article", { class: "gx-model-card" + (fit.level === "no" && !g.installed ? " off" : "") },
        h("div", { class: "gx-model-card-head" }, h("div", null, h("b", null, g.name), h("small", null, [g.style, ...g.license].filter(Boolean).join(" · "))),
          h("span", { class: "gx-model-size" }, g.installed ? "Установлена" : fmtGB(g.need))),
        h("p", null, g.what), g.best ? h("p", { class: "note" }, "Лучше всего: " + g.best) : null,
        g.speed ? h("p", { class: "note" }, "⏱ " + g.speed) : null,
        h("div", { class: "gx-fit " + fit.level }, fit.text),
        h("div", { class: "row" },
          canSelect ? button("✓ Выбрать для работы", () => selectModel(g.id, g.kind), "btn-gen") : null,
          canSelectAgent ? button("✓ Выбрать в агенте", () => selectModel(g.id, g.kind), "btn-gen") : null,
          canConnect ? button("✓ Подключить", () => downloadGroup(g.id), "btn-gen") : null,
          !g.installed ? button(downloadLabel, () => downloadGroup(g.id), "btn-gen", "", needsComfy || fit.level === "no" || g.downloading) : null,
          g.page ? h("a", { class: "btn-sm gx-link", href: g.page, target: "_blank", rel: "noreferrer" }, "Страница модели ↗") : null),
        h("details", null, h("summary", null, `Файлы: ${g.items.length}${g.missing_n ? ` · скачать ещё ${g.missing_n}` : ""}`), files)));
    }
    box.append(list);
    box.scrollTop = scroll;
  }
  async function downloadGroup(id) {
    try { await post("models/start", { group: id, token: X.hfToken }); await loadModels(); }
    catch (e) { alert(e.message); }
  }
  async function selectModel(id, kind) {
    if (kind === "llm") {
      const g = (X.modelData.groups || []).find(x => x.id === id);
      if (!g) return;
      await post("models/select", { group: id });
      const st = await (await fetch("/api/state")).json();
      customModels = st.custom_models || [];
      closeModal();
      await pickMode("custom:" + g.name);
      return;
    }
    if (modelSolution) {
      closeModal();
      await Gen.refreshSolutionModels(id);
      return;
    }
    S.engine = id;
    if (X.batchOpen) X.batch.engine = id;
    closeModal();
    await Gen.loadSchema();
    refresh();
  }

  document.addEventListener("keydown", e => { if (e.key === "Escape" && document.querySelector(".gx-modal-overlay")) closeModal(); });
  return { handles: isExt, enter, leave, renderForm, renderResult, openModels, openCivitai, saveCurrent, applyBatchSpec, batchButton, openBatch, closeBatch,
    _state: X, _api: api, _batchSpec: batchSpec, _applyPrompt: applyPrompt };
})();
window.GenExt = GenExt;
