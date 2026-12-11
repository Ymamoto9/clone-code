/* Clone Code — пакетная обработка, библиотека ComfyUI, свои промпты и докачка моделей. */
const GenExt = (() => {
  "use strict";
  const S = Gen.S, h = Gen.h;
  let timer = null, modelTimer = null, templateTimer = null;

  const freshBatch = () => ({
    kind: "edit", source: { folder: "", files: [], recursive: false, videos: false },
    prompt: "", negative: "", engine: S.engine || "ideogram", variants: 2, seed: "",
    output: { mode: "auto", folder: "", format: "jpg", quality: 95, overwrite: false },
    orig_size: true, resume: true, max_errors: 5, pause_sec: 0, after: "nothing",
    keep: 15, denoise: 0.6, steps: "", magic: false, limit: 0,
    color: { auto: true }, upscale: { factor: 4, model: "" },
  });
  const X = {
    batch: freshBatch(), scan: null, batches: [], batchView: null, upscaleModels: [],
    tplMode: "comfy", tplCat: "all", tplQuery: "", tplApi: false, tplData: null, tplPage: 0, mine: [],
    modelCap: "t2i", modelData: null, hfToken: "", busy: false, error: "",
  };

  async function api(path, body) {
    const r = await fetch("/api/gen/x/" + path, body === undefined ? undefined : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const d = await r.json();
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
  const isExt = tab => tab === "batch" || tab === "templates";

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
      if (S.tab === "batch" && X.batchView && ["queued", "running"].includes(X.batchView.state)) pollBatch(X.batchView.id, false);
    }, 1600);
    if (S.tab === "batch") loadBatches();
    if (S.tab === "templates") X.tplMode === "mine" ? loadMine() : loadTemplates();
  }
  function leave() {
    clearInterval(timer); timer = null;
    clearTimeout(templateTimer); templateTimer = null;
    closeModal();
  }
  function renderForm(f) {
    if (S.tab === "batch") {
      renderBatchForm(f);
      if (!X.batchLoaded) { X.batchLoaded = true; loadBatches(); }
    } else if (S.tab === "templates") {
      renderTemplates(f);
      if (X.tplMode === "comfy" && !X.tplData) loadTemplates();
      if (X.tplMode === "mine" && !X.mineLoaded) loadMine();
    }
  }
  function renderResult(R) {
    R.innerHTML = "";
    if (S.tab === "batch") renderBatchResult(R);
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
      if (S.tab === "batch") Gen.renderResult();
    } catch (e) { /* ComfyUI ещё не поднят — форма остаётся доступной */ }
  }
  async function pickFolder(target) {
    const b = X.batch;
    try {
      const start = target === "output" ? b.output.folder : b.source.folder;
      const d = await post("batch/pickfolder", { start });
      if (!d.folder) return;
      if (target === "output") b.output.folder = d.folder;
      else { b.source.folder = d.folder; b.source.files = []; X.scan = null; }
      refresh();
      if (target === "source") scanBatch();
    } catch (e) { fail(e); }
  }
  async function pickFiles() {
    try {
      const d = await post("batch/pickfiles", { start: X.batch.source.folder });
      if (!d.files || !d.files.length) return;
      X.batch.source.files = d.files;
      if (!X.batch.source.folder) X.batch.source.folder = String(d.files[0]).split(/[\\/]/).slice(0, -1).join("\\");
      X.scan = null; refresh(); scanBatch();
    } catch (e) { fail(e); }
  }
  async function scanBatch() {
    if (X.busy) return;
    X.busy = true; X.error = "";
    try {
      X.scan = await post("batch/scan", batchSpec());
      if (S.tab === "batch") Gen.renderResult();
    } catch (e) { fail(e); }
    finally { X.busy = false; if (S.tab === "batch") Gen.renderForm(); }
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
      if (redraw !== false && S.tab === "batch") Gen.renderResult();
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
  function applyBatchSpec(sp) {
    X.batch = Object.assign(freshBatch(), clone(sp || {}));
    X.batch.source = Object.assign(freshBatch().source, (sp && sp.source) || {});
    X.batch.output = Object.assign(freshBatch().output, (sp && sp.output) || {});
    X.batch.color = Object.assign({ auto: true }, (sp && sp.color) || {});
    X.batch.upscale = Object.assign(freshBatch().upscale, (sp && sp.upscale) || {});
    X.scan = null; X.batchView = null; S.tab = "batch"; S.view = null; S.job = null;
    Gen.renderTabs(); refresh(); loadBatches();
    if (X.batch.source.folder || X.batch.source.files.length) scanBatch();
  }

  function renderBatchForm(f) {
    f.innerHTML = "";
    const b = X.batch;
    const err = errorBox();
    if (err) f.append(err);
    const kinds = [["edit", "🖼 Править фото"], ["video", "🎬 Оживить в видео"], ["color", "🎛 Цвет и свет"], ["upscale", "🔍 Увеличить"]];
    const kindButtons = h("div", { class: "chips gx-batch-kinds" });
    for (const [id, label] of kinds) kindButtons.append(button(label, () => {
      b.kind = id; X.scan = null; X.error = "";
      if (id === "edit") b.engine = (Gen.enginesFor("edit").find(e => e.available) || {}).id || S.engine;
      if (id === "upscale" && !b.upscale.model) b.upscale.model = X.upscaleModels[0] || "";
      refresh(); if (b.source.folder) scanBatch();
    }, "chip" + (b.kind === id ? " on" : "")));
    f.append(Gen.block("gx-batch-kind", 1, "🗂", "Что сделать со всеми файлами", "одна операция на всю папку", kindButtons,
      "Для ночной обработки фотографа выбери «Править фото». «Цвет и свет» работает без нейросети и закончится за секунды."));

    const srcBody = h("div", { class: "gx-stack" },
      h("div", { class: "fld-label" }, h("b", null, "Папка с исходниками"), " — исходные файлы не изменяются"),
      h("div", { class: "gx-path-row" },
        input(b.source.folder, v => { b.source.folder = v.trim(); b.source.files = []; X.scan = null; }, { placeholder: "D:\\Фото\\Свадьба", id: "gx-source-path" }),
        button("📁 Выбрать…", () => pickFolder("source"))),
      h("div", { class: "row" },
        button("Выбрать отдельные файлы…", pickFiles),
        button(X.busy ? "Сканирую…" : "Проверить файлы", scanBatch, "btn-sm", "Посчитать файлы и показать превью", X.busy)),
      b.source.files.length ? h("div", { class: "note" }, `Выбрано отдельных файлов: ${b.source.files.length}`) : null,
      check(b.source.recursive, "Включая вложенные папки", v => { b.source.recursive = v; X.scan = null; }),
      b.kind === "video" ? check(b.source.videos, "Брать также видеофайлы — первый кадр каждого станет началом ролика", v => { b.source.videos = v; X.scan = null; }) : null,
      X.scan ? h("div", { class: "gx-scan-line" }, `Найдено: ${X.scan.n} · фото ${X.scan.images} · видео ${X.scan.videos} · ≈ ${X.scan.est.text}`) : null);
    f.append(Gen.block("gx-batch-source", 2, "📂", "Файлы", "папка или несколько выбранных снимков", srcBody,
      "Можно до 5000 файлов. Папка «обработанные» и прошлые результаты автоматически пропускаются. {имя} в промпте заменится на имя файла."));

    let modelBody = null;
    if (b.kind === "edit" || b.kind === "video") {
      const engines = b.kind === "edit" ? Gen.enginesFor("edit") : (S.schema.engines || []).filter(e => e.id === "wan");
      if (b.kind === "video") b.engine = "wan";
      const opts = engines.map(e => [e.id, `${e.name}${e.available ? "" : " — не скачана"}`, !e.available]);
      if (!opts.some(o => o[0] === b.engine && !o[2])) b.engine = (engines.find(e => e.available) || engines[0] || {}).id || b.engine;
      modelBody = h("div", { class: "gx-stack" }, h("div", { class: "row" },
        select(b.engine, opts, v => { b.engine = v; S.engine = v; refresh(); }),
        button("＋ Добавить модель", () => openModels(b.kind === "video" ? "video" : "edit"))));
    } else if (b.kind === "upscale") {
      modelBody = h("div", { class: "gx-stack" },
        X.upscaleModels.length ? h("div", { class: "row" },
          select(b.upscale.model, X.upscaleModels.map(x => [x, x]), v => { b.upscale.model = v; }),
          select(b.upscale.factor, [[2, "×2"], [4, "×4"]], v => { b.upscale.factor = Number(v); }),
          button("＋ Добавить модель", () => openModels("upscale"))) :
          h("div", null, h("div", { class: "note" }, "Модель увеличения ещё не установлена."), button("＋ Скачать модель увеличения", () => openModels("upscale"))));
    } else {
      const presets = (S.schema.color_presets || []).filter(p => p.id);
      modelBody = h("div", { class: "gx-stack" }, h("div", { class: "chips" },
        presets.map(p => button(p.name, () => { b.color = Object.assign({}, p.adj); }, "chip"))),
        h("div", { class: "note" }, "Обычная цветокоррекция через Pillow: быстро, без ComfyUI и без перерисовки лиц."));
    }
    if (modelBody) f.append(Gen.block("gx-batch-model", 3, "🧠", "Модель и способ обработки", "что будет работать ночью", modelBody));

    if (b.kind === "edit" || b.kind === "video") {
      const eng = (S.schema.engines || []).find(e => e.id === b.engine) || {};
      const promptBody = h("div", { class: "gx-stack" },
        area(b.prompt, v => { b.prompt = v; }, b.kind === "video" ? "Что должно двигаться в каждом ролике?" : "Что изменить на каждом фото? Например: естественная ретушь кожи, убрать блеск, лицо и фон не менять"),
        h("div", { class: "row" }, button("☆ Сохранить как шаблон", () => saveCurrent({ kind: "batch", batch: batchSpec() }))),
        h("div", { class: "row" },
          h("label", null, "Вариантов на файл:"),
          select(b.variants, [[1, "1"], [2, "2"], [3, "3"], [4, "4"]], v => { b.variants = Number(v); }),
          h("label", null, "Зерно:"),
          input(b.seed, v => { b.seed = v.trim(); }, { placeholder: "случайное", inputmode: "numeric", style: "width:10rem" })));
      f.append(Gen.block("gx-batch-prompt", 4, "📝", b.kind === "video" ? "Общее движение" : "Общий промпт", "применится к каждому файлу", promptBody));
      if (b.kind === "edit") {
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
        cur ? h("div", { class: "gx-current" }, h("img", { src: cur.thumb, alt: "" }), h("div", null, h("b", null, cur.name), h("div", null, `Файл ${cur.i} из ${cur.n} · вариант ${cur.v} из ${cur.V}`))) : null,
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
        for (const f of v.recent) recent.append(f.video ? h("video", { src: f.url, controls: "1" }) : h("img", { src: f.url, alt: f.name, onclick: () => window.open(f.url, "_blank") }));
        card.append(h("h3", null, "Последние результаты"), recent);
      }
      if (v.errors && v.errors.length) card.append(h("details", { class: "gx-log" }, h("summary", null, `Ошибки (${v.errors.length})`), v.errors.map(e => h("div", null, `${e.name}: ${e.error}`))));
      if (v.log && v.log.length) card.append(h("details", { class: "gx-log" }, h("summary", null, "Журнал"), v.log.map(x => h("div", null, x))));
      box.append(card);
    }
    if (X.scan) {
      const samples = h("div", { class: "gx-sample-grid" });
      for (const it of X.scan.sample || []) samples.append(h("figure", null,
        it.video ? h("div", { class: "gx-video-thumb" }, "🎬") : h("img", { src: it.thumb, alt: it.name }),
        h("figcaption", { title: it.rel }, it.name)));
      box.append(h("section", { class: "gx-scan-card" }, h("h3", null, `Проверка источника: ${X.scan.n} файлов`),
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
    f.innerHTML = "";
    const modes = h("div", { class: "chips gx-template-modes" },
      button("📚 Шаблоны ComfyUI", () => { X.tplMode = "comfy"; refresh(); loadTemplates(); }, "chip" + (X.tplMode === "comfy" ? " on" : "")),
      button("📝 Мои промпты", () => { X.tplMode = "mine"; refresh(); loadMine(); }, "chip" + (X.tplMode === "mine" ? " on" : "")));
    f.append(modes);
    if (X.tplMode === "mine") return renderMine(f);
    renderComfyTemplates(f);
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
    try { const d = await api("prompts/list"); X.mine = d.list || []; if (S.tab === "templates" && X.tplMode === "mine") refresh(); }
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
      draft = { kind: "batch", prompt: b.prompt || "", negative: b.negative || "", engine: b.engine || "", batch: b, opts: {} };
    } else {
      const opts = {};
      for (const k of ["ratio", "mp", "count", "seed", "steps", "cfg", "keep", "denoise", "magic", "collage", "color"]) if (sp[k] != null) opts[k] = clone(sp[k]);
      draft = { kind: sp.kind || S.tab, prompt: sp.prompt || "", negative: sp.negative || "", engine: sp.engine || S.engine, opts, batch: null };
    }
    editPrompt(draft);
  }
  function editPrompt(t) {
    t = Object.assign({ id: null, name: "", kind: "t2i", prompt: "", negative: "", engine: S.engine, opts: {}, batch: null }, t || {});
    const box = modal(t.id ? "Изменить шаблон" : "Новый шаблон промпта");
    const name = input(t.name, () => {}, { placeholder: "Например: Портрет, тёплый закат", id: "gx-prompt-name" });
    const kind = select(t.kind, [["t2i", "Картинка по описанию"], ["edit", "Правка фото"], ["video", "Видео"], ["batch", "Пакет"], ["collage", "Коллаж"]], () => {});
    const prompt = area(t.prompt, () => {}, "Основной промпт");
    const negative = area(t.negative, () => {}, "Негативный промпт (можно пусто)");
    const engines = (S.schema.engines || []).map(e => [e.id, e.name]);
    const engine = select(t.engine || S.engine, engines, () => {});
    const opts = h("textarea", { class: "gt gx-json", rows: 4, spellcheck: "false", title: "Необязательно: JSON настроек, например {\"ratio\":\"1:1\",\"seed\":42}" });
    opts.value = JSON.stringify(t.opts || {}, null, 1);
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
          const d = await post("prompts/save", { id: t.id, name: name.value, kind: kind.value, prompt: prompt.value, negative: negative.value, engine: engine.value, opts: parsed, batch: t.batch || null });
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
    const sp = Object.assign({}, t.opts || {}, { kind: t.kind, prompt: t.prompt, negative: t.negative, engine: t.engine || S.engine });
    Gen.applySpec(sp);
  }

  /* ---------------------------------------------------------- докачка моделей */
  async function openModels(cap) {
    X.modelCap = cap || "t2i";
    modal("Добавить модель", true);
    await loadModels();
    clearInterval(modelTimer);
    modelTimer = setInterval(async () => {
      const active = (X.modelData && X.modelData.groups || []).some(g => g.downloading);
      if (active) await loadModels(false);
    }, 2500);
  }
  async function loadModels(showLoading) {
    try {
      X.modelData = await api("models/catalog");
      renderModels();
    } catch (e) {
      const box = document.querySelector(".gx-modal");
      if (box) { box.innerHTML = ""; box.append(h("div", { class: "form-error" }, e.message), button("Повторить", () => loadModels(), "btn-gen")); }
    }
  }
  function capMatch(g) {
    if (X.modelCap === "upscale") return g.id === "upscale";
    if (X.modelCap === "video") return g.id === "wan";
    return (g.caps || []).includes(X.modelCap);
  }
  function renderModels() {
    const box = document.querySelector(".gx-modal");
    const d = X.modelData;
    if (!box || !d) return;
    const scroll = box.scrollTop;
    box.innerHTML = "";
    box.append(h("div", { class: "gx-models-summary" },
      h("span", null, `ОЗУ: ${d.hw.ram == null ? "—" : d.hw.ram + " ГБ"}`),
      h("span", null, `VRAM: ${d.hw.vram == null ? "не определена" : d.hw.vram + " ГБ"}`),
      h("span", null, `Свободно: ${fmtGB(d.disk_free)}`),
      h("span", { class: "note" }, d.dir),
      button("📁 Папка моделей", async () => { try { await post("models/openfolder", {}); } catch (e) { alert(e.message); } })));
    const token = h("input", { class: "gt sm", type: "password", placeholder: d.token ? "Токен Hugging Face сохранён" : "Токен Hugging Face — только для закрытой Ideogram" });
    token.value = X.hfToken;
    token.addEventListener("input", () => { X.hfToken = token.value; });
    box.append(h("details", { class: "gx-token" }, h("summary", null, "Доступ к закрытым моделям (Ideogram)"),
      h("p", { class: "note" }, "Бесплатный Read-токен с huggingface.co/settings/tokens. На странице модели нужно принять лицензию."),
      h("div", { class: "gx-path-row" }, token, button("Сохранить токен", async () => {
        try { await post("models/token", { token: X.hfToken }); X.hfToken = ""; await loadModels(); } catch (e) { alert(e.message); }
      }))));
    const groups = (d.groups || []).filter(g => capMatch(g) || !["upscale", "video"].includes(X.modelCap) && g.id !== "upscale");
    const list = h("div", { class: "gx-model-catalog" });
    for (const g of groups) {
      const fit = g.fit || { level: "ok", text: "" };
      const files = h("div", { class: "gx-model-files" });
      for (const f of g.items || []) {
        const dl = f.dl;
        files.append(h("div", { class: "gx-file-row" },
          h("span", { class: f.installed ? "ok" : "muted" }, f.installed ? "✓" : "○"),
          h("span", { class: "gx-file-name", title: f.rel }, f.file),
          h("span", null, fmtGB(f.size)),
          dl && ["downloading", "queued", "pausing"].includes(dl.state) ? h("span", { class: "gx-dl" }, `${dl.pct}% · ${dl.speed ? (dl.speed / 1048576).toFixed(1) + " МБ/с" : dl.state}`,
            button("⏸", async () => { await post("models/pause", { key: f.key }); await loadModels(); }, "btn-sm", "Пауза")) : null,
          dl && ["paused", "error"].includes(dl.state) ? h("span", { class: "gx-dl err" }, dl.error || "Пауза",
            button("▶", async () => { await post("models/start", { key: f.key, token: X.hfToken }); await loadModels(); }, "btn-sm", "Продолжить")) : null,
          dl && ["downloading", "queued", "paused", "error"].includes(dl.state) ? button("✕", async () => { await post("models/cancel", { key: f.key }); await loadModels(); }, "btn-sm", "Отменить и удалить .part") : null));
      }
      const canSelect = capMatch(g) && g.installed && g.id !== "upscale";
      list.append(h("article", { class: "gx-model-card" + (fit.level === "no" && !g.installed ? " off" : "") },
        h("div", { class: "gx-model-card-head" }, h("div", null, h("b", null, g.name), h("small", null, `${g.style || ""} · ${g.license.join(", ")}`)),
          h("span", { class: "gx-model-size" }, g.installed ? "Установлена" : fmtGB(g.need))),
        h("p", null, g.what), g.best ? h("p", { class: "note" }, "Лучше всего: " + g.best) : null,
        g.speed ? h("p", { class: "note" }, "⏱ " + g.speed) : null,
        h("div", { class: "gx-fit " + fit.level }, fit.text),
        h("div", { class: "row" },
          canSelect ? button("✓ Выбрать для работы", () => selectModel(g.id), "btn-gen") : null,
          !g.installed ? button(fit.level === "no" ? "Не подходит этому ПК" : `⬇ Скачать ${fmtGB(g.need)}`, () => downloadGroup(g.id), "btn-gen", "", fit.level === "no" || g.downloading) : null,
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
  async function selectModel(id) {
    S.engine = id;
    if (S.tab === "batch") X.batch.engine = id;
    closeModal();
    await Gen.loadSchema();
    refresh();
  }

  document.addEventListener("keydown", e => { if (e.key === "Escape" && document.querySelector(".gx-modal-overlay")) closeModal(); });
  return { handles: isExt, enter, leave, renderForm, renderResult, openModels, saveCurrent, applyBatchSpec,
    _state: X, _api: api, _batchSpec: batchSpec, _applyPrompt: applyPrompt };
})();
window.GenExt = GenExt;
