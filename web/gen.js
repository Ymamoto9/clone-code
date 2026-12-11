/* Clone Code — режим «Генерация» (картинки · правка фото · коллаж · видео).
   Дружелюбный «конструктор» поверх ComfyUI: вместо нод — блоки с вопросами и подсказками,
   пошаговое обучение (🎓) и галерея работ. Без агента и без больших языковых моделей. */
const Gen = (() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const HINTS_KEY = "klod_gen_hints";
  const GALLERY_KEY = "klod_gen_gallery_hidden";
  const ADULT_KEY = "klod_adult";
  const ADULT_OK = "klod_adult_confirmed";
  const MAX_PHOTOS = 8;

  const TABS = [
    { id: "t2i", ico: "✨", label: "Картинка по описанию" },
    { id: "edit", ico: "🖼", label: "Править фото" },
    { id: "collage", ico: "📇", label: "Коллаж" },
    { id: "video", ico: "🎬", label: "Видео" },
    { id: "templates", ico: "📚", label: "Шаблоны" },
  ];
  const SCHEMAS = {
    t2i: [["🧠", "Модель", "gb-engine"], ["📝", "Описание", "gb-prompt"], ["📐", "Размер и варианты", "gb-size"], ["🎲", "Случайность", "gb-size"], ["🖼", "Картинка", "gen-result"]],
    edit: [["🖼", "Фото", "gb-photos"], ["✨", "Быстрые улучшения", "gb-quick"], ["🎛", "Цвет вручную", "gb-colorlab"], ["✏️", "Что изменить", "gb-ai"], ["🧠", "Модель", "gb-engine"], ["🖼", "Результат", "gen-result"]],
    collage: [["🖼", "Фото", "gb-photos"], ["🔤", "Надписи", "gb-texts"], ["🧩", "Макет", "gb-layout"], ["🎨", "Стиль", "gb-style"], ["🖨", "Формат", "gb-format"], ["🖼", "Коллаж", "gen-result"]],
    video: [["🖼", "Стартовый кадр", "gb-photos"], ["🏃", "Движение", "gb-motion"], ["⚙️", "Настройки", "gb-size"], ["🎬", "Видео", "gen-result"]],
    batch: [["📂", "Файлы", "gx-batch-source"], ["📝", "Общий промпт", "gx-batch-prompt"], ["🧠", "Модель", "gx-batch-model"], ["🌙", "Ночная очередь", "gx-batch-run"]],
    templates: [["📚", "ComfyUI", "gx-comfy-templates"], ["📝", "Мои промпты", "gx-my-templates"]],
  };

  const S = {
    tab: "t2i", engine: "ideogram", ratio: "2:3", mp: null, count: 1, seed: "",
    prompt: "", negative: "", magic: false, magicEdit: false, steps: "", cfg: "", keep: 15, denoise: 0.6,
    photos: [], colorOpen: false, editMask: null, maskUsed: false, maskTool: "brush", maskSize: 48, localHeal: false,
    collage: { layout: "auto", style: "watercolor", title: "", subtitle: "", format: "a4l", font: "segoe", bg_prompt: "" },
    color: { auto: false, exposure: 0, contrast: 0, saturation: 0, warmth: 0, tint: 0, highlights: 0, shadows: 0, whites: 0, blacks: 0, clarity: 0, dehaze: 0, sharpen: 0, vignette: 0, skin: false, bw: false },
    transform: { rotate: 0, flipx: false, flipy: false, crop: 0 },
    schema: null, st: { running: false, starting: false }, job: null, view: null, activeFile: 0, gallery: [],
    hints: localStorage.getItem(HINTS_KEY) !== "0", tutor: null, lastSpec: null, compare: true, formError: "",
    adult: (localStorage.getItem(ADULT_KEY) === "1" || localStorage.getItem("klod_gen_adult") === "1") &&
      (localStorage.getItem(ADULT_OK) === "1" || localStorage.getItem("klod_gen_adult_confirmed") === "1"),
    galleryHidden: localStorage.getItem(GALLERY_KEY) === "1",
  };
  let statusTimer = null, jobTimer = null, prevTimer = null, fileInputSeq = 0;

  /* ---------- мелочи ---------- */
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "html") e.innerHTML = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const k of kids.flat(9)) { if (k === null || k === undefined || k === false) continue; e.append(k.nodeType ? k : document.createTextNode(String(k))); }
    return e;
  }
  const fmtT = sec => { sec = Math.max(0, Math.round(sec || 0)); const m = Math.floor(sec / 60), s = sec % 60; return m ? `${m} м ${s} с` : `${s} с`; };
  const isVideo = p => /\.(mp4|webm|mov)$/i.test(p || "");
  const isImg = p => /\.(png|jpe?g|webp|gif)$/i.test(p || "");
  async function api(path, body) {
    const r = await fetch("/api/gen/" + path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined);
    const text = await r.text();
    let d;
    try { d = JSON.parse(text); } catch (e) { throw new Error(`Clone Code вернул некорректный ответ (HTTP ${r.status}).`); }
    if (!r.ok) throw new Error(d.msg || `HTTP ${r.status}`);
    return d;
  }
  const eng = () => (S.schema && S.schema.engines.find(e => e.id === S.engine)) || null;
  const enginesFor = cap => (S.schema ? S.schema.engines : []).filter(e => (e.caps || []).includes(cap) && (cap !== "t2i" || !!e.adult === S.adult));

  /* ---------- тексты подсказок ---------- */
  const PLACEHOLDER_T2I = "Опиши картинку: кто или что? что делает? где? какой свет и настроение? · Например: «Девочка 5 лет качается на качелях в парке, смеётся, золотой закат, тёплый свет, зелень размыта на фоне»";
  const HINT_T2I = `<span class="ok">✅ Стоит писать:</span> конкретику — возраст, одежда, место, свет («закат», «снег»), ракурс («крупный план», «сверху»), стиль («фото», «акварель»). <span class="no">⛔ Не стоит:</span> «красиво», «в высоком качестве», «шедевр» — модель это не учитывает; отрицания («без людей») понимает плохо — пиши, что <b>должно быть</b>. 💬 Можно по-русски или по-английски.`;
  const PLACEHOLDER_T2I_ADULT = "18+ · Например: «Красивая обнажённая вымышленная женщина 28 лет славянской внешности, художественная фотография, мягкий студийный свет, естественная анатомия»";
  const PLACEHOLDER_T2I_ANIME = "Коротко, можно тегами через запятую: 1girl, smile, swing, park, sunset, wind, long hair · или обычным текстом: «девушка качается на качелях в парке на закате, развеваются волосы»";
  const PLACEHOLDER_T2I_ANIME_ADULT = "18+ · adult anime woman, 27 years old, nude, artistic studio portrait, natural anatomy, mature fictional character";
  const HINT_T2I_ANIME = `<span class="ok">✅ Стоит:</span> короткие теги через запятую или простой текст; укажи стиль («anime illustration», «watercolor»). <span class="no">⛔ Не стоит:</span> длинные предложения и requests на «качество» — у аниме-моделей качество уже зашито, а длинный текст размывает смысл.`;
  const PLACEHOLDER_EDIT = "Опиши ОДНО изменение · Например: «Сделай профессиональную ретушь: убери блеск с лица и мелкие прыщики, выровняй тон кожи, чуть подними уголки глаз. Лицо, причёску и позу оставь без изменений»";
  const HINT_EDIT = `<span class="ok">✅ Стоит:</span> одно изменение за раз; сказать, что должно остаться («лицо и позу не менять»); называть конкретные цвета и предметы («зелёный шерстяной плащ», а не «другая одежда»). <span class="no">⛔ Не стоит:</span> описывать всю картинку заново, просить 3–4 правки сразу, писать «сделай красивее» — уточни, что именно.`;
  const PLACEHOLDER_RESTYLE = "Каким сделать рисунок: например «в стиле аниме-иллюстрации, яркие чистые цвета» или «как детская книга, акварель»";
  const HINT_RESTYLE = `<span class="ok">✅ Стоит:</span> название стиля и пару слов о цвете. <span class="no">⛔ Не стоит:</span> перечислять предметы картинки — модель перерисует то, что уже есть на фото, под новым стилем.`;
  const PLACEHOLDER_MOTION = "Что движется? Одним предложением: «девочка плавно качается вперёд и назад, волосы развеваются, камера неподвижна»";
  const PLACEHOLDER_MOTION_ADULT = "18+ · Только для взрослых вымышленных персонажей или фото с согласия: «шёлковая ткань и волосы слегка движутся, камера медленно приближается»";
  const PLACEHOLDER_EDIT_ADULT = "18+ · Только своё фото или с согласия взрослого человека: «Измени одежду на элегантное шёлковое бельё, сохрани лицо, позу, освещение и естественную анатомию»";
  const HINT_MOTION = `<span class="ok">✅ Стоит:</span> коротко, только движение; слова «медленно, плавно, ровный темп» помогают; про камеру — «неподвижна» или «медленно приближается». <span class="no">⛔ Не стоит:</span> длинное описание сцены, несколько движений сразу, «быстро» и резкие движения — получится шум и дрожь.`;
  const EXAMPLES_T2I = {
    photo: [
      ["Девочка на качелях", "Реалистичное фото: девочка 5 лет в лёгком летнем сарафане качается на деревянных качелях в парке, искренне смеётся, волосы и платье развеваются на ветру, золотой час, солнце за спиной даёт тёплый контровой свет, зелень в мягком боке, снято на зеркальную камеру 85 мм, малая глубина резкости"],
      ["Утро на кухне", "Уютное домашнее фото: кухонный стол у окна утром, чашка кофе с паром, круассан на тарелке, мягкий рассеянный свет, тёплые тона"],
      ["Кот на подоконнике", "Рыжий кот спит на подоконнике среди комнатных цветов, за окном летний дождь, мягкий серый свет, крупный план, фотореализм"],
      ["Постер с надписью", "Постер: сверху по центру крупная надпись «С ДНЁМ РОЖДЕНИЯ, МАМА!», вокруг воздушные шары и конфетти, розово-золотая гамма, праздничный фон"],
    ],
    anime: [
      ["Девушка на качелях", "1girl, smile, sitting on a swing in a park at sunset, wind, long flowing hair, white dress, warm light, depth of field, masterpiece, best quality"],
      ["Чтение у окна", "Уютная иллюстрация в стиле аниме: девушка с рыжими волосами читает книгу на подоконнике, за окном дождь, тёплый свет лампы"],
    ],
  };
  const EDIT_PRESETS_ADULT = [
    ["🔞 Шёлковое бельё", "Только для моего фото или фото взрослого человека с его согласия: измени одежду на элегантное шёлковое бельё. Сохрани лицо, позу, освещение, естественную анатомию и фон."],
    ["🔞 Будуарный свет", "Для фото взрослого человека с согласия: сделай мягкий будуарный свет, тёплые отражения, естественную кожу. Не меняй одежду, лицо, позу и анатомию."],
  ];
  const MODEL_WORK = {
    title: "Рыжий кот на подоконнике · Ideogram 4.6",
    image: "/demo/ideogram-cat.jpg",
    spec: { kind: "t2i", engine: "ideogram", prompt: "Реалистичное фото: рыжий кот сидит на подоконнике среди комнатных цветов в горшках, за окном летний дождь и зелень, мягкий рассеянный свет, крупный план, малая глубина резкости, снято на зеркальную камеру 85 мм", negative: "", ratio: "1:1", mp: 0.8, count: 1, seed: 20261211, steps: 12, cfg: null, magic: false },
  };
  const EDIT_PRESETS = [
    ["😄 Ретушь портрета", "Профессиональная ретушь портрета: убери жирный блеск с лица и мелкие несовершенства кожи, выровняй тон кожи, слегка осветли глаза и зубы, сохрани натуральную текстуру кожи. Лицо, причёску, позу, одежду и кадрирование не меняй."],
    ["🏞 Заменить фон", "Замени фон на [размытый осенний парк в золотую пору]. Человека, свет на лице и кадрирование оставь без изменений."],
    ["🧹 Убрать лишний предмет", "Убери со снимка [лишнего прохожего справа] и дорисуй на его месте фон. Всё остальное оставь как было."],
    ["🌇 Тёплый закат", "Сделай свет тёплым, как на закате: золотистые блики на волосах и коже, мягкие длинные тени. Позу и выражение лица оставь теми же."],
    ["🖤 Чёрно-белое кино", "Преобразуй в художественную чёрно-белую фотографию с мягким контрастом, как киноплёнка. Лицо и композицию оставь без изменений."],
    ["👗 Поменять одежду", "Поменяй одежду на [красное вечернее платье]. Лицо, причёску и позу оставь без изменений."],
  ];

  /* ---------- вход/выход из режима ---------- */
  async function enter() {
    if (!S.schema) await loadSchema();
    renderTabs(); renderForm(); renderResult(); renderTutor(); renderComfy();
    if (!statusTimer) statusTimer = setInterval(pollStatus, 2500);
    await pollStatus(true);
    loadGallery();
    if (window.GenExt) GenExt.enter();
    document.addEventListener("paste", onPaste);
  }
  function leave() {
    clearInterval(statusTimer); statusTimer = null;
    closeComfyLog();
    if (window.GenExt) GenExt.leave();
    document.removeEventListener("paste", onPaste);
  }
  async function loadSchema() {
    try { S.schema = await api("schema"); } catch (e) { S.schema = null; }
    if (S.schema && !S.schema.engines.find(e => e.id === S.engine)) S.engine = S.schema.engines[0].id;
    ensureEngine();
  }
  function ensureEngine() {
    if (!S.schema || S.tab !== "t2i") return;
    const list = enginesFor("t2i");
    if (!list.some(e => e.id === S.engine)) S.engine = ((list.find(e => e.available) || list[0]) || {}).id || S.engine;
  }
  function setAdult(on) {
    on = !!on;
    if (on && localStorage.getItem(ADULT_OK) !== "1") {
      const ok = confirm("Режим 18+ предназначен только для совершеннолетних. Недопустимы изображения несовершеннолетних и реальных людей без их согласия. Включить каталог для взрослых?");
      if (!ok) return false;
      localStorage.setItem(ADULT_OK, "1");
    }
    S.adult = on;
    localStorage.setItem(ADULT_KEY, on ? "1" : "0");
    if (window.GenExt && GenExt._state) {
      Object.assign(GenExt._state, { mineLoaded: false, mine: [], readyData: null, cvModels: null, cvWorks: null, cvModel: null, cvVersion: 0 });
    }
    if (S.view && !!((S.view.spec || {}).adult) !== S.adult) S.view = null;
    ensureEngine();
    renderTabs(); renderForm(); renderResult(); renderGallery();
    return true;
  }
  async function pollStatus(first) {
    let st;
    try { st = await api("status"); } catch (e) { return; }
    S.st = st || {};
    renderComfy();
    if (first && st && st.active && st.active.kind !== "batch" && !S.job) { S.job = st.active; startJobPoll(); renderResult(); updateActions(); }
  }

  function renderTabs() {
    const box = $("gen-tabs"); box.innerHTML = "";
    for (const t of TABS) box.append(h("button", { class: "gen-tab" + (S.tab === t.id ? " on" : ""), onclick: () => switchTab(t.id) }, t.ico + " " + t.label));
    const adult = $("gen-adult-global");
    if (adult) {
      adult.innerHTML = "";
      adult.append(h("label", { class: "check gx-adult-toggle", title: "Единый режим для моделей, примеров, правки, видео, пакетов и шаблонов" },
        h("input", { type: "checkbox", ...(S.adult ? { checked: "1" } : {}), onchange: e => setAdult(e.target.checked) }),
        h("span", null, "18+ во всех режимах")));
      adult.classList.toggle("on", S.adult);
    }
  }
  function switchTab(tab) {
    if (S.job && (S.job.state === "queued" || S.job.state === "running")) { S.formError = "Дождись окончания генерации или нажми «■ Стоп» справа."; renderForm(); return; }
    S.tab = tab;
    if (window.GenExt && GenExt._state) GenExt._state.batchOpen = false;
    S.job = null; S.view = null; S.activeFile = 0; S.formError = ""; S.photos = [];
    S.editMask = null; S.maskUsed = false; S.localHeal = false;
    // модель прошлой вкладки может не подходить (напр. «wan» из видео) — берём подходящую по умолчанию
    const cap = tab === "t2i" ? "t2i" : (tab === "edit" ? "edit" : null);
    if (cap && S.schema && !enginesFor(cap).some(e => e.id === S.engine)) S.engine = (enginesFor(cap)[0] || {}).id || S.engine;
    renderTabs(); renderForm(); renderResult(); renderGallery();
    if (S.tutor && S.tutor.lesson != null) { const L = LESSONS[S.tutor.lesson]; if (L && L.tab !== tab) { S.tutor = { lesson: null, step: 0 }; renderTutor(); } }
  }

  function renderComfy() {
    const p = $("gen-comfy"); if (!p) return;
    const st = S.st || {};
    p.classList.remove("ok", "busy", "err");
    if (st.running) { p.classList.add("ok"); p.textContent = "● ComfyUI готов"; p.title = "Движок генерации запущен. Клик — открыть или перезапустить"; }
    else if (st.starting) { p.classList.add("busy"); p.textContent = "⚙️ Запускаю ComfyUI…"; p.title = "Обычно 20–40 секунд"; }
    else { p.textContent = "○ ComfyUI выключен"; p.title = "Запустится сам при первой генерации. Клик — запустить сейчас"; }
    if (st.mem_free_gb != null && st.mem_free_gb < 6) p.title += `\n⚠️ Свободно ОЗУ: ${st.mem_free_gb} ГБ — закрой лишние программы, иначе генерация будет медленной`;
  }

  /* ---------- конструктор ---------- */
  function renderForm() {
    const f = $("gen-form"); f.innerHTML = "";
    if (S.formError) f.append(h("div", { class: "form-error" }, S.formError));
    const strip = h("div", { class: "schema" }, h("span", null, "Схема сборки:"));
    (SCHEMAS[S.tab] || []).forEach(([ico, label, id], i) => {
      if (i) strip.append(h("i", null, "→"));
      strip.append(h("b", { title: "Клик — перейти к блоку", onclick: () => focusBlock(id) }, ico + " " + label));
    });
    strip.append(h("button", { class: "sch-toggle", title: "Показать/скрыть подсказки под полями", onclick: () => { S.hints = !S.hints; localStorage.setItem(HINTS_KEY, S.hints ? "1" : "0"); renderForm(); } }, S.hints ? "Скрыть подсказки" : "Показать подсказки"));
    f.append(strip);
    if (!S.schema) { f.append(h("div", { class: "note" }, "Не удалось получить список моделей — ComfyUI и config.json на месте? Обнови окно (F5).")); return; }
    if (window.GenExt && GenExt.handles(S.tab)) { GenExt.renderForm(f); reapplyFocus(); return; }
    let n = 0;
    const next = () => ++n;
    if (S.tab === "t2i") formT2i(f, next);
    else if (S.tab === "edit") formEdit(f, next);
    else if (S.tab === "collage") formCollage(f, next);
    else formVideo(f, next);
    if (window.GenExt && GenExt.batchButton) f.append(GenExt.batchButton(S.tab));
    reapplyFocus();
  }
  /* форма перерисовалась (напр. после загрузки фото) — вернуть подсветку блока урока без прокрутки */
  function reapplyFocus() {
    if (!S.tutor || S.tutor.lesson == null) return;
    const L = LESSONS[S.tutor.lesson];
    const st = L && L.steps[S.tutor.step];
    if (!st || !st.focus) return;
    const e = $(st.focus);
    if (e) e.classList.add("tut-focus");
  }
  function focusBlock(id) {
    const e = $(id); if (!e) return;
    e.scrollIntoView({ behavior: "smooth", block: "center" });
    e.classList.add("tut-focus"); setTimeout(() => { if (!S.tutor) e.classList.remove("tut-focus"); }, 1200);
  }

  function block(id, num, ico, title, why, bodyEl, hintHtml) {
    const b = h("div", { class: "gb", id },
      h("div", { class: "gb-head" }, h("span", { class: "gb-num" }, String(num)), h("span", { class: "gb-title" }, ico + " " + title), why ? h("span", { class: "gb-why" }, why) : null),
      h("div", { class: "gb-body" }, bodyEl));
    if (S.hints && hintHtml) b.append(h("div", { class: "gb-hint", html: hintHtml }));
    return b;
  }
  function detailsBlock(title, bodyEl, hintHtml) {
    const d = h("details", { class: "gb gb-more-settings" }, h("summary", null, "▸ " + title), h("div", { class: "gb-body" }, bodyEl));
    if (S.hints && hintHtml) d.append(h("div", { class: "gb-hint", html: hintHtml }));
    d.addEventListener("toggle", () => { d.querySelector("summary").textContent = (d.open ? "▾ " : "▸ ") + title; });
    return d;
  }
  const hint = (ok, no) => `<span class="ok">✅ Стоит:</span> ${ok} <span class="no">⛔ Не стоит:</span> ${no}`;

  function textArea(get, set, placeholder, sm) {
    const ta = h("textarea", { class: "gt" + (sm ? " sm" : ""), placeholder, spellcheck: "false", rows: sm ? 1 : 4 });
    ta.value = get() || "";
    ta.addEventListener("input", () => set(ta.value));
    return ta;
  }

  /* ---- блок: модель ---- */
  function blockEngine(num, cap, opts) {
    opts = opts || {};
    const list = enginesFor(cap);
    const body = h("div", { class: "eng-list" });
    for (const e of list) {
      const card = h("button", { class: "eng" + (S.engine === e.id ? " on" : "") + (e.available ? "" : " off"), type: "button",
        title: e.available ? e.best : "Не хватает файлов: " + (e.missing || []).join(", "),
        onclick: e.available ? () => { S.engine = e.id; S.mp = null; renderForm(); } : null },
        h("span", { class: "e-style" }, e.style || ""),
        h("b", null, e.name),
        h("small", null, opts.short ? e.speed : (e.desc || "")),
        opts.short ? h("small", { class: "e-best" }, e.best || "") : h("small", { class: "e-speed" }, "⏱ " + e.speed));
      body.append(card);
    }
    if (!list.length) body.append(h("div", { class: "note gx-adult-empty" }, S.adult ? "Пока нет установленных 18+ моделей. Открой каталог Civitai ниже." : "Нет моделей для этой операции."));
    body.append(h("button", { class: "btn-sm gx-add-model", type: "button",
      onclick: () => window.GenExt && (S.adult && cap === "t2i" ? GenExt.openCivitai("models") : GenExt.openModels(cap)) },
      S.adult && cap === "t2i" ? "＋ Каталог Civitai 18+" : "＋ Добавить модель"));
    if (cap === "t2i" && !S.adult) body.append(h("button", { class: "model-work", type: "button", title: "Подставить модель, промпт, зерно и настройки этой реальной работы", onclick: () => applySpec(MODEL_WORK.spec) },
      h("img", { src: MODEL_WORK.image, alt: MODEL_WORK.title }),
      h("span", null, h("b", null, "Работа модели — можно повторить"), h("small", null, MODEL_WORK.title), h("em", null, "↻ Повторить с теми же настройками"))));
    if (opts.extra) body.append(opts.extra);
    return block("gb-engine", num, "🧠", opts.title || "Модель (кто рисует)", "какого «художника» нанять",
      body, opts.hint || `Модель — это <b>обученная нейросеть</b>: каждая умеет свой стиль. «Фото» рисует реалистично и понимает русский, «Аниме» — рисованные иллюстрации. Нажми на карточку, чтобы выбрать. <span class="no">Не стоит</span> выбирать аниме-модель для фотографии — получится мультяшно.`);
  }
  function engineSingle(num, id, title, why) {
    const e = S.schema.engines.find(x => x.id === id);
    const body = h("div", null,
      e.available
        ? h("div", { class: "eng-single" }, h("b", null, "🎬 " + e.name + " — "), e.desc, " ⏱ ", e.speed)
        : h("div", { class: "eng-single", style: "border-color:var(--danger)" }, h("b", null, e.name + " не готова: "), "нет файлов ", (e.missing || []).join(", "), ". Положи их в ComfyUI\\models."),
      h("button", { class: "btn-sm gx-add-model", type: "button", onclick: () => window.GenExt && GenExt.openModels("video") }, "＋ Добавить модель"));
    return block("gb-engine", num, "🧠", title || "Модель (кто делает)", why, body,
      "Для видео нужна отдельная модель — <b>Wan 2.2</b>. Она берёт кадр и «дорисовывает» движение по описанию. На этом ПК ролик занимает около 40–45 минут.");
  }

  /* ---- блок: фотографии ---- */
  function uploadFiles(files, multi, max) {
    const list = Array.from(files || []).filter(f => /^image\//.test(f.type) || /\.(png|jpe?g|webp)$/i.test(f.name));
    if (!list.length) { S.formError = "Это не фото — нужен JPG, PNG или WEBP."; renderForm(); return; }
    const room = multi ? Math.max(0, (max || MAX_PHOTOS) - S.photos.length) : (S.photos.length ? 0 : 1);
    const take = list.slice(0, Math.max(1, room));
    if (!room) { S.formError = multi ? `Максимум ${max || MAX_PHOTOS} фото.` : "Сначала убери текущее фото (✕ на нём)."; renderForm(); return; }
    S.formError = "";
    const drops = document.querySelectorAll("#gen-form .drop"); drops.forEach(d => { d.classList.add("busy"); d.textContent = "Загружаю…"; });
    (async () => {
      for (const f of take) {
        const fd = new FormData(); fd.append("file", f);
        try {
          const r = await fetch("/api/gen/upload", { method: "POST", body: fd });
          const d = await r.json();
          if (d.ok) {
            S.photos.push({ path: d.path, url: d.url, name: d.name, w: d.w, h: d.h });
            if (S.tab === "edit") { S.editMask = null; S.maskUsed = false; S.localHeal = false; }
          } else S.formError = d.msg || "не загрузилось";
        } catch (e) { S.formError = "Ошибка загрузки: " + e.message; }
      }
      renderForm();
    })();
  }
  function onPaste(e) {
    if (!document.body.classList.contains("gen-mode") || !["edit", "collage", "video"].includes(S.tab)) return;
    const items = Array.from((e.clipboardData || {}).items || []);
    const img = items.find(i => i.type.startsWith("image/"));
    if (!img) return;
    const f = img.getAsFile(); if (!f) return;
    e.preventDefault();
    uploadFiles([f], S.tab === "collage", MAX_PHOTOS);
  }
  function thumb(p, i, onRemove) {
    const t = h("div", { class: "thumb", title: p.name }, h("img", { src: p.url, alt: "" }), h("span", { class: "n" }, String(i + 1)));
    const x = h("button", { class: "x", title: "Убрать", onclick: e => { e.stopPropagation(); onRemove(i); } }, "✕");
    t.append(x);
    return t;
  }
  function dropZone(multi, max) {
    const input = h("input", { type: "file", class: "hidden", accept: "image/png,image/jpeg,image/webp", multiple: multi ? "1" : null });
    const drop = h("div", { class: "drop", tabindex: "0", role: "button" },
      h("span", { class: "big" }, "🖼"),
      multi ? "Перетащи фото сюда или нажми — можно несколько сразу" : "Перетащи фото сюда или нажми, чтобы выбрать файл",
      h("br"), h("span", { class: "note" }, "JPG, PNG, WEBP · с телефона — JPG · можно вставить из буфера (Ctrl+V)"));
    drop.onclick = () => input.click();
    drop.onkeydown = e => { if (e.key === "Enter") input.click(); };
    input.onchange = () => { uploadFiles(input.files, multi, max); input.value = ""; };
    drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); uploadFiles(e.dataTransfer.files, multi, max); };
    return { drop, input };
  }
  function maskEditor(p) {
    const tools = h("div", { class: "chips edit-mask-tools" });
    const toolButtons = [];
    for (const [id, label] of [["brush", "🪄 Волшебная кисть"], ["rect", "▧ Рабочая область"], ["erase", "⌫ Ластик"]]) {
      const b = h("button", { class: "chip" + (S.maskTool === id ? " on" : ""), type: "button", title: id === "rect" ? "Выдели прямоугольник — нейросеть изменит только его" : "Закрась место изменения; ластик убирает выделение" }, label);
      b.onclick = () => { S.maskTool = id; toolButtons.forEach(x => x.classList.toggle("on", x === b)); };
      toolButtons.push(b); tools.append(b);
    }
    const image = h("img", { class: "edit-mask-image", src: p.url, alt: "Исходное фото", draggable: "false" });
    const canvas = h("canvas", { class: "edit-mask-canvas", title: "Рисуй по фото: красное — область изменения" });
    const stage = h("div", { class: "edit-mask-stage" }, image, canvas);
    const size = h("output", null, String(S.maskSize));
    const range = h("input", { type: "range", min: "8", max: "180", value: String(S.maskSize), oninput: () => { S.maskSize = Number(range.value); size.textContent = range.value; } });
    const ctx = canvas.getContext("2d", { willReadFrequently: false });
    const snapshot = document.createElement("canvas");
    let drawing = null;
    function prepare() {
      const w = p.w || image.naturalWidth, ht = p.h || image.naturalHeight;
      if (!w || !ht || canvas.width === w && canvas.height === ht) return;
      canvas.width = w; canvas.height = ht;
      ctx.clearRect(0, 0, w, ht);
      if (S.editMask) {
        const old = new Image();
        old.onload = () => ctx.drawImage(old, 0, 0, w, ht);
        old.src = S.editMask;
      }
    }
    image.addEventListener("load", prepare);
    setTimeout(prepare, 0);
    const point = e => {
      const r = canvas.getBoundingClientRect();
      return { x: (e.clientX - r.left) * canvas.width / r.width, y: (e.clientY - r.top) * canvas.height / r.height };
    };
    function line(a, b) {
      const scale = canvas.width / Math.max(1, canvas.getBoundingClientRect().width);
      ctx.strokeStyle = S.maskTool === "erase" ? "rgba(0,0,0,1)" : "#ff3838";
      ctx.fillStyle = ctx.strokeStyle; ctx.lineWidth = S.maskSize * scale; ctx.lineCap = "round"; ctx.lineJoin = "round";
      ctx.globalCompositeOperation = S.maskTool === "erase" ? "destination-out" : "source-over";
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      ctx.beginPath(); ctx.arc(b.x, b.y, ctx.lineWidth / 2, 0, Math.PI * 2); ctx.fill();
      ctx.globalCompositeOperation = "source-over";
    }
    canvas.addEventListener("pointerdown", e => {
      if (e.button !== 0) return;
      prepare(); e.preventDefault(); canvas.setPointerCapture(e.pointerId);
      const pt = point(e); drawing = { start: pt, last: pt };
      if (S.maskTool === "rect") {
        snapshot.width = canvas.width; snapshot.height = canvas.height;
        snapshot.getContext("2d").drawImage(canvas, 0, 0);
      } else line(pt, pt);
    });
    canvas.addEventListener("pointermove", e => {
      if (!drawing) return;
      const pt = point(e);
      if (S.maskTool === "rect") {
        ctx.drawImage(snapshot, 0, 0); ctx.fillStyle = "#ff3838";
        ctx.fillRect(Math.min(drawing.start.x, pt.x), Math.min(drawing.start.y, pt.y), Math.abs(pt.x - drawing.start.x), Math.abs(pt.y - drawing.start.y));
      } else line(drawing.last, pt);
      drawing.last = pt;
    });
    const status = h("div", { class: "note" }, S.maskUsed ? "Маска готова: изменится только красная область, края будут мягко смешаны с оригиналом." : "Красным отметь место правки. Без маски работает обычное бережное редактирование всего фото.");
    function finish() {
      if (!drawing) return;
      drawing = null; S.editMask = canvas.toDataURL("image/png"); S.maskUsed = true;
      status.textContent = "Маска готова: изменится только красная область, края будут мягко смешаны с оригиналом.";
    }
    canvas.addEventListener("pointerup", finish);
    canvas.addEventListener("pointercancel", finish);
    return h("div", { class: "edit-mask-editor" },
      h("div", { class: "edit-source-title" }, h("b", null, "Исходное фото"), h("span", null, p.w && p.h ? `${p.w}×${p.h} · клик по кнопке ниже для деталей` : "большой предпросмотр")),
      tools,
      h("div", { class: "row edit-mask-size" }, h("label", null, "Размер кисти"), range, size,
        h("button", { class: "btn-sm", type: "button", onclick: () => { ctx.clearRect(0, 0, canvas.width, canvas.height); S.editMask = null; S.maskUsed = false; S.localHeal = false; status.textContent = "Красным отметь место правки. Без маски работает обычное бережное редактирование всего фото."; } }, "Очистить маску")),
      stage,
      h("div", { class: "row edit-preview-actions" },
        h("button", { class: "btn-sm", type: "button", onclick: () => openImageViewer(p.url, p.name) }, "🔍 Рассмотреть исходник"),
        h("button", { class: "btn-sm", type: "button", onclick: () => { S.photos = []; S.editMask = null; S.maskUsed = false; S.localHeal = false; renderForm(); } }, "✕ Другое фото"),
        h("button", { class: "btn-sm", type: "button", title: "Локальное восстановление текстуры по соседним участкам, без нейросети", onclick: () => { S.localHeal = true; S.prompt = "Удали закрашенный объект или дефект и естественно восстанови фон по соседним участкам. Сохрани освещение, текстуру, границы объектов и всё за пределами маски."; S.denoise = 0.7; renderForm(); focusBlock("gb-ai"); } }, "🪄 Убрать объект кистью")),
      status);
  }
  function blockPhotos(num, opts) {
    const { drop, input } = dropZone(opts.multi, opts.max);
    const thumbs = h("div", { class: "thumbs" });
    S.photos.forEach((p, i) => thumbs.append(thumb(p, i, idx => {
      S.photos.splice(idx, 1);
      if (S.tab === "edit") { S.editMask = null; S.maskUsed = false; S.localHeal = false; }
      if (opts.onRemove) opts.onRemove();
      renderForm();
    })));
    const showDrop = opts.multi ? S.photos.length < (opts.max || MAX_PHOTOS) : !S.photos.length;
    const body = h("div", null, showDrop ? drop : null,
      opts.editPreview && S.photos.length ? maskEditor(S.photos[0]) : (S.photos.length ? thumbs : null), input);
    return block("gb-photos", num, "🖼", opts.title || "Фотографии", opts.why || "исходный материал", body, opts.hint);
  }

  /* ---- блок: размер / варианты / зерно ---- */
  function blockSize(num, opts) {
    opts = opts || {};
    const e = eng() || { default_mp: 1, max_mp: 1 };
    const body = h("div", { class: "gb-body" });
    if (opts.ratio !== false) {
      const chips = h("div", { class: "chips" });
      for (const r of S.schema.ratios) {
        const bw = 22, bh = Math.max(8, Math.round(22 * r.h / r.w));
        const box = h("span", { class: "ratio-box", style: `width:${bw}px;height:${bh}px` });
        chips.append(h("button", { class: "chip ratio-chip" + (S.ratio === r.id ? " on" : ""), type: "button", title: "Подходит: " + r.best,
          onclick: () => { S.ratio = r.id; renderForm(); } }, box, h("span", null, r.id + " " + r.name), h("small", null, r.best)));
      }
      body.append(h("div", null, h("div", { class: "fld-label" }, h("b", null, "Пропорции"), " — во что превратится картинка"), chips));
    }
    const row = h("div", { class: "row" });
    if (opts.mp !== false) {
      const mpVal = S.mp == null ? (e.default_mp || 1) : S.mp;
      const sel = h("select", { class: "gsel", title: "Больше мегапикселей — детальнее, но дольше (и может не влезть в видеокарту)" });
      const optsMp = [];
      optsMp.push([e.default_mp || 1, `Обычное — ${e.default_mp || 1} Мп (быстро)`]);
      if (e.max_mp && e.max_mp !== e.default_mp) optsMp.push([e.max_mp, `Для печати — ${e.max_mp} Мп (медленнее)`]);
      for (const [v, l] of optsMp) { const o = h("option", { value: String(v) }, l); if (Math.abs(v - mpVal) < 0.01) o.selected = true; sel.append(o); }
      sel.onchange = () => { S.mp = parseFloat(sel.value); };
      row.append(h("label", null, "Детализация:"), sel);
    }
    if (opts.count !== false) {
      const st = h("span", null, String(S.count));
      const stepper = h("span", { class: "stepper" },
        h("button", { type: "button", title: "Меньше вариантов", onclick: () => { S.count = Math.max(1, S.count - 1); st.textContent = S.count; } }, "−"), st,
        h("button", { type: "button", title: "Больше вариантов", onclick: () => { S.count = Math.min(4, S.count + 1); st.textContent = S.count; } }, "+"));
      row.append(h("label", null, "Вариантов:"), stepper);
    }
    const seed = h("input", { class: "gt sm", style: "width:9rem", placeholder: "случайный", inputmode: "numeric", title: "Зерно: одинаковое зерно + одинаковый текст = одинаковая картинка. Оставь пустым для случайного." });
    seed.value = S.seed;
    seed.addEventListener("input", () => { S.seed = seed.value.trim(); });
    row.append(h("label", { title: "Случайное зерно — «отправная точка» шума" }, "🎲 Зерно:"), seed, h("button", { class: "btn-sm", type: "button", title: "Случайное зерно (очистить поле)", onclick: () => { S.seed = ""; seed.value = ""; } }, "🎲"));
    if (row.childNodes.length) body.append(row);
    return block("gb-size", num, opts.ico || "📐", opts.title || "Размер, варианты и случайность", opts.why || "формат и сколько штук", body,
      opts.hint || `<b>Пропорции</b> — как кадр у фотографии: портрет для телефона, широкий для заставки. <b>Варианты</b> — нейросеть каждый раз рисует по-разному, из 2–4 проще выбрать лучшее. <b>Зерно</b> — «кубик»: одинаковые настройки и зерно дают одну и ту же картинку, пустое поле = каждый раз новая. <span class="no">Не стоит</span> ставить максимум мегапикселей «на всякий случай» — это медленнее, а на 8-ГБ видеокарте может не хватить памяти.`);
  }

  function blockNegative(num) {
    const e = eng() || {};
    const supported = !!e.negative;
    const area = textArea(() => supported ? (S.negative || e.default_negative || "") : "", v => { S.negative = v; },
      supported ? "Напр.: watermark, text, blurry, bad hands" : "У выбранной модели негативного промпта нет", false);
    area.disabled = !supported;
    return block("gb-negative", num, "🚫", "Негативный промпт", supported ? "что не должно попасть в результат" : "выбранная модель его не использует", area,
      supported ? "Отдельно перечисли дефекты и лишние детали через запятую. Поле можно оставить пустым." : "Ideogram, FLUX и Wan не принимают негативный промпт в текущем конвейере. Выбери Qwen или SDXL-модель, если он нужен.");
  }
  function promptTools() {
    return h("div", { class: "row gx-prompt-tools" }, h("button", { class: "btn-sm", type: "button",
      onclick: () => window.GenExt && GenExt.saveCurrent(spec()) }, "☆ Сохранить промпт как шаблон"));
  }

  /* ---- блок: ещё настройки ---- */
  function blockAdvanced(extra) {
    const e = eng() || {};
    const body = h("div", { class: "gb-body" });
    const row = h("div", { class: "row" });
    if (e.steps) {
      const st = h("input", { class: "gt sm", style: "width:6rem", placeholder: String(e.steps), inputmode: "numeric", title: "Шагов рисования. Больше — чуть тщательнее и дольше. По умолчанию " + e.steps });
      st.value = S.steps; st.addEventListener("input", () => { S.steps = st.value.trim(); });
      row.append(h("label", { title: "Сколько «проходов» делает модель от шума к картинке" }, "Шаги:"), st);
    }
    if (e.cfg) {
      const cf = h("input", { class: "gt sm", style: "width:6rem", placeholder: String(e.cfg), inputmode: "decimal", title: "Наск строго модель следует тексту. По умолчанию " + e.cfg });
      cf.value = S.cfg; cf.addEventListener("input", () => { S.cfg = cf.value.trim(); });
      row.append(h("label", { title: "Внимание к описанию: выше = точнее, но грубее картинка" }, "Точность (CFG):"), cf);
    }
    if (row.childNodes.length) body.append(row);
    if (e.magic) body.append(h("label", { class: "check" }, h("input", { type: "checkbox", ...(S.tab === "edit" ? S.magicEdit : S.magic) ? { checked: "1" } : {},
      onchange: ev => { if (S.tab === "edit") S.magicEdit = ev.target.checked; else S.magic = ev.target.checked; } }),
      h("span", null, "🎯 Нейросеть продумает описание за тебя", h("small", null, "Качественнее и точнее, но на этом ПК долго: +2–10 минут. Для первых опытов оставь выключенным."))));
    if (extra) body.append(extra);
    return detailsBlock("Ещё настройки (для продвинутых)", body,
      `Эти настройки уже подобраны за тебя. Сюда стоит заглядывать, когда хочется тонко повлиять на результат или проверить, как параметр меняет картинку.`);
  }

  function actionsBlock(label, hintHtml) {
    const running = S.job && (S.job.state === "queued" || S.job.state === "running");
    const go = h("button", { class: "btn-gen", type: "button", disabled: running ? "1" : null, onclick: () => run() }, running ? "⏳ Идёт генерация…" : label);
    const tut = h("button", { class: "btn-tutor" + (S.tutor ? " on" : ""), type: "button", title: "Пошаговое обучение: соберём готовую конструкцию вместе",
      onclick: () => { S.tutor = S.tutor ? null : { lesson: null, step: 0 }; renderTutor(); renderForm(); } }, S.tutor ? "✕ Выйти из обучения" : "🎓 Обучение");
    return h("div", { class: "gen-actions" }, tut, go, running ? h("button", { class: "btn-tutor btn-stop-gen", type: "button", onclick: stopJob }, "■ Стоп") : null);
  }
  function updateActions() {
    // кнопки перерисовываются с формой; при смене состояния задачи — точечно
    const box = document.querySelector("#gen-form .gen-actions"); if (!box) return;
    const running = S.job && (S.job.state === "queued" || S.job.state === "running");
    const go = box.querySelector(".btn-gen");
    if (go) { go.disabled = !!running; }
    const stop = box.querySelector(".btn-stop-gen");
    if (running && !stop) box.append(h("button", { class: "btn-tutor btn-stop-gen", type: "button", onclick: stopJob }, "■ Стоп"));
    if (!running && stop) stop.remove();
  }

  /* ---- вкладка: картинка по описанию ---- */
  function formT2i(f, next) {
    f.append(blockEngine(next(), "t2i"));
    const e = eng() || {};
    const anime = e.family === "sdxl";
    const placeholder = S.adult ? (anime ? PLACEHOLDER_T2I_ANIME_ADULT : PLACEHOLDER_T2I_ADULT) : (anime ? PLACEHOLDER_T2I_ANIME : PLACEHOLDER_T2I);
    const area = textArea(() => S.prompt, v => { S.prompt = v; }, placeholder);
    f.append(block("gb-prompt", next(), "📝", "Что нарисовать", "главный текст — описание", h("div", null, area, promptTools()), anime ? HINT_T2I_ANIME : HINT_T2I));
    f.append(blockNegative(next()));
    f.append(blockSize(next()));
    f.append(blockAdvanced());
    f.append(actionsBlock("✨ Сгенерировать"));
    if (e.prompt_tip) f.append(h("div", { class: "note", style: "max-width:46rem;margin:0 auto 12px" }, "💡 " + e.name + ": " + e.prompt_tip));
  }

  /* ---- вкладка: править фото ---- */
  function formEdit(f, next) {
    f.append(blockPhotos(next(), { multi: false, editPreview: true, title: "Фото и область обработки", why: "большой исходник и маска",
      hint: `Один снимок за раз. Лучше всего подходят фото <b>с хорошим светом</b> и лицом крупно. Для печати хватит качества камеры телефона; очень большие файлы программа сама уменьшит до ~1,3 Мп — иначе видеокарте не хватит памяти. <span class="no">Не стоит</span> брать размытый снимок — ретушь не вернёт резкость.` }));
    // быстрые улучшения
    const quick = h("div", { class: "chips" });
    for (const p of S.schema.color_presets) {
      if (!p.id) continue;
      quick.append(h("button", { class: "chip" + (isPreset(p) ? " on" : ""), type: "button", title: "Без нейросети, 2 секунды", onclick: () => runColorPreset(p) }, p.name));
    }
    const lab = h("div", null, h("div", { class: "fld-label", style: "margin-bottom:6px" }, h("b", null, "Лаборатория цвета"), " — настрой сама:"));
    for (const fld of S.schema.color_fields) {
      if (fld.id === "auto") continue;
      if (fld.type === "bool") {
        lab.append(h("label", { class: "check" }, h("input", { type: "checkbox", ...(S.color[fld.id] ? { checked: "1" } : {}), onchange: ev => { S.color[fld.id] = ev.target.checked; } }), h("span", null, fld.name, h("small", null, fld.hint))));
      } else {
        const out = h("output", null, String(S.color[fld.id] || 0));
        const rng = h("input", { type: "range", min: fld.type === "range0" ? "0" : "-100", max: "100", step: "1", value: String(S.color[fld.id] || 0),
          oninput: () => { S.color[fld.id] = parseInt(rng.value, 10); out.textContent = rng.value; } });
        lab.append(h("div", { class: "slider-row", title: fld.hint }, h("label", null, fld.name), rng, out));
      }
    }
    lab.append(h("div", { class: "row", style: "margin-top:8px" },
      h("button", { class: "btn-sm", type: "button", onclick: () => runColor() }, "🎛 Применить обработку"),
      h("button", { class: "btn-sm", type: "button", onclick: () => { S.color = { auto: false, exposure: 0, contrast: 0, saturation: 0, warmth: 0, tint: 0, highlights: 0, shadows: 0, whites: 0, blacks: 0, clarity: 0, dehaze: 0, sharpen: 0, vignette: 0, skin: false, bw: false }; renderForm(); } }, "Сбросить")));
    const quickBody = h("div", null,
      h("div", null, h("div", { class: "fld-label", style: "margin-bottom:6px" }, h("b", null, "Быстрые фильтры"), " — как в телефоне, но честные:"),
        quick,
        h("div", { class: "row", style: "margin-top:8px" }, h("button", { class: "btn-sm", type: "button", onclick: () => { S.colorOpen = !S.colorOpen; renderForm(); } }, S.colorOpen ? "▾ Скрыть лабораторию цвета" : "▸ Настроить вручную (лаборатория цвета)"))),
      S.colorOpen ? lab : null);
    f.append(block("gb-quick", next(), "✨", "Быстрые улучшения — без нейросети", "2 секунды, как фильтр", quickBody,
      `Это <b>обычная обработка</b> (баланс белого, свет, контраст, резкость) — её делает программа, мгновенно. Результат справа появится с переключателем «до/после». <span class="no">Не стоит</span> ждать от неё ретуши кожи или смены фона — это блок ниже.`));
    const crop = h("select", { class: "gsel" });
    for (const [v, label] of [[0, "Без обрезки"], [5, "Обрезать 5%"], [10, "Обрезать 10%"], [20, "Обрезать 20%"], [30, "Обрезать 30%"]]) {
      const o = h("option", { value: v }, label); if (v === S.transform.crop) o.selected = true; crop.append(o);
    }
    crop.onchange = () => { S.transform.crop = Number(crop.value); };
    const geometry = h("div", { class: "gx-stack" }, h("div", { class: "chips" },
      h("button", { class: "chip", type: "button", onclick: () => runTransform({ rotate: -90, crop: 0 }) }, "↺ 90°"),
      h("button", { class: "chip", type: "button", onclick: () => runTransform({ rotate: 90, crop: 0 }) }, "↻ 90°"),
      h("button", { class: "chip", type: "button", onclick: () => runTransform({ rotate: 180, crop: 0 }) }, "↕ 180°"),
      h("button", { class: "chip", type: "button", onclick: () => runTransform({ rotate: 0, flipx: !S.transform.flipx, crop: 0 }) }, "↔ Отразить"),
      h("button", { class: "chip", type: "button", onclick: () => runTransform({ rotate: 0, flipy: !S.transform.flipy, crop: 0 }) }, "↕ Отразить")),
      h("div", { class: "row" }, crop,
        h("button", { class: "btn-sm", type: "button", onclick: () => runTransform() }, "✂ Применить кадрирование"),
        h("button", { class: "btn-sm", type: "button", onclick: () => { S.transform = { rotate: 0, flipx: false, flipy: false, crop: 0 }; renderForm(); } }, "Сбросить")));
    f.append(detailsBlock("Кадр: поворот, отражение, центральная обрезка", geometry,
      "Каждая операция создаёт новый файл и показывает «до/после». Исходник не перезаписывается. Обрезка симметричная по центру."));
    // нейросеть
    const isSdxl = (eng() || {}).family === "sdxl";
    const area = textArea(() => S.prompt, v => { S.prompt = v; S.localHeal = false; }, S.adult ? PLACEHOLDER_EDIT_ADULT : (isSdxl ? PLACEHOLDER_RESTYLE : PLACEHOLDER_EDIT));
    const recipes = h("div", { class: "chips gx-edit-recipes" });
    for (const [name, prompt] of (S.adult ? EDIT_PRESETS_ADULT : EDIT_PRESETS)) {
      recipes.append(h("button", { class: "chip", type: "button", onclick: () => { S.prompt = prompt; S.localHeal = false; renderForm(); } }, name));
    }
    f.append(block("gb-ai", next(), "✏️", isSdxl ? "В каком стиле перерисовать" : "Что изменить (нейросеть)", "готовый рецепт или одно изменение своими словами", h("div", null, recipes, area, promptTools()), isSdxl ? HINT_RESTYLE : HINT_EDIT));
    f.append(blockNegative(next()));
    f.append(blockEngine(next(), "edit", { title: "Чем обрабатывать", short: true }));
    let extra = null;
    if (!isSdxl) {
      const out = h("output", null, String(S.keep));
      const rng = h("input", { type: "range", min: "5", max: "30", step: "1", value: String(S.keep), oninput: () => { S.keep = parseInt(rng.value, 10); out.textContent = rng.value; } });
      extra = h("div", { class: "slider-row", title: "Пиксели, которые изменились слабее порога, возвращаются из исходного фото" },
        h("label", null, "Как строго сохранять остальное"), rng, out);
    } else {
      const out = h("output", null, String(Math.round(S.denoise * 100)) + "%");
      const rng = h("input", { type: "range", min: "20", max: "90", step: "5", value: String(Math.round(S.denoise * 100)), oninput: () => { S.denoise = parseInt(rng.value, 10) / 100; out.textContent = rng.value + "%"; } });
      extra = h("div", { class: "slider-row", title: "Насколько сильно отходить от исходного фото" }, h("label", null, "Сила перерисовки"), rng, out);
    }
    f.append(blockAdvanced(extra));
    f.append(actionsBlock(S.localHeal ? "🪄 Убрать выделенное без нейросети" : (isSdxl ? "🎨 Перерисовать" : "✏️ Поправить фото")));
  }
  const isPreset = p => Object.keys(p.adj).every(k => (S.color[k] || 0) === (p.adj[k] || 0)) && Object.keys(S.color).every(k => (p.adj[k] || 0) === (S.color[k] || 0));

  /* ---- вкладка: коллаж ---- */
  function formCollage(f, next) {
    f.append(blockPhotos(next(), { multi: true, max: MAX_PHOTOS, title: "Фотографии", why: "что разложим на странице",
      hint: `До ${MAX_PHOTOS} снимков. <b>Порядок</b> = порядок на странице (первый — главный в макете «Один герой»). Лучше смотрятся светлые фото с лицом крупно; можно вставить скриншоты из телефона. <span class="no">Не стоит</span> класть сканы документов и фото с датами по углам — стиль будет пёстрым.` }));
    const title = h("input", { class: "gt sm", placeholder: "Крупная строка: имя ребёнка или «Выпускной 2026»" }); title.value = S.collage.title;
    title.addEventListener("input", () => { S.collage.title = title.value; });
    const sub = h("input", { class: "gt sm", placeholder: "Мелкая строка: группа, садик, год — напр. «группа «Ромашка» · 2026»" }); sub.value = S.collage.subtitle;
    sub.addEventListener("input", () => { S.collage.subtitle = sub.value; });
    f.append(block("gb-texts", next(), "🔤", "Надписи", "печатает программа, не нейросеть", h("div", null, title, sub),
      `Надписи печатает <b>программа</b> (как в текстовом редакторе) — буквы всегда точные, без «нейросетевых» ошибок. Двух строк достаточно: имя и повод. <span class="no">Не стоит</span> писать много текста — на странице останется меньше места для фото.`));
    const lay = h("div", { class: "chips" });
    for (const l of S.schema.layouts) lay.append(h("button", { class: "chip" + (S.collage.layout === l.id ? " on" : ""), type: "button", onclick: () => { S.collage.layout = l.id; renderForm(); } }, l.name));
    f.append(block("gb-layout", next(), "🧩", "Макет", "как разложить фото", lay,
      `<b>Макет</b> — раскладка кадров на странице. «Автоматически» подберёт сетку по числу снимков; «Полароиды вразброс» — с наклоном, по-домашнему; «Один герой» — первое фото крупное, остальные мелкими.`));
    const styles = h("div", { class: "style-list" });
    const styleMeta = { watercolor: ["#fff6ec", "#fbd9c9"], gold: ["#22325e", "#0d1529"], mint: ["#f0faf5", "#cfeee0"], rose: ["#fff1f6", "#ffd3e3"] };
    for (const st of S.schema.styles) {
      const sw = st.id === "ai" ? h("div", { class: "sw ai" }, "🎨") : h("div", { class: "sw", style: `background:linear-gradient(${styleMeta[st.id][0]},${styleMeta[st.id][1]})` });
      styles.append(h("button", { class: "style-card" + (S.collage.style === st.id ? " on" : ""), type: "button", onclick: () => { S.collage.style = st.id; renderForm(); } }, sw, st.name));
    }
    let bgField = null;
    if (S.collage.style === "ai") {
      bgField = textArea(() => S.collage.bg_prompt, v => { S.collage.bg_prompt = v; }, "Что нарисовать на фоне: напр. «нежный акварельный фон с воздушными шарами и звёздами, много пустого места, без текста»", true);
    }
    f.append(block("gb-style", next(), "🎨", "Стиль страницы", "фон и украшения", h("div", null, styles, bgField),
      `Готовые стили — мгновенно. <b>«Нарисует нейросеть»</b> — Ideogram нарисует уникальный фон под твоё описание (1–2 минуты), а фото и надписи лягут сверху. <span class="no">Не стоит</span> просить у нейросети текст или рамки для фото — раскладкой занимается программа.`));
    const fmt = h("select", { class: "gsel", onchange: () => { S.collage.format = fmt.value; } });
    for (const p of S.schema.pages) fmt.append(h("option", { value: p.id, ...(S.collage.format === p.id ? { selected: "1" } : {}) }, p.name));
    const font = h("select", { class: "gsel", onchange: () => { S.collage.font = font.value; } });
    for (const p of S.schema.fonts) font.append(h("option", { value: p.id, ...(S.collage.font === p.id ? { selected: "1" } : {}) }, p.name));
    f.append(block("gb-format", next(), "🖨", "Формат страницы и шрифт", "для печати или экрана", h("div", { class: "row" }, h("label", null, "Формат:"), fmt, h("label", null, "Шрифт:"), font),
      `Для печати в фотолаборатории выбирай <b>A4</b> — файл сохранится в 200 dpi, как страница альбома. Квадрат — для соцсетей, широкий — для экрана телевизора на празднике.`));
    f.append(actionsBlock("📎 Собрать коллаж"));
  }

  /* ---- вкладка: видео ---- */
  function formVideo(f, next) {
    f.append(engineSingle(next(), "wan", "Модель видео (кто оживляет)"));
    f.append(blockPhotos(next(), { multi: false, title: "Стартовый кадр", why: "первый кадр ролика",
      hint: `Видео «вырастает» из одной картинки — поза на ней должна быть <b>серединой движения</b> (например, качель уже летит). Подойдёт фото или сгенерированная картинка (кнопка «🎬 Оживить» под результатом). Кадр обрежется под формат ролика 560×720 без искажений. <span class="no">Не стоит</span> брать кадр с несколькими людьми в активном движении — движение «поплывёт».` }));
    const area = textArea(() => S.prompt, v => { S.prompt = v; }, S.adult ? PLACEHOLDER_MOTION_ADULT : PLACEHOLDER_MOTION);
    f.append(block("gb-motion", next(), "🏃", "Что движется", "только движение, коротко", h("div", null, area, promptTools()), HINT_MOTION));
    f.append(blockSize(next(), { ratio: false, mp: false, count: false, title: "Случайность", why: "зерно — «кубик» ролика", ico: "⚙️", hint: "Ролик всегда 3 секунды, 16 кадров в секунду — длиннее на этой видеокарте получается шум. Зерно оставь пустым: одинаковый кадр + текст + зерно = одинаковый ролик." }));
    f.append(h("div", { class: "note warn-note", style: "max-width:46rem;margin:0 auto 12px" }, "⏱ Ролик считается около 40–45 минут. Компьютер в это время можно не трогать: вкладку «Генерация» можно закрыть — задача дойдёт до конца, результат появится в «Моих работах»."));
    f.append(actionsBlock("🎬 Сделать видео"));
  }

  /* ---------- запуск ---------- */
  function spec() {
    const base = { kind: S.tab, engine: S.engine, prompt: S.prompt.trim(), seed: S.seed ? Number(S.seed) : null, photos: S.photos.map(p => p.path), adult: S.adult };
    const e = eng() || {};
    if (S.tab === "t2i") Object.assign(base, { ratio: S.ratio, mp: S.mp == null ? (e.default_mp || 1) : S.mp, count: S.count, negative: S.negative, magic: S.magic, steps: S.steps || null, cfg: S.cfg || null });
    if (S.tab === "edit") Object.assign(base, { magic: S.magicEdit, keep: S.keep, denoise: S.denoise, negative: S.negative, steps: S.steps || null,
      mask: S.maskUsed && S.editMask ? S.editMask : null, localHeal: S.localHeal });
    if (S.tab === "collage") { base.prompt = ""; base.collage = Object.assign({}, S.collage); }   // заголовок коллажа — в collage.title
    if (S.tab === "video") base.engine = "wan";
    return base;
  }
  async function run(specObj) {
    if (S.job && (S.job.state === "queued" || S.job.state === "running")) return null;
    let sp = specObj || spec();
    let r;
    try { r = await api("run", sp); }
    catch (e) { S.formError = e.message || "не запустилось"; renderForm(); return null; }
    if (!r.ok) { S.formError = r.msg || "не запустилось"; renderForm(); if (S.tutor) renderTutor(); return null; }
    S.formError = ""; S.lastSpec = sp; S.view = null; S.activeFile = 0; S.compare = true;
    S.job = { id: r.id, kind: sp.kind, title: sp.prompt || (sp.collage || {}).title || "", state: "queued", text: "Ставлю в очередь…", files: [], notes: [], step: 0, max: 0, total: 1, current: 1 };
    startJobPoll(); renderResult(); renderForm();
    return r.id;
  }
  function runColorPreset(p) {
    if (!S.photos.length) { S.formError = "Сначала добавь фото в блоке «Фото для обработки»."; renderForm(); focusBlock("gb-photos"); return; }
    S.color = Object.assign({}, p.adj);
    return run({ kind: "color", prompt: p.name.replace(/^\S+\s/, ""), photos: S.photos.map(x => x.path), color: Object.assign({}, p.adj), adult: S.adult });
  }
  function runColor() {
    if (!S.photos.length) { S.formError = "Сначала добавь фото."; renderForm(); focusBlock("gb-photos"); return; }
    return run({ kind: "color", prompt: "Обработка вручную", photos: S.photos.map(x => x.path), color: Object.assign({}, S.color), adult: S.adult });
  }
  function runTransform(change) {
    if (!S.photos.length) { S.formError = "Сначала добавь фото."; renderForm(); focusBlock("gb-photos"); return; }
    Object.assign(S.transform, change || {});
    return run({ kind: "color", prompt: "Кадр и геометрия", photos: S.photos.map(x => x.path), color: {}, transform: Object.assign({}, S.transform), adult: S.adult });
  }
  async function stopJob() {
    if (!S.job) return;
    try { await api("stop", { id: S.job.id }); } catch (e) {}
  }
  function startJobPoll() {
    clearInterval(jobTimer); clearInterval(prevTimer);
    jobTimer = setInterval(pollJob, 900);
    prevTimer = setInterval(pollPreview, 1200);
    pollJob();
  }
  function endJobPoll() { clearInterval(jobTimer); clearInterval(prevTimer); jobTimer = prevTimer = null; }
  async function pollJob() {
    if (!S.job) return endJobPoll();
    let j;
    try { j = await api("job?id=" + encodeURIComponent(S.job.id)); } catch (e) { return; }
    if (!j || !j.id) return endJobPoll();
    const wasActive = ["queued", "running"].includes(S.job.state);
    S.job = j;
    renderJobUpdate();
    if (wasActive && !["queued", "running"].includes(j.state)) {
      endJobPoll();
      renderResult(); loadGallery(); renderForm();
      if (S.tutor) renderTutor();
    }
  }
  async function pollPreview() {
    const img = document.querySelector("#gen-result img.wip");
    if (!img || !S.job || !S.job.preview) return;
    img.src = `/api/gen/preview?id=${encodeURIComponent(S.job.id)}&t=${S.job.preview_t || Date.now()}`;
  }

  /* ---------- встроенный просмотрщик с масштабом ---------- */
  let imageViewer = null;
  function closeImageViewer() {
    if (imageViewer) { imageViewer.remove(); imageViewer = null; }
  }
  function openImageViewer(url, title) {
    closeImageViewer();
    const img = h("img", { class: "gen-zoom-image", src: url, alt: title || "Изображение", draggable: "false" });
    const scroll = h("div", { class: "gen-zoom-scroll" }, h("div", { class: "gen-zoom-stage" }, img));
    const label = h("span", { class: "gen-zoom-value" }, "100%");
    let zoom = 1, fitted = true;
    const apply = () => {
      if (!img.naturalWidth) return;
      img.style.width = Math.max(1, Math.round(img.naturalWidth * zoom)) + "px";
      img.style.height = Math.max(1, Math.round(img.naturalHeight * zoom)) + "px";
      label.textContent = Math.round(zoom * 100) + "%";
    };
    const fit = () => {
      if (!img.naturalWidth) return;
      zoom = Math.min(1, (scroll.clientWidth - 28) / img.naturalWidth, (scroll.clientHeight - 28) / img.naturalHeight);
      zoom = Math.max(0.02, zoom); fitted = true; apply();
      scroll.scrollLeft = (scroll.scrollWidth - scroll.clientWidth) / 2;
      scroll.scrollTop = (scroll.scrollHeight - scroll.clientHeight) / 2;
    };
    const setZoom = (next, cx, cy) => {
      next = Math.max(0.05, Math.min(8, next));
      const old = zoom, x = cx == null ? scroll.clientWidth / 2 : cx, y = cy == null ? scroll.clientHeight / 2 : cy;
      const px = scroll.scrollLeft + x, py = scroll.scrollTop + y;
      zoom = next; fitted = false; apply();
      scroll.scrollLeft = px * zoom / old - x; scroll.scrollTop = py * zoom / old - y;
    };
    const close = h("button", { class: "r-btn", type: "button", onclick: closeImageViewer }, "✕ Закрыть (Esc)");
    const bar = h("div", { class: "gen-zoom-toolbar" },
      h("b", null, title || "Просмотр"), h("span", { class: "spacer" }),
      h("button", { class: "r-btn", type: "button", onclick: () => setZoom(zoom / 1.25) }, "−"), label,
      h("button", { class: "r-btn", type: "button", onclick: () => setZoom(zoom * 1.25) }, "+"),
      h("button", { class: "r-btn", type: "button", onclick: fit }, "По размеру окна"),
      h("button", { class: "r-btn", type: "button", onclick: () => setZoom(1) }, "1:1"), close);
    imageViewer = h("div", { class: "gen-zoom-overlay", role: "dialog", "aria-label": "Просмотр изображения",
      onclick: e => { if (e.target === imageViewer) closeImageViewer(); } }, h("section", { class: "gen-zoom-window" }, bar, scroll));
    document.body.append(imageViewer);
    img.addEventListener("load", fit);
    if (img.complete) setTimeout(fit, 0);
    scroll.addEventListener("wheel", e => {
      if (!img.naturalWidth) return;
      e.preventDefault(); const r = scroll.getBoundingClientRect();
      setZoom(zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15), e.clientX - r.left, e.clientY - r.top);
    }, { passive: false });
    let pan = null;
    scroll.addEventListener("pointerdown", e => {
      if (e.button !== 0) return;
      pan = { x: e.clientX, y: e.clientY, left: scroll.scrollLeft, top: scroll.scrollTop };
      scroll.setPointerCapture(e.pointerId); scroll.classList.add("panning");
    });
    scroll.addEventListener("pointermove", e => {
      if (!pan) return;
      scroll.scrollLeft = pan.left - (e.clientX - pan.x); scroll.scrollTop = pan.top - (e.clientY - pan.y);
    });
    const stopPan = () => { pan = null; scroll.classList.remove("panning"); };
    scroll.addEventListener("pointerup", stopPan); scroll.addEventListener("pointercancel", stopPan);
  }

  /* ---------- результат ---------- */
  function renderResult() {
    const R = $("gen-result"); if (!R) return;
    if (window.GenExt && GenExt.handles(S.tab) && !S.view) { GenExt.renderResult(R); return; }
    const body = h("div", { class: "r-body" }), foot = h("div", { class: "r-foot" });
    R.innerHTML = ""; R.append(body, foot);
    const j = S.job;
    if (j && ["queued", "running"].includes(j.state)) return renderJob(body, foot);
    if (j && j.state === "error") return renderError(body, foot, j);
    if (j && j.state === "stopped") return renderStopped(body, foot, j);
    if (j && j.state === "done" && j.files && j.files.length) return renderDone(body, foot, j.files, j.title, j, 0);
    if (S.view) return renderDone(body, foot, S.view.files.map(f => ({ path: f.path, url: f.url, name: (f.path || "").split(/[\\/]/).pop() })), S.view.title, null, 0, S.view);
    body.append(h("div", { class: "r-empty" }, h("span", { class: "big" }, "🖼"), h("b", null, "Здесь появится результат"), h("br"),
      "Заполни блоки слева сверху вниз и нажми кнопку запуска. Если непонятно, с чего начать — жми ", h("b", null, "🎓 Обучение"), ": соберём первую конструкцию вместе."));
    foot.append(h("div", { class: "r-status" }, h("span", { class: "dot", style: "background:var(--muted-2);animation:none" }), h("span", { class: "t" }, "Готова к работе")));
  }
  function renderJob(body, foot) {
    const j = S.job;
    const hasPrev = !!j.preview;
    const img = h("img", { class: "r-img wip", alt: "" });
    if (hasPrev) img.src = `/api/gen/preview?id=${encodeURIComponent(j.id)}&t=${j.preview_t || Date.now()}`;
    const pict = (j.kind === "video")
      ? h("div", { class: "r-empty" }, h("span", { class: "big" }, "🎬"), h("b", null, "Рендерю видео…"), h("br"), "Обычно 40–45 минут. Можно закрыть вкладку — задача дойдёт до конца.")
      : (hasPrev ? img : h("div", { class: "r-empty" }, h("span", { class: "big" }, j.step ? "🎨" : "⚙️"), h("b", null, j.text || "Работаю…"), h("br"), "Сначала грузится модель — до 3 минут, потом пойдут шаги рисования."));
    body.append(pict);
    const dot = h("span", { class: "dot" });
    const st = h("div", { class: "r-status" }, dot, h("span", { class: "t" }, j.text || "Работаю…"), h("span", { class: "r-sub" }, ""));
    const bar = h("div", { class: "r-bar indet" }, h("div"));
    foot.append(st, bar, h("div", { class: "r-btns" }, h("button", { class: "r-btn stop", type: "button", onclick: stopJob }, "■ Стоп")));
    renderJobUpdate();
  }
  function renderJobUpdate() {
    const j = S.job; if (!j) return;
    const foot = document.querySelector("#gen-result .r-foot"); if (!foot) return;
    const st = foot.querySelector(".r-status"), bar = foot.querySelector(".r-bar"), btns = foot.querySelector(".r-btns");
    if (!st) return;
    const active = ["queued", "running"].includes(j.state);
    if (!active) return;                           // перерисует renderResult
    const t = st.querySelector(".t"); if (t) t.textContent = j.text || "Работаю…";
    const sub = st.querySelector(".r-sub");
    const parts = [];
    if (j.total > 1) parts.push(`вариант ${j.current} из ${j.total}`);
    parts.push(fmtT(j.elapsed));
    if (j.eta != null && j.step > 0) parts.push("осталось ≈ " + fmtT(j.eta));
    if (sub) sub.textContent = parts.join(" · ");
    if (bar) {
      if (j.max > 0 && j.step > 0) { bar.classList.remove("indet"); bar.querySelector("div").style.width = Math.round(j.step / j.max * 100) + "%"; }
      else { bar.classList.add("indet"); }
    }
    // превью появляется, когда модель начала рисовать
    const cur = document.querySelector("#gen-result img.wip");
    if (j.preview && !cur && j.kind !== "video") {
      const empty = document.querySelector("#gen-result .r-body .r-empty");
      if (empty) { const img = h("img", { class: "r-img wip", alt: "" }); img.src = `/api/gen/preview?id=${encodeURIComponent(j.id)}&t=${j.preview_t}`; empty.replaceWith(img); }
    }
    if (btns && !btns.querySelector(".stop")) btns.append(h("button", { class: "r-btn stop", type: "button", onclick: stopJob }, "■ Стоп"));
  }
  function renderError(body, foot, j) {
    body.append(h("div", { class: "r-empty" }, h("span", { class: "big" }, "⚠️"), h("b", null, "Не получилось"), h("br"), "Такое бывает: чаще всего не хватило памяти или файл модели не найден."));
    foot.append(h("div", { class: "r-status err" }, h("span", { class: "dot" }), h("span", { class: "t" }, "Ошибка")), h("div", { class: "r-err" }, j.error || "неизвестная ошибка"),
      h("div", { class: "r-btns" }, S.lastSpec ? h("button", { class: "r-btn", type: "button", onclick: () => { S.job = null; run(Object.assign({}, S.lastSpec)); } }, "↻ Повторить") : null,
        h("button", { class: "r-btn", type: "button", onclick: () => { S.job = null; renderResult(); } }, "Ок")));
  }
  function renderStopped(body, foot, j) {
    body.append(h("div", { class: "r-empty" }, h("span", { class: "big" }, "■"), h("b", null, "Остановлено")));
    foot.append(h("div", { class: "r-status stop" }, h("span", { class: "dot" }), h("span", { class: "t" }, "Генерация остановлена")),
      h("div", { class: "r-btns" }, S.lastSpec ? h("button", { class: "r-btn", type: "button", onclick: () => { S.job = null; run(Object.assign({}, S.lastSpec)); } }, "↻ Запустить снова") : null,
        h("button", { class: "r-btn", type: "button", onclick: () => { S.job = null; renderResult(); } }, "Ок")));
  }
  function stepBack(j, view) {
    let before = j && j.before;
    if (!before && view && view.spec && view.spec.photos && view.spec.photos.length) {
      const p = view.spec.photos[0];
      before = { path: p, url: "/file?p=" + encodeURIComponent(p), name: String(p).split(/[\\/]/).pop() };
    }
    if (!before) return;
    S.photos = [{ path: before.path, url: before.url, name: before.name || String(before.path).split(/[\\/]/).pop() }];
    S.job = null; S.view = null; S.compare = true; S.activeFile = 0; S.editMask = null; S.maskUsed = false; S.localHeal = false;
    S.tab = "edit"; S.formError = ""; renderTabs(); renderForm(); renderResult();
  }
  function renderDone(body, foot, files, title, j, idx, view) {
    idx = Math.min(idx || 0, files.length - 1);
    const f = files[idx];
    S.activeFile = idx;
    body.innerHTML = ""; foot.innerHTML = "";
    let media;
    const before = j && j.before && isImg(f.path) && isImg(j.before.path) && ["edit", "color"].includes(j.kind);
    if (isVideo(f.path)) {
      media = h("video", { class: "r-video", src: f.url, controls: "1", loop: "1", autoplay: "1" });
    } else if (before && S.compare) {
      const after = h("div", { class: "after" }, h("img", { src: f.url, alt: "" }));
      const rng = h("input", { type: "range", min: "0", max: "100", value: "100", title: "Потяните, чтобы сравнить" });
      const line = h("div", { class: "line", style: "right:0" });
      const upd = () => { const v = parseInt(rng.value, 10); after.style.clipPath = `inset(0 ${100 - v}% 0 0)`; line.style.left = v + "%"; line.style.right = "auto"; };
      rng.addEventListener("input", upd); setTimeout(upd, 30);
      media = h("div", { class: "cmp" }, h("img", { src: j.before.url, alt: "до" }), after, rng, h("span", { class: "lbl b" }, "ДО"), h("span", { class: "lbl a" }, "ПОСЛЕ"), line);
    } else {
      media = h("img", { class: "r-img", src: f.url, alt: "", title: "Клик — приблизить внутри приложения", onclick: () => openImageViewer(f.url, f.name) });
    }
    body.append(media);
    const kindName = { t2i: "Картинка", edit: "Правка", color: "Обработка", collage: "Коллаж", video: "Видео" }[(j && j.kind) || (view && view.kind) || "t2i"] || "Готово";
    const sub = [];
    if (j && j.elapsed) sub.push(fmtT(j.elapsed));
    if (files.length > 1) sub.push(`${idx + 1} из ${files.length}`);
    foot.append(h("div", { class: "r-status ok" }, h("span", { class: "dot" }), h("span", { class: "t" }, (kindName === "Готово" ? "Готово" : kindName + " готова") + (title ? " · " + title.slice(0, 70) : "")), h("span", { class: "r-sub" }, sub.join(" · "))));
    if (files.length > 1) {
      const strip = h("div", { class: "r-variants" });
      files.forEach((ff, i) => { const im = isVideo(ff.path) ? h("video", { src: ff.url, muted: "1" }) : h("img", { src: ff.url }); if (i === idx) im.classList.add("on"); im.title = "Показать"; im.onclick = () => renderDone(body, foot, files, title, j, i, view); strip.append(im); });
      foot.append(strip);
    }
    const btns = h("div", { class: "r-btns" });
    if (before || view && ["edit", "color"].includes(view.kind)) btns.append(h("button", { class: "r-btn", type: "button", title: "Вернуться к исходнику этого шага; готовый файл останется на диске", onclick: () => stepBack(j, view) }, "↩ Шаг назад"));
    if (isImg(f.path)) btns.append(h("button", { class: "r-btn", type: "button", onclick: () => openImageViewer(f.url, f.name) }, "🔍 Приблизить"));
    if (before) btns.append(h("button", { class: "r-btn", type: "button", onclick: () => { S.compare = !S.compare; renderDone(body, foot, files, title, j, idx, view); } }, S.compare ? "Только результат" : "Сравнить до/после"));
    btns.append(h("a", { class: "r-btn", href: "/api/gen/download?p=" + encodeURIComponent(f.path), style: "text-decoration:none" }, "⬇ Скачать"));
    btns.append(h("button", { class: "r-btn", type: "button", title: "Открыть папку с работами", onclick: async () => { try { const d = await api("open", { path: f.path }); if (!d.ok) alert(d.msg || "Папку открыть не удалось"); } catch (e) { alert(e.message); } } }, "📁 Папка"));
    if (isImg(f.path)) {
      btns.append(h("button", { class: "r-btn", type: "button", title: "Взять этот файл как исходник для правки", onclick: () => sendTo("edit", f) }, "✏️ Править дальше"));
      btns.append(h("button", { class: "r-btn", type: "button", title: "Оживить этот кадр (видео Wan 2.2, ~40 мин)", onclick: () => sendTo("video", f) }, "🎬 Оживить"));
      btns.append(h("button", { class: "r-btn", type: "button", title: "Использовать в коллаже", onclick: () => sendTo("collage", f) }, "📇 В коллаж"));
    }
    if (S.lastSpec && j) btns.append(h("button", { class: "r-btn", type: "button", title: "Те же настройки, новая случайность", onclick: () => { S.job = null; run(Object.assign({}, S.lastSpec, { seed: null })); } }, "🎲 Ещё варианты"));
    if (view && view.spec) btns.append(h("button", { class: "r-btn", type: "button", title: "Вернуть настройки этой работы в конструктор", onclick: () => applySpec(view.spec) }, "↻ Повторить с этими настройками"));
    if (view) btns.append(h("button", { class: "r-btn", type: "button", title: "Удалить файл с диска", onclick: async () => { if (!confirm("Удалить эту работу с компьютера?")) return; await api("delete", { paths: view.files.map(x => x.path) }); S.view = null; loadGallery(); renderResult(); } }, "🗑 Удалить"));
    foot.append(btns);
    const savedSpec = (view && view.spec) || (j && j.spec);
    if (savedSpec) {
      const prompt = savedSpec.prompt || (savedSpec.batch && savedSpec.batch.prompt) || (savedSpec.collage && savedSpec.collage.bg_prompt) || "";
      const negative = savedSpec.negative || (savedSpec.batch && savedSpec.batch.negative) || "";
      const model = savedSpec.engine || (savedSpec.batch && savedSpec.batch.engine) || "";
      const modelName = model === "wan" ? "Wan 2.2" : ((S.schema && S.schema.engines.find(e => e.id === model) || {}).name || model);
      const info = h("details", { class: "r-prompt" }, h("summary", null, "📝 Промпт и настройки этой работы"));
      if (prompt) info.append(h("div", { class: "r-prompt-text" }, prompt));
      if (negative) info.append(h("div", { class: "r-prompt-neg" }, h("b", null, "Негативный промпт: "), negative));
      const facts = [];
      if (modelName) facts.push("Модель: " + modelName);
      if (savedSpec.seed != null) facts.push("Зерно: " + savedSpec.seed);
      if (savedSpec.ratio) facts.push("Пропорции: " + savedSpec.ratio);
      if (savedSpec.steps) facts.push("Шаги: " + savedSpec.steps);
      if (facts.length) info.append(h("div", { class: "r-prompt-meta" }, facts.join(" · ")));
      foot.append(info);
    }
    if (j && j.notes && j.notes.length) foot.append(h("div", { class: "r-notes" }, "ℹ️ " + j.notes.join(" ")));
    if (j && j.caption) foot.append(h("div", { class: "r-caption", title: "Нейросеть переписала описание в свой внутренний формат" }, "📝 " + j.caption.slice(0, 600)));
  }
  function sendTo(tab, f) {
    if (window.GenExt && GenExt._state) GenExt._state.batchOpen = false;
    S.tab = tab; S.job = null; S.view = null; S.photos = [{ path: f.path, url: f.url, name: f.name }]; S.prompt = ""; S.activeFile = 0;
    S.editMask = null; S.maskUsed = false; S.localHeal = false;
    if (tab === "edit") S.magicEdit = false;
    renderTabs(); renderForm(); renderResult();
    setTimeout(() => focusBlock(tab === "video" ? "gb-motion" : "gb-ai"), 100);
  }
  function applySpec(sp) {
    if (!sp) return;
    if (sp.adult && !S.adult && !setAdult(true)) return;
    if (sp.kind !== "batch" && !sp.adult && S.adult) setAdult(false);
    if (sp.kind === "batch" && window.GenExt) { GenExt.applyBatchSpec(sp.batch || {}); return; }
    if (window.GenExt && GenExt._state) GenExt._state.batchOpen = false;
    S.tab = sp.kind || S.tab; S.job = null; S.view = null;
    if (sp.engine) S.engine = sp.engine;
    ensureEngine();
    const cap = S.tab === "t2i" ? "t2i" : (S.tab === "edit" ? "edit" : null);
    if (cap && S.schema && !enginesFor(cap).some(e => e.id === S.engine)) S.engine = (enginesFor(cap).find(e => e.available) || enginesFor(cap)[0] || {}).id || S.engine;
    if (sp.prompt != null) S.prompt = sp.prompt;
    if (sp.negative != null) S.negative = sp.negative;
    if (sp.ratio) S.ratio = sp.ratio;
    if (sp.mp != null) S.mp = sp.mp;
    if (sp.count) S.count = sp.count;
    if (sp.seed != null) S.seed = String(sp.seed);
    if (sp.steps != null) S.steps = String(sp.steps);
    if (sp.cfg != null) S.cfg = String(sp.cfg);
    if (sp.keep != null) S.keep = sp.keep;
    if (sp.denoise != null) S.denoise = sp.denoise;
    if (S.tab === "edit") S.localHeal = !!sp.localHeal;
    if (sp.magic != null) { if (S.tab === "edit") S.magicEdit = !!sp.magic; else S.magic = !!sp.magic; }
    if (sp.collage) S.collage = Object.assign({}, S.collage, sp.collage);
    if (sp.color) S.color = Object.assign({}, S.color, sp.color);
    if (sp.photos && sp.photos.length) {
      S.photos = sp.photos.map(p => ({ path: p, url: "/file?p=" + encodeURIComponent(p), name: String(p).split(/[\\/]/).pop() }));
      S.editMask = null; S.maskUsed = false; S.localHeal = false;
    }
    renderTabs(); renderForm(); renderResult();
  }

  /* ---------- галерея ---------- */
  async function loadGallery() {
    try { S.gallery = await api("gallery"); } catch (e) { return; }
    renderGallery();
  }
  function renderGallery() {
    const box = $("gen-gallery-list"); if (!box) return;
    const wrap = document.querySelector(".gen-gallery");
    if (wrap) wrap.classList.toggle("collapsed", S.galleryHidden);
    const toggle = $("gen-toggle-gallery");
    if (toggle) { toggle.textContent = S.galleryHidden ? "▸ Показать" : "▾ Скрыть"; toggle.title = S.galleryHidden ? "Показать мои работы" : "Спрятать мои работы"; }
    box.innerHTML = "";
    for (const g of S.gallery) {
      if (!!((g.spec || {}).adult) !== S.adult) continue;
      const on = S.view && S.view.id === g.id;
      const media = isVideo(g.path) ? h("video", { src: g.url, muted: "1", preload: "metadata" }) : h("img", { src: g.url, alt: "" });
      const kind = { t2i: "картинка", edit: "правка", color: "обработка", collage: "коллаж", video: "видео" }[g.kind] || "";
      const b = h("button", { class: "gg-item" + (on ? " on" : ""), type: "button", title: g.title || g.name, onclick: () => { S.view = g; S.job = null; S.activeFile = 0; S.compare = true; renderResult(); renderGallery(); } },
        media, kind ? h("span", { class: "k" }, kind) : null);
      box.append(b);
    }
  }

  /* ---------- обучение ---------- */
  const jobCheck = label => {
    const j = S.job;
    if (!j || j.id === S.tutWaitId) return `Нажми «${label}», чтобы запустить.`;   // ждём НОВУЮ задачу, а не прошлую
    if (j.state === "error") return "Что-то пошло не так: " + (j.error || "неизвестная ошибка");
    if (j.state === "stopped") return "Генерация остановлена — запусти ещё раз.";
    if (j.state !== "done") return "Жду результат…";
    return null;
  };
  const LESSONS = [
    { tab: "t2i", title: "Урок 1 · Картинка по описанию", sub: "Реалистичное фото: девочка качается на качелях", mins: "≈5 минут + генерация", steps: [
      { title: "Как это работает", html: `<p>Генерация — это <b>конструктор</b>. Каждый блок отвечает на один вопрос:</p><ul><li><b>🧠 Модель</b> — кто рисует (какой «художник»).</li><li><b>📝 Описание</b> — ЧТО рисовать.</li><li><b>📐 Размер и варианты</b> — формат и сколько штук.</li><li><b>🎲 Зерно</b> — случайный «шум», из которого появляется картинка.</li></ul><p>В ComfyUI эти блоки называются <code>нодами</code> и соединяются проводами. Здесь они разложены по шагам сверху вниз — просто отвечай по порядку. Слева от блоков — схема сборки: клик по её звену переносит к нужному блоку.</p>`, next: "Начать сборку" },
      { focus: "gb-engine", title: "Выбери «художника»", html: `<p>Нужна реалистичная фотография — значит, <b>Ideogram 4.6</b>. Аниме-модели нарисуют мультяшную девочку: это другой стиль.</p>`, apply: ["Выбрать Ideogram 4.6", () => { S.engine = "ideogram"; S.mp = null; S.tab = "t2i"; renderTabs(); renderForm(); }], check: () => S.engine === "ideogram" ? null : "В блоке «Модель» нажми на карточку Ideogram 4.6 — или на кнопку «Выбрать Ideogram 4.6» здесь." },
      { focus: "gb-prompt", title: "Опиши картинку", html: `<p>Формула: <b>кто + что делает + где + свет + настроение + съёмка</b>. Конкретика важнее красивых слов: «девочка 5 лет в сарафане» лучше, чем «милая девочка».</p><p>Напиши сама — или вставь пример и поменяй детали (цвет платья, время суток).</p>`, apply: ["Вставить пример", () => { S.prompt = EXAMPLES_T2I.photo[0][1]; renderForm(); }], check: () => { const p = S.prompt.trim(); if (p.length < 20) return "Слишком коротко. Добавь: кто? что делает? где? какой свет?"; if (/(^|[^а-яёa-z])(без|не надо|некрасив)/i.test(p)) return "Отрицания («без…») модель понимает плохо — напиши, что ДОЛЖНО быть на картинке."; return null; } },
      { focus: "gb-size", title: "Размер и варианты", html: `<p>Портрет <b>2:3</b> — как фото в телефоне: для человека в полный рост подходит лучше всего. Вариантов поставь <b>2</b>: каждый раз нейросеть рисует по-разному, из двух проще выбрать лучшее.</p>`, apply: ["Поставить портрет 2:3 и 2 варианта", () => { S.ratio = "2:3"; S.count = 2; S.mp = null; renderForm(); }], check: () => (S.ratio === "2:3" && S.count >= 2) ? null : "В блоке «Размер» выбери пропорцию «2:3 Портрет» и поставь 2 варианта." },
      { focus: "gen-result", title: "Запускаем", wait: true, html: `<p>Жми <b>✨ Сгенерировать</b>. Первый раз модель грузится в память <b>2–3 минуты</b> — это нормально; дальше картинка будет занимать 20–50 секунд. Справа видно ход работы: «Загружаю модель» → «Понимаю описание» → «Рисую: шаг 3 из 12» и полоса прогресса с оценкой времени.</p>`, apply: ["✨ Сгенерировать", () => run()], check: () => jobCheck("✨ Сгенерировать") },
      { focus: "gen-result", title: "Смотрим результат", html: `<p>Справа — готовые варианты (переключатель под картинкой). Кнопки:</p><ul><li><b>⬇ Скачать</b> и <b>📁 Папка</b> — все работы лежат в папке «Мои работы» (кнопка «📁 Папка» её открывает).</li><li><b>🎲 Ещё варианты</b> — то же описание, новая случайность.</li><li><b>✏️ Править дальше</b> — если нужно что-то поправить (урок 3).</li></ul><p><b>Если не получилось</b> — не переписывай всё. Поменяй ОДНУ деталь (свет, ракурс, одежду) и нажми «Сгенерировать» ещё раз.</p>`, next: "Дальше" },
      { final: true, title: "Готово! Ты собрала конструкцию", html: `<p>Запомни порядок: <b>модель → описание → размер → сгенерировать</b>. Так делается любая картинка — меняется только описание. Следующий урок — коллаж из фотографий.</p>`, nextLesson: "Следующий урок · Коллаж" },
    ] },
    { tab: "collage", title: "Урок 2 · Коллаж для выпускного альбома", sub: "Страница с фото ребёнка и надписями, как в настоящем альбоме", mins: "≈3 минуты", steps: [
      { title: "Как это работает", html: `<p>Коллаж — это страница с фотографиями и надписями. Здесь работают двое: <b>фон</b> может нарисовать нейросеть, а <b>фото раскладывает и надписи печатает программа</b> — поэтому буквы всегда точные, а лица не искажаются.</p>`, next: "Начать" },
      { focus: "gb-photos", title: "Добавь фотографии", html: `<p>Перетащи 4–6 фото ребёнка в поле «Фотографии» (или нажми на него и выбери файлы). Лучше — светлые снимки, где лицо видно. Порядок = порядок на странице.</p>`, apply: null, check: () => S.photos.length >= 2 ? null : "Добавь хотя бы два фото: нажми на поле «Фотографии» и выбери файлы." },
      { focus: "gb-texts", title: "Надписи", html: `<p>Первая строка — крупная: имя ребёнка или «Выпускной 2026». Вторая — мелкая: группа и год. Печатает программа, без опечаток.</p>`, apply: ["Вставить пример", () => { S.collage.title = "Маша Иванова"; S.collage.subtitle = "Выпускной 2026 · группа «Ромашка»"; renderForm(); }], check: () => S.collage.title.trim() ? null : "Напиши имя (или «Выпускной 2026») в первой строке блока «Надписи»." },
      { focus: "gb-layout", title: "Макет", html: `<p><b>Макет</b> — как разложены фото. «Автоматически» подберёт сетку по числу снимков; «Полароиды вразброс» — с наклоном, по-домашнему; «Один герой» — первое фото крупное, остальные мелкие.</p>`, next: "Дальше" },
      { focus: "gb-style", title: "Стиль страницы", html: `<p>Готовые стили — мгновенно. <b>«Нарисует нейросеть»</b> — Ideogram нарисует уникальный фон по твоему описанию (1–2 минуты), фото лягут сверху.</p>`, next: "Дальше" },
      { focus: "gen-result", title: "Собираем", wait: true, html: `<p>Жми <b>📎 Собрать коллаж</b>. Готовый файл — A4, 200 dpi: его печатают в фотолаборатории как страницу альбома.</p>`, apply: ["📎 Собрать коллаж", () => run()], check: () => jobCheck("📎 Собрать коллаж") },
      { final: true, title: "Коллаж готов", html: `<p>Скачай файл кнопкой «⬇ Скачать» или открой папку — и отнеси в печать. Таким же способом делаются страницы на любой праздник: день рождения, Новый год, окончание школы.</p>`, nextLesson: "Следующий урок · Обработка фото" },
    ] },
    { tab: "edit", title: "Урок 3 · Обработка фото как у фотографа", sub: "Цветокоррекция, ретушь и стиль — по шагам", mins: "≈10 минут + генерация", steps: [
      { title: "Что делает фотограф после съёмки", html: `<p>Настоящий фотограф почти никогда не отдаёт кадр «как есть». Он делает три вещи:</p><ul><li><b>цветокоррекция</b> — баланс белого, свет, контраст;</li><li><b>ретушь</b> — кожа, блики, лишние детали;</li><li><b>стиль</b> — тёплый или холодный, чёрно-белое.</li></ul><p>Первое и третье можно сделать за 2 секунды без нейросети, ретушь — поручить Ideogram.</p>`, next: "Начать" },
      { focus: "gb-photos", title: "Загрузи фото", html: `<p>Возьми портрет (свой или из галереи). Перетащи в поле «Фото для обработки».</p>`, check: () => S.photos.length ? null : "Добавь фото в первый блок: перетащи файл или нажми на поле." },
      { focus: "gb-quick", title: "Авто-коррекция", wait: true, html: `<p>Нажми <b>✨ Авто</b> — программа выровняет баланс белого и вытянет свет. Справа появится сравнение «до/после»: потяни ползунок по картинке.</p>`, apply: ["✨ Авто", () => { const p = S.schema.color_presets.find(x => x.id === "auto"); runColorPreset(p); }], check: () => jobCheck("✨ Авто") },
      { focus: "gb-quick", title: "Лаборатория цвета", html: `<p>Открой «▸ Настроить вручную». Ползунки — как фильтры в телефоне, только честные: <b>Теплота</b> — закат или зима, <b>Контраст</b> — сочность, <b>Виньетка</b> — затемнение краёв, внимание к лицу. Поставь Теплоту +15 и Виньетку +20 и нажми «Применить обработку».</p>`, apply: ["Поставить +15 / +20 и открыть лабораторию", () => { S.colorOpen = true; S.color.warmth = 15; S.color.vignette = 20; S.color.auto = true; renderForm(); }], check: () => (S.color.warmth >= 10 && S.color.vignette >= 10) ? null : "В лаборатории цвета поставь Теплоту хотя бы +10 и Виньетку хотя бы +10 (или нажми кнопку здесь).", next: "Дальше" },
      { focus: "gb-ai", title: "Ретушь нейросетью", html: `<p>Теперь попросят нейросеть. Правило: <b>одно изменение за раз</b>, и обязательно скажи, что оставить: «лицо, позу и кадрирование не меняй». Нажми <b>😄 Ретушь портрета</b> в блоке «Что изменить» — описание подставится.</p>`, apply: ["😄 Ретушь портрета", () => { S.prompt = EDIT_PRESETS[0][1]; S.magicEdit = false; renderForm(); }], check: () => S.prompt.trim().length >= 20 ? null : "В блоке «Что изменить» нажми на рецепт «😄 Ретушь портрета» — или кнопку здесь." },
      { focus: "gen-result", title: "Запускаем ретушь", wait: true, html: `<p>Жми <b>✏️ Поправить фото</b>. На этом ПК правка занимает около минуты: модель рисует правку, затем возвращает на место всё, что ты не просила трогать. Результат можно править дальше — цепочкой, по одному изменению.</p>`, apply: ["✏️ Поправить фото", () => run()], check: () => jobCheck("✏️ Поправить фото") },
      { final: true, title: "Ты обработала фото как профи", html: `<p>Цепочка: <b>авто-коррекция → цвет → ретушь → печать</b>. Каждое «Править дальше» берёт предыдущий результат — так работают фотографы, шаг за шагом.</p>`, nextLesson: null },
    ] },
  ];

  function clearFocus() {
    document.querySelectorAll(".tut-focus").forEach(e => e.classList.remove("tut-focus"));
    document.body.classList.remove("tut-dim");
  }
  function setFocus(id) {
    clearFocus();
    if (!id) return;
    const e = $(id); if (!e) return;
    e.classList.add("tut-focus");
    document.body.classList.add("tut-dim");
    if (id !== "gen-result") e.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  function renderTutor() {
    const T = $("gen-tutor"), body = $("gen-body"); if (!T) return;
    T.innerHTML = "";
    if (!S.tutor) { T.classList.add("hidden"); body.classList.remove("tutor"); clearFocus(); return; }
    T.classList.remove("hidden"); body.classList.add("tutor");
    if (S.tutor.lesson == null) {
      T.append(h("div", { class: "tut-head" }, h("div", { class: "tut-title" }, "🎓 Обучение"), h("button", { class: "tut-x", title: "Закрыть", onclick: () => { S.tutor = null; renderTutor(); renderForm(); } }, "✕")),
        h("div", { class: "note", style: "margin-bottom:10px" }, "Три коротких урока: собираем готовую конструкцию вместе, шаг за шагом. Подсказки подсвечивают, куда нажимать."));
      const list = h("div", { class: "tut-lessons" });
      LESSONS.forEach((L, i) => list.append(h("button", { class: "tut-lesson", type: "button", onclick: () => startLesson(i) }, h("b", null, L.title), h("small", null, L.sub), h("span", { class: "mins" }, "⏱ " + L.mins))));
      T.append(list);
      clearFocus();
      return;
    }
    const L = LESSONS[S.tutor.lesson];
    const stepKey = S.tutor.lesson + ":" + S.tutor.step;
    if (S.tutStepKey !== stepKey) {           // новый шаг: запоминаем, какая задача была до него (чтобы не принять старую за новую)
      S.tutStepKey = stepKey;
      S.tutWaitId = S.job ? S.job.id : null;
    }
    const st = L.steps[S.tutor.step] || L.steps[L.steps.length - 1];
    const dots = h("div", { class: "tut-dots" });
    L.steps.forEach((_, i) => dots.append(h("i", { class: i < S.tutor.step ? "done" : i === S.tutor.step ? "on" : "" })));
    T.append(h("div", { class: "tut-head" }, h("div", { class: "tut-title" }, "🎓 " + L.title), h("button", { class: "tut-x", title: "Выйти из обучения", onclick: () => { S.tutor = null; renderTutor(); renderForm(); } }, "✕")),
      h("div", { class: "tut-step" }, `Урок ${S.tutor.lesson + 1} из ${LESSONS.length} · шаг ${S.tutor.step + 1} из ${L.steps.length}`), dots,
      h("div", { class: "tut-body", html: `<b>${st.title}</b>${st.html}` }));
    const btns = h("div", { class: "tut-btns" });
    if (st.apply) btns.append(h("button", { class: "btn-gen", type: "button", onclick: () => { st.apply[1](); S.tutTip = ""; renderTutor(); } }, st.apply[0]));
    const tip = h("div");
    const showTip = (msg, ok) => { tip.innerHTML = ""; if (msg) tip.append(h("div", { class: "tut-tip" + (ok ? " ok" : "") }, msg)); };
    if (S.tutTip) { showTip(S.tutTip.msg, S.tutTip.ok); S.tutTip = null; }
    const running = S.job && ["queued", "running"].includes(S.job.state);
    const nextLabel = st.final ? "Закончить обучение ✓" : (st.next || "Дальше →");
    const nextBtn = h("button", { class: st.apply ? "btn-tutor" : "btn-gen", type: "button", disabled: st.wait && running ? "1" : null,
      onclick: () => {
        if (st.wait && running) return;
        let msg = st.check ? st.check() : null;
        if (msg) { showTip(msg, false); return; }
        if (st.final) {
          if (st.nextLesson) startLesson(S.tutor.lesson + 1);
          else { S.tutor = null; renderTutor(); renderForm(); }
          return;
        }
        S.tutor.step++; renderTutor();
      } }, st.wait && running ? "⏳ Жду результат…" : nextLabel);
    btns.append(nextBtn);
    if (!st.final && !st.wait) btns.append(h("button", { class: "tut-link", type: "button", onclick: () => { S.tutor.step++; renderTutor(); } }, "пропустить шаг"));
    T.append(btns, tip);
    setFocus(st.focus);
  }
  function startLesson(i) {
    const L = LESSONS[i];
    if (!L) { S.tutor = null; renderTutor(); renderForm(); return; }
    S.tutor = { lesson: i, step: 0 };
    S.tutStepKey = null;
    S.tab = L.tab; S.job = null; S.view = null; S.activeFile = 0; S.formError = "";
    if (L.tab === "t2i") { S.photos = []; }
    if (L.tab === "edit") { S.photos = []; S.prompt = ""; S.colorOpen = false; S.color = { auto: false, exposure: 0, contrast: 0, saturation: 0, warmth: 0, sharpen: 0, vignette: 0, skin: false, bw: false }; }
    if (L.tab === "collage") { S.photos = []; S.collage.title = ""; S.collage.subtitle = ""; }
    renderTabs(); renderForm(); renderResult(); renderTutor();
    if (L.tab === "t2i" && S.engine !== "ideogram") { /* модель выберут на шаге 1 */ }
  }

  /* ---------- журнал скрытого процесса ComfyUI ---------- */
  let comfyLogTimer = null;
  function closeComfyLog() {
    clearInterval(comfyLogTimer); comfyLogTimer = null;
    const overlay = $("gen-comfy-log-overlay"); if (overlay) overlay.remove();
  }
  async function refreshComfyLog() {
    const term = $("gen-comfy-log-text"); if (!term) return;
    const follow = !term.dataset.loaded || term.scrollHeight - term.scrollTop - term.clientHeight < 40;
    try {
      const d = await api("log");
      term.textContent = d.text || "Журнал пока пуст.";
      term.dataset.loaded = "1";
      if (follow) term.scrollTop = term.scrollHeight;
    } catch (e) {
      term.textContent = "Не удалось прочитать журнал: " + e.message;
    }
  }
  function showComfyLog() {
    const menu = $("gen-comfy-menu"); if (menu) menu.remove();
    closeComfyLog();
    const term = h("pre", { id: "gen-comfy-log-text" }, "Загружаю журнал…");
    const overlay = h("div", { id: "gen-comfy-log-overlay", class: "gen-log-overlay", onclick: e => { if (e.target === overlay) closeComfyLog(); } },
      h("section", { class: "gen-log-window", role: "dialog", "aria-label": "Журнал ComfyUI" },
        h("div", { class: "gen-log-head" },
          h("div", null, h("b", null, "ComfyUI — журнал"), h("small", null, "Процесс работает в фоне, без отдельного окна")),
          h("button", { type: "button", class: "gen-log-close", title: "Закрыть", onclick: closeComfyLog }, "✕")),
        term,
        h("div", { class: "gen-log-foot" },
          h("span", null, "Обновляется каждые 2 секунды"),
          h("button", { type: "button", class: "btn-sm", onclick: refreshComfyLog }, "Обновить"))));
    document.body.append(overlay);
    refreshComfyLog();
    comfyLogTimer = setInterval(refreshComfyLog, 2000);
  }

  /* ---------- статическая инициализация ---------- */
  function initStatic() {
    const pill = $("gen-comfy");
    if (pill) {
      pill.onclick = async () => {
        if (S.st.running || S.st.starting) return toggleComfyMenu();
        S.st = Object.assign({}, S.st, { starting: true }); renderComfy();
        try { const r = await api("start", {}); if (r && !r.starting) S.st = Object.assign({}, S.st, { starting: false }); } catch (e) {}
      };
    }
    const dir = $("gen-open-dir");
    if (dir) dir.onclick = async () => { try { await api("open", {}); } catch (e) { alert(e.message); } };
    const galleryToggle = $("gen-toggle-gallery");
    if (galleryToggle) galleryToggle.onclick = () => { S.galleryHidden = !S.galleryHidden; localStorage.setItem(GALLERY_KEY, S.galleryHidden ? "1" : "0"); renderGallery(); };
    document.addEventListener("click", e => { const m = $("gen-comfy-menu"); if (m && !$("gen-comfy-wrap").contains(e.target)) m.remove(); });
  }
  function toggleComfyMenu() {
    const old = $("gen-comfy-menu"); if (old) { old.remove(); return; }
    const st = S.st || {};
    const menu = h("div", { id: "gen-comfy-menu" },
      h("button", { type: "button", onclick: showComfyLog }, "▤ Журнал ComfyUI"));
    if (st.running) {
      menu.append(
        h("button", { type: "button", onclick: () => window.open(st.comfy_url || "http://127.0.0.1:8188", "_blank") }, "↗ Открыть профессиональный режим (ComfyUI)"),
        h("button", { type: "button", onclick: async () => { try { await api("restart", {}); } catch (e) {} S.st = Object.assign({}, S.st, { starting: true, running: false }); renderComfy(); } }, "⟳ Перезапустить ComfyUI (если завис)"));
    }
    menu.append(h("div", { class: "gm-note" },
      st.starting ? "ComfyUI запускается — новые строки появятся в журнале. " : "",
      st.mem_free_gb != null ? `Свободно ОЗУ: ${st.mem_free_gb} ГБ · ` : "", st.queue != null ? `в очереди ComfyUI: ${st.queue}` : ""));
    $("gen-comfy-wrap").append(menu);
  }
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && imageViewer) { closeImageViewer(); return; }
    if (e.key === "Escape" && $("gen-comfy-log-overlay")) { closeComfyLog(); return; }
    if (e.key === "Escape" && document.body.classList.contains("gen-mode") && S.job && ["queued", "running"].includes(S.job.state)) { stopJob(); }
  });
  initStatic();
  if (document.body.classList.contains("gen-mode")) setTimeout(() => Gen.enter(), 0);   // страницу открыли сразу в режиме генерации
  document.body.classList.add("gen-ready");                                               // скрипт студии загружен

  return { enter, leave, run, S, h, api, block, textArea, applySpec, enginesFor, loadSchema, loadGallery, openImage: openImageViewer,
    renderForm, renderTabs, renderResult, renderGallery, get state() { return S; } };
})();
