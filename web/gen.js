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
    { id: "solutions", label: "Готовые решения", group: "Библиотека", path: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z" },
    { id: "templates", label: "Шаблоны", path: "M4 3h12v15H4z M9 21h11V7" },
    { id: "t2i", label: "По описанию", group: "Создать", path: "M3 4h18v16H3z M3 16l6-6 6 6 3-3 3 3 M16 8h1" },
    { id: "lab", label: "Конструктор", path: "M3 6h6m4 0h8M3 12h11m4 0h3M3 18h3m4 0h11 M9 4h4v4H9z M14 10h4v4h-4z M6 16h4v4H6z" },
    { id: "collage", label: "Коллаж", path: "M3 3h18v18H3z M11 3v18 M11 12h10" },
    { id: "video", label: "Видео", path: "M3 5h12v14H3z M15 10l6-4v12l-6-4" },
    { id: "edit", label: "Редактор фото", group: "Обработка", path: "M3 7h6m4 0h8M3 17h11m4 0h3 M9 4h4v6H9z M14 14h4v6h-4z" },
    { id: "shoot", label: "Съёмка", path: "M3 7h4l2-3h6l2 3h4v13H3z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0" },
  ];
  const SCHEMAS = {
    solutions: [["✦", "Пример", "sol-example"], ["🎨", "Детали", "sol-options"], ["🧠", "Модель", "sol-engine"]],
    t2i: [["🧠", "Модель", "gb-engine"], ["📝", "Описание", "gb-prompt"], ["📐", "Размер и варианты", "gb-size"], ["🎲", "Случайность", "gb-size"], ["🖼", "Картинка", "gen-result"]],
    edit: [["🖼", "Фото", "gb-photos"], ["✨", "Быстрые улучшения", "gb-quick"], ["🎛", "Цвет вручную", "gb-colorlab"], ["✏️", "Что изменить", "gb-ai"], ["🧠", "Модель", "gb-engine"], ["🖼", "Результат", "gen-result"]],
    collage: [["🖼", "Фото", "gb-photos"], ["🔤", "Надписи", "gb-texts"], ["🧩", "Макет", "gb-layout"], ["🎨", "Стиль", "gb-style"], ["🖨", "Формат", "gb-format"], ["🖼", "Коллаж", "gen-result"]],
    video: [["🖼", "Стартовый кадр", "gb-photos"], ["🏃", "Движение", "gb-motion"], ["⚙️", "Настройки", "gb-size"], ["🎬", "Видео", "gen-result"]],
    batch: [["📂", "Файлы", "gx-batch-source"], ["📝", "Общий промпт", "gx-batch-prompt"], ["🧠", "Модель", "gx-batch-model"], ["🌙", "Ночная очередь", "gx-batch-run"]],
    templates: [["📚", "ComfyUI", "gx-comfy-templates"], ["📝", "Мои промпты", "gx-my-templates"]],
  };

  const S = {
    topics: {},
    tab: "solutions", engine: "ideogram", ratio: "2:3", mp: null, count: 1, seed: "",
    prompt: "", negative: "", magic: false, magicEdit: false, steps: "", cfg: "", keep: 15, denoise: 0.6,
    photos: [], colorOpen: true, editMask: null, maskUsed: false, maskTool: "heal", maskSize: 24, localHeal: false,
    panel: "retouch", tolerance: 58, maskRequired: false, reference: null, refine: null,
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
  let maskHistory = null, workspaceZoom = null, editUndo = [], editRedo = [], spacePan = false;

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
    ["👗 Поменять одежду", "Поменяй одежду на красное вечернее платье. Сохрани силуэт, положение рук, лицо, глаза, волосы и фон.", "clothes"],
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
    window.GenShoot?.leave();
    clearInterval(statusTimer); statusTimer = null;
    closeComfyLog();
    if (window.GenExt) GenExt.leave();
    document.removeEventListener("paste", onPaste);
  }
  async function loadSchema() {
    try { S.schema = await api("schema"); } catch (e) { S.schema = null; }
    if (S.schema?.engines?.length && !S.schema.engines.find(e => e.id === S.engine)) S.engine = S.schema.engines[0].id;
    ensureEngine();
  }
  function ensureEngine() {
    if (!S.schema || S.tab !== "t2i") return;
    const list = enginesFor("t2i");
    if (!list.some(e => e.id === S.engine)) S.engine = ((list.find(e => e.available) || list[0]) || {}).id || S.engine;
  }
  function setAdult(on) {
    on = !!on;
    if (S.tab === "lab" && ["queued","running"].includes(S.job?.state)) {
      renderTabs();
      alert("Дождись завершения генерации перед сменой режима.");
      return false;
    }
    if (on && localStorage.getItem(ADULT_OK) !== "1") {
      const ok = confirm("Режим 18+ предназначен только для совершеннолетних. Недопустимы изображения несовершеннолетних и реальных людей без их согласия. Включить каталог для взрослых?");
      if (!ok) return false;
      localStorage.setItem(ADULT_OK, "1");
    }
    S.adult = on;
    if (!on) for (const mode of ["edit","t2i"]) {
      if (S.topics[mode]?.id === "hentai") delete S.topics[mode];
    }
    localStorage.setItem(ADULT_KEY, on ? "1" : "0");
    if (window.GenExt && GenExt._state) {
      Object.assign(GenExt._state, { mineLoaded: false, mine: [], readyData: null, cvModels: null, cvWorks: null, cvModel: null, cvVersion: 0 });
    }
    if (S.view && !!((S.view.spec || {}).adult) !== S.adult) S.view = null;
    if (S.job?.spec?.lab && S.job.spec.adult !== S.adult) S.job = null;
    ensureEngine();
    renderTabs(); renderForm(); renderResult(); renderGallery();
    return true;
  }
  async function pollStatus(first) {
    let st;
    try { st = await api("status"); } catch (e) { return; }
    S.st = st || {};
    if (S.schema && Array.isArray(st?.engines)) {
      const signature = list => JSON.stringify(list.map(e => [e.id, e.available, e.missing]));
      const changed = signature(st.engines) !== signature(S.schema.engines) ||
        st.comfy_installed !== S.schema.comfy_installed;
      if (changed) {
        S.schema.engines = st.engines;
        S.schema.comfy_installed = st.comfy_installed;
        if (S.tab === "solutions") loadSolutions();
        if (S.tab === "lab") renderForm();
      }
    }
    renderComfy();
    if (first && st && st.active && st.active.kind !== "batch" && !S.job) { S.job = st.active; startJobPoll(); renderResult(); updateActions(); }
  }

  function renderTabs() {
    const lesson = LESSONS[S.tutor?.lesson];
    if (lesson?.tab && lesson.tab !== S.tab) showLessons();
    const box = $("gen-tabs"); box.innerHTML = "";
    for (const t of TABS) {
      if (t.group) box.append(h("div", { class: "sidebar-section" }, t.group));
      const active = S.tab === t.id;
      if (active) $("studio-title").textContent = t.label;
      box.append(h("button", { class: "gen-tab" + (active ? " on" : ""), title: t.label,
        "aria-current": active ? "page" : null, onclick: () => {
          if (!active || window.GenExt?._state?.batchOpen) switchTab(t.id);
          closeDrawer();
        } }, lineIcon(t.path), t.label));
    }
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
    ++photoRequest;
    S.refine = null;
    S.tab = tab;
    if (tab === "edit") { S.reference = null; S.panel = "retouch"; S.maskTool = "heal"; S.maskRequired = false; }
    $("gen-form").scrollTop = 0;
    if (tab === "solutions" && catalog) loadSolutions();
    if (window.GenExt && GenExt._state) GenExt._state.batchOpen = false;
    S.job = null; S.view = null; S.activeFile = 0; S.formError = ""; S.photos = [];
    S.editMask = null; S.maskUsed = false; S.localHeal = false;
    resetEditHistory();
    // модель прошлой вкладки может не подходить (напр. «wan» из видео) — берём подходящую по умолчанию
    const cap = tab === "t2i" ? "t2i" : (tab === "edit" ? "edit" : null);
    if (cap && S.schema && !enginesFor(cap).some(e => e.id === S.engine)) S.engine = (enginesFor(cap)[0] || {}).id || S.engine;
    renderTabs(); renderForm(); renderResult(); renderGallery();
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
    $("gen-view").classList.toggle("photo-mode", S.tab === "edit" && !window.GenExt?._state.batchOpen);
    $("gen-view").classList.toggle("shoot-mode", S.tab === "shoot");
    $("gen-view").classList.toggle("library-mode", S.tab === "templates" && !window.GenExt?._state.batchOpen);
    if (S.tab === "shoot") { GenShoot.form(f); reapplyFocus(); return; }
    if (S.formError) f.append(h("div", { class: "form-error" }, S.formError));
    const strip = h("div", { class: "schema" });
    (SCHEMAS[S.tab] || []).forEach(([ico, label, id], i) => {
      if (i) strip.append(h("i", null, "→"));
      strip.append(h("button", { class: "step-link", onclick: () => focusBlock(id) }, label));
    });
    strip.append(h("button", { class: "sch-toggle", title: "Показать/скрыть подсказки под полями", onclick: () => { S.hints = !S.hints; localStorage.setItem(HINTS_KEY, S.hints ? "1" : "0"); renderForm(); } }, S.hints ? "Скрыть подсказки" : "Показать подсказки"));
    f.append(strip);
    if (!S.schema) { f.append(h("div", { class: "note" }, "Не удалось получить список моделей — ComfyUI и config.json на месте? Обнови окно (F5).")); return; }
    if (window.GenExt && GenExt.handles(S.tab)) { GenExt.renderForm(f); reapplyFocus(); return; }
    if (S.tab === "lab") {
      strip.remove();
      GenLab.form(f, S, {h, api, run, setAdult, newSeed});
      return;
    }
    let n = 0;
    const next = () => ++n;
    if (S.tab === "solutions") { formSolutions(f, next); reapplyFocus(); return; }
    if (S.tab === "t2i" && S.tutor?.practice) {
      strip.remove();
      f.append(blockEngine(next(), "t2i"), practiceBlock(S.tutor, next), blockSize(next()));
      reapplyFocus();
      return;
    }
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
    if (window.GenExt?._state.batchOpen && L?.tab && !L.batch) return showLessons();
    const st = L && L.steps[S.tutor.step];
    if (!st) return;
    const e = $(st.focus || (S.tutor.practice ? "practice-draft" : ""));
    if (e) e.classList.add("tut-focus");
  }
  function focusBlock(id) {
    const e = $(id); if (!e) return;
    e.scrollIntoView({ behavior: "smooth", block: "center" });
    e.classList.add("tut-focus"); setTimeout(() => { if (LESSONS[S.tutor?.lesson]?.steps[S.tutor.step]?.focus !== id) e.classList.remove("tut-focus"); }, 1200);
  }

  function block(id, num, ico, title, why, bodyEl, hintHtml) {
    const b = h("div", { class: "gb", id },
      h("div", { class: "gb-head" }, h("span", { class: "gb-num" }, String(num)), h("span", { class: "gb-title" }, title), why ? h("span", { class: "gb-why" }, why) : null),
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
      const card = h("button", { disabled: !e.available, class: "eng" + (S.engine === e.id ? " on" : "") + (e.available ? "" : " off"), type: "button",
        title: e.available ? e.best : "Не хватает файлов: " + (e.missing || []).join(", "),
        onclick: e.available ? () => { S.engine = e.id; if (cap !== "t2i" || !S.civitai) S.mp = null; renderForm(); } : null },
        h("span", { class: "e-style" }, e.style || ""),
        h("b", null, e.name),
        !e.available ? h("small", { class: "model-missing" }, "Не установлена") : null,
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
    return block("gb-engine", num, "🧠", opts.title || "Модель", "Выбери стиль и скорость",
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
  let photoRequest = 0;
  function openPhoto(p) {
    if (PhotoDesk.busy()) return;
    S.refine = null;
    PhotoDesk.remember(S.photos[0]);
    PhotoDesk.remember(p);
    S.photos = [p]; S.job = S.view = S.lastSpec = null; S.formError = "";
    S.editMask = null; S.maskUsed = S.localHeal = false; S.reference = null;
    S.activeFile = 0; S.compare = true;
    resetEditHistory(); renderForm(); renderResult();
  }
  async function uploadPhoto(files, reference = false) {
    if (PhotoDesk.busy()) { S.formError = "Дождись завершения текущей правки."; renderForm(); return; }
    const request = ++photoRequest;
    const photos = [];
    for (const file of Array.from(files).slice(0, reference ? 1 : 16)) {
      const fd = new FormData(); fd.append("file", file);
      try {
        const res = await fetch("/api/gen/upload", { method:"POST", body:fd });
        const data = await res.json();
        if (!data.ok) throw Error(data.msg || "Не удалось открыть фото.");
        photos.push(data);
      } catch (e) {
        if (request === photoRequest && S.tab === "edit") { S.formError = e.message; renderForm(); $("gen-form").scrollTop = 0; }
        return;
      }
      if (request !== photoRequest || S.tab !== "edit" || PhotoDesk.busy()) return;
    }
    if (!photos.length) return;
    if (reference) { S.reference = photos[0]; S.formError = ""; renderForm(); return; }
    photos.slice().reverse().forEach(PhotoDesk.remember);
    openPhoto(photos[0]);
  }
  function uploadFiles(files, multi, max) {
    if (S.tab === "edit") return uploadPhoto(files);
    const list = Array.from(files || []).filter(f => /^image\//.test(f.type) || /\.(png|jpe?g|webp)$/i.test(f.name));
    if (!list.length) { S.formError = "Это не фото — нужен JPG, PNG или WEBP."; renderForm(); return; }
    const room = multi ? Math.max(0, (max || MAX_PHOTOS) - S.photos.length) : (S.photos.length ? 0 : 1);
    const take = list.slice(0, Math.max(1, room));
    if (!room) { S.formError = multi ? `Максимум ${max || MAX_PHOTOS} фото.` : "Сначала убери текущее фото (✕ на нём)."; renderForm(); return; }
    S.formError = "";
    const drops = document.querySelectorAll("#gen-form .drop, #gen-result .drop"); drops.forEach(d => { d.classList.add("busy"); d.textContent = "Загружаю…"; });
    (async () => {
      for (const f of take) {
        const fd = new FormData(); fd.append("file", f);
        try {
          const r = await fetch("/api/gen/upload", { method: "POST", body: fd });
          const d = await r.json();
          if (d.ok) {
            if (S.tab === "edit") resetEditHistory();
            S.photos.push({ path: d.path, url: d.url, name: d.name, w: d.w, h: d.h });
            if (S.tab === "edit") { S.editMask = null; S.maskUsed = false; S.localHeal = false; }
          } else S.formError = d.msg || "не загрузилось";
        } catch (e) { S.formError = "Ошибка загрузки: " + e.message; }
      }
      renderForm(); renderResult();
    })();
  }
  function onPaste(e) {
    if (!document.body.classList.contains("gen-mode") || !(["edit", "collage", "video"].includes(S.tab) ||
        (S.tab === "solutions" && solution?.kind === "edit"))) return;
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
      lineIcon("M12 16V3 M6 9l6-6 6 6 M3 15v6h18v-6"),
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
  function selectMaskTool(id) {
    if (PhotoDesk.busy()) return;
    if (PhotoDesk.pending() && id !== "heal") return;
    S.maskTool = id;
    S.panel = PhotoDesk.local() ? "retouch" : "ai";
    if (S.panel === "retouch" && S.refine) { S.refine = null; renderResult(); }
    S.localHeal = false;
    renderForm(); $("gen-form").scrollTop = 0; PhotoDesk.preview();
    const status = document.querySelector(".edit-mask-status");
    if (status) status.textContent = toolHint();
    const mask = document.querySelector(".edit-mask-canvas");
    if (mask) mask.style.opacity = PhotoDesk.local() ? "0" : ".42";
    updateEditToolbar();
    document.querySelectorAll("[data-mask-tool]").forEach(b => b.classList.toggle("on", b.dataset.maskTool === id));
  }
  function toolHint() {
    if (S.maskTool === "heal") return "Закрась дефект одним или несколькими мазками. Enter — восстановить, Esc — сбросить.";
    if (S.maskTool === "clone") return "Штамп без ИИ · Alt + клик по образцу, затем рисуй по месту замены.";
    if (S.maskTool === "wand") return "Нажимай на ткань, чтобы добавить смежные оттенки. Ластиком убери лишнее.";
    return S.maskUsed ? "Изменится только красная область. Проверь границы перед запуском." : "Закрась место правки. Без выделения модель может изменить весь кадр.";
  }
  function changeMaskSize(delta) {
    const range = document.querySelector(".edit-mask-size input[type=range]");
    if (!range) return;
    range.value = String(Math.max(Number(range.min), Math.min(Number(range.max), Number(range.value) + delta)));
    range.dispatchEvent(new Event("input"));
  }
  function maskEditor(p) {
    const tools = PhotoDesk.rail(selectMaskTool);
    const image = h("img", { class: "edit-mask-image", src: p.url, alt: "Исходное фото", draggable: "false" });
    const canvas = h("canvas", { class: "edit-mask-canvas", title: "Рисуй по фото: красное — область изменения" });
    const stage = h("div", { class: "edit-mask-stage" }, image, canvas);
    const viewport = h("div", { class: "edit-mask-viewport" });
    const size = h("output", null, String(S.maskSize));
    const range = h("input", { type: "range", min: "8", max: "180", value: String(S.maskSize), oninput: () => { S.maskSize = Number(range.value); size.textContent = range.value; } });
    const ctx = canvas.getContext("2d", { willReadFrequently: false });
    const snapshot = document.createElement("canvas");
    const undo = [], redo = [];
    let drawing = null;
    let maskVersion = 0;
    function loadMask(url) {
      const version = ++maskVersion;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      canvas.dataset.loading = url ? "1" : "";
      if (!url) { showLayer(); return; }
      const old = new Image();
      old.onload = () => {
        if (version !== maskVersion) return;
        ctx.drawImage(old, 0, 0, canvas.width, canvas.height);
        canvas.dataset.loading = "";
        showLayer();
      };
      old.onerror = () => {
        if (version !== maskVersion) return;
        canvas.dataset.loading = "";
        status.textContent = "Не удалось восстановить выделение. Выдели участок заново.";
      };
      old.src = url;
    }
    const status = h("div", { class: "note edit-mask-status" });
    const layer = S.refine ? h("img",{class:"pd-full-layer",hidden:true,alt:"Слой модели до применения маски"}) : null;
    const result = layer ? h("canvas", {class:"pd-layer"}) : null;
    function showLayer() {
      if (!layer?.naturalWidth || !canvas.width) return;
      result.width = layer.naturalWidth; result.height = layer.naturalHeight;
      const c = result.getContext("2d");
      c.drawImage(layer,0,0);
      c.globalCompositeOperation = "destination-in";
      c.drawImage(canvas,0,0,result.width,result.height);
    }
    if (layer) {
      canvas.before(result,layer);
      layer.onload = showLayer;
      layer.onerror = () => { status.textContent="Слой больше недоступен. Вернись к новой ИИ-правке."; };
      layer.src = "/api/gen/edit-layer?id=" + encodeURIComponent(S.refine);
    }
    function syncStatus() {
      status.textContent = toolHint();
      showLayer();
    }
    function prepare() {
      const w = image.naturalWidth, ht = image.naturalHeight;
      if (!w || !ht || canvas.width === w && canvas.height === ht) return;
      canvas.width = w; canvas.height = ht;
      loadMask(S.editMask);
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
    const maskState = () => ({ image: S.editMask, used: S.maskUsed });
    function pushMaskUndo() {
      undo.push(maskState()); if (undo.length > 40) undo.shift();
      redo.length = 0; updateEditToolbar();
    }
    function restoreMask(state) {
      loadMask(state.image);
      S.editMask = state.used ? state.image : null; S.maskUsed = state.used; S.localHeal = false;
      syncStatus(); updateEditToolbar();
    }
    maskHistory = {
      canUndo: () => undo.length > 0, canRedo: () => redo.length > 0,
      undo: () => { if (!undo.length || drawing) return; redo.push(maskState()); restoreMask(undo.pop()); },
      redo: () => { if (!redo.length || drawing) return; undo.push(maskState()); restoreMask(redo.pop()); },
    };
    canvas.addEventListener("pointerdown", e => {
      if (e.button !== 0 || spacePan || S.panel !== "ai" || PhotoDesk.local() || !image.naturalWidth) return;
      prepare();
      if (canvas.dataset.loading) return;
      e.preventDefault(); canvas.setPointerCapture(e.pointerId); pushMaskUndo();
      const pt = point(e); drawing = { start: pt, last: pt };
      if (S.maskTool === "wand") { PhotoDesk.wand(image, ctx, pt); finish(); return; }
      if (S.maskTool === "rect") {
        snapshot.width = canvas.width; snapshot.height = canvas.height;
        snapshot.getContext("2d").drawImage(canvas, 0, 0);
      } else line(pt, pt);
    });
    canvas.addEventListener("pointermove", e => {
      if (!drawing) return;
      const pt = point(e);
      if (S.maskTool === "rect") {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(snapshot, 0, 0); ctx.fillStyle = "#ff3838";
        ctx.fillRect(Math.min(drawing.start.x, pt.x), Math.min(drawing.start.y, pt.y), Math.abs(pt.x - drawing.start.x), Math.abs(pt.y - drawing.start.y));
      } else line(drawing.last, pt);
      drawing.last = pt;
    });
    function finish() {
      if (!drawing) return;
      drawing = null; S.editMask = canvas.toDataURL("image/png"); S.maskUsed = true;
      syncStatus(); updateEditToolbar();
    }
    canvas.addEventListener("pointerup", finish);
    canvas.addEventListener("pointercancel", finish);
    function clearMask() {
      prepare(); pushMaskUndo(); loadMask(null);
      S.editMask = null; S.maskUsed = false; S.localHeal = false; syncStatus(); updateEditToolbar();
    }
    syncStatus();
    canvas.style.opacity = PhotoDesk.local() ? "0" : ".42";
    PhotoDesk.attach(p, image, canvas, stage, point, status, updateEditToolbar, () => spacePan);
    const editor = h("div", { class: "edit-mask-editor" },
      h("div", { class: "edit-source-title" }, h("b", null, "Исходное фото и маска"), h("span", null, p.w && p.h ? `${p.w}×${p.h}` : "большой предпросмотр")),
      h("div", { class: "row edit-mask-size" }, h("label", null, "Размер кисти [ ]"), range, size,
        h("button", { class: "btn-sm", type: "button", onclick: clearMask }, "Очистить маску")),
      h("div", { class:"pd-work" }, tools, viewport),
      h("div", { class:"pd-confirm", hidden:true },
        h("span", { id:"pd-count" }),
        h("button", { class:"r-btn", type:"button", onclick:()=>PhotoDesk.apply(true) }, "Сбросить · Esc"),
        h("button", { class:"r-btn", id:"pd-apply", type:"button", onclick:()=>PhotoDesk.apply(false) }, "✓ Восстановить · Enter")),
      h("div", { class: "row edit-preview-actions" },
        h("button", { class: "btn-sm", type: "button", onclick: () => openImageViewer(p.url, p.name) }, "🔍 Рассмотреть исходник"),
        h("button", { class: "btn-sm", type: "button", onclick: () => { S.photos = []; S.refine = S.reference = S.editMask = null; S.maskUsed = false; S.localHeal = false; resetEditHistory(); renderForm(); renderResult(); } }, "✕ Другое фото"),
        h("button", { class:"btn-sm", type:"button", onclick:() => selectMaskTool("heal") }, "Ретушь без ИИ")),
      status);
    attachWorkspaceZoom(viewport, stage, image);
    setTimeout(PhotoDesk.preview, 0);
    return editor;
  }
  function blockPhotos(num, opts) {
    const { drop, input } = dropZone(opts.multi, opts.max);
    const thumbs = h("div", { class: "thumbs" });
    S.photos.forEach((p, i) => thumbs.append(thumb(p, i, idx => {
      S.photos.splice(idx, 1);
      if (S.tab === "edit") { S.editMask = null; S.maskUsed = false; S.localHeal = false; }
      if (opts.onRemove) opts.onRemove();
      renderForm();
      if (S.tab === "solutions") renderResult();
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
      if (!optsMp.some(([v]) => v === mpVal)) optsMp.push([mpVal, `Из шаблона — ${mpVal} Мп`]);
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
    const area = textArea(() => supported ? (S.negative || (S.tab === "t2i" && S.civitai ? "" : e.default_negative) || "") : "", v => { S.negative = v; },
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
    if (e.steps && e.family !== "ideogram") {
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
    return h("div", { class: "gen-actions" }, go, running ? h("button", { class: "btn-tutor btn-stop-gen", type: "button", onclick: stopJob }, "■ Стоп") : null);
  }
  function updateActions() {
    // кнопки перерисовываются с формой; при смене состояния задачи — точечно
    const box = document.querySelector("#gen-form .gen-actions"); if (!box) return;
    const running = S.job && (S.job.state === "queued" || S.job.state === "running");
    const go = box.querySelector(".btn-gen");
    if (go) go.disabled = !!running || (S.tab === "solutions" && !canCreateSolution());
    const stop = box.querySelector(".btn-stop-gen");
    if (running && !stop) box.append(h("button", { class: "btn-tutor btn-stop-gen", type: "button", onclick: stopJob }, "■ Стоп"));
    if (!running && stop) stop.remove();
  }

  // Решения используют отдельный черновик, не меняя текст обычного конструктора.
  let catalog, solution, loadingSolutions = false, variants = [];
  // Только для текущего окна. Черновики не входят в параметры JSON v1.
  const sceneDrafts = new Map();
  const sceneText = p => sceneDrafts.get(p.id) ?? "";
  function canCreateSolution() {
    return S.schema?.comfy_installed !== false && S.schema?.engines.some(e => e.id === solution?.engine && e.available)
      && (solution.kind !== "edit" || S.photos.length > 0);
  }
  async function refreshSolutionModels(id) {
    await loadSchema();
    if (S.tab !== "solutions" || !solution || !catalog) return;
    if (id && catalog.recipes[solution.id].engines.includes(id)) solution.engine = id;
    await loadSolutions();
  }
  const newSeed = () => Math.floor(Math.random() * 2147483648);
  const solutionButton = (label, onclick, on = false) => h("button", {
    type: "button", class: "chip" + (on ? " on" : ""), onclick }, label);
  function solutionError(e) {
    S.formError = e.message;
    renderForm();
    $("gen-form").querySelector(".form-error")?.scrollIntoView({ block: "nearest" });
  }
  async function loadSolutions() {
    if (loadingSolutions) return;
    loadingSolutions = true;
    try {
      catalog = await api("x/ready/solutions");
      const data = await api("x/prompts/list?adult=0");
      variants = data.list.filter(t => t.opts?.solution);
    } catch (e) { S.formError = e.message; }
    loadingSolutions = false;
    if (S.tab === "solutions") { renderForm(); renderResult(); }
  }
  function defaults(id) {
    const r = catalog.recipes[id];
    const engine = r.engines.find(key => S.schema.engines.some(e => e.id === key && e.available));
    const p = { id, version: 1, engine: engine || r.engines[0], kind: r.modes[0], strength: 65, seed: 421 };
    for (const key of Object.keys(catalog.groups)) p[key] = "auto";
    p.light = "neon";
    return p;
  }
  async function restoreSolution(sp, replacePhoto = false) {
    try {
      const data = await api("x/ready/export", sp.solution);
      if (["queued", "running"].includes(S.job?.state)) throw Error("Дождись завершения текущей работы.");
      solution = data.parameters;
      sceneDrafts.set(solution.id, sp.description ?? "");
      switchTab("solutions");
      if (!replacePhoto && solution.kind === "edit" && sp.photos?.length) {
        const path = sp.photos[0];
        S.photos = [{ path, name: path.split(/[\\/]/).pop(), url: "/file?p=" + encodeURIComponent(path) }];
      }
      renderForm();
      focusBlock(replacePhoto ? "gb-photos" : "sol-example");
      return true;
    } catch (e) { solutionError(e); }
  }
  async function importSolution(file) {
    if (!file) return;
    try {
      if (file.size > 32768) throw Error("Файл решения должен быть меньше 32 КБ.");
      const data = await api("x/ready/import", JSON.parse(await file.text()));
      const restored = await restoreSolution({ solution: data.parameters });
      if (restored && S.tutor) S.tutor.imported = true;
    } catch (e) { solutionError(e instanceof SyntaxError ? Error("Нужен файл решения JSON версии 1.") : e); }
  }
  async function exportSolution(p) {
    try {
      const data = await api("x/ready/export", p);
      const href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      h("a", { href, download: p.id + "-" + p.seed + ".json" }).click();
      if (S.tutor) S.tutor.exported = true;
      setTimeout(() => URL.revokeObjectURL(href), 30000);
    } catch (e) { solutionError(e); }
  }
  async function saveSolution(p) {
    const name = prompt("Название варианта", catalog.recipes[p.id].title);
    if (!name?.trim()) return;
    try {
      await api("x/prompts/save", { name, kind: p.kind, engine: p.engine, prompt: sceneText(p),
        opts: { solution: p } });
      await loadSolutions();
    } catch (e) { solutionError(e); }
  }
  function formSolutions(f, next) {
    if (!catalog) {
      if (S.formError) f.append(solutionButton("Повторить загрузку", () => { S.formError = ""; loadSolutions(); }));
      else { f.append(h("div", { class: "note" }, "Загружаю решения…")); loadSolutions(); }
      return;
    }
    const p = solution ||= defaults("action");
    const recipe = catalog.recipes[p.id];
    const refresh = () => { S.formError = ""; renderForm(); };
    const cards = h("div", { class: "sol-cards" });
    for (const [id, r] of Object.entries(catalog.recipes)) {
      cards.append(h("button", { type: "button", "aria-pressed": String(id === p.id),
        onclick: () => { if (p.id !== id) { solution = defaults(id); refresh(); renderResult(); } } },
        h("img", { alt: "", src: "/demo/" + r.preview }),
        h("b", null, r.title), h("small", null, r.modes.length > 1 ? "Текст или фото" : "По фото"),
        h("small", null, id === "action" ? "Ideogram 4.6" : "Animagine XL 4.0")));
    }
    const file = h("input", { type: "file", hidden: true, accept: ".json", onchange: () => importSolution(file.files[0]) });
    const saved = h("div", { class: "chips" }, file, solutionButton("Импорт решения (.json)", () => file.click()));
    for (const t of variants) saved.append(solutionButton("★ " + t.name, () => restoreSolution({ solution: t.opts.solution, description: t.prompt })));
    f.append(block("sol-example", next(), "✦", "Выбери решение", "Примеры по фото",
      [cards, h("small", null, "В примерах — один исходник, неон, сила 65%, зерно 421"), saved]));
    if (recipe.modes.length > 1) f.append(h("div", { class: "chips" }, recipe.modes.map(mode =>
      solutionButton(mode === "edit" ? "По фото" : "По описанию", () => { p.kind = mode; refresh(); renderResult(); }, p.kind === mode))));
    if (p.kind === "edit") {
      f.append(blockPhotos(next(), { title: "Исходное фото", why: "Оригинал сохранится" }));
      if (!S.photos.length) f.append(solutionButton("Взять кота из примера", async () => {
        try {
          const response = await fetch(MODEL_WORK.image);
          if (!response.ok) throw Error("Демо-фото недоступно. Выбери свой снимок.");
          const photo = await response.blob();
          if (S.tab === "solutions" && solution === p && p.kind === "edit" && !S.photos.length)
            uploadFiles([new File([photo], "demo-cat.jpg", { type: "image/jpeg" })], false, 1);
        } catch (e) { solutionError(e); }
      }));
      const value = h("b", null, p.strength + "%");
      f.append(h("label", { class: "sol-range" }, "Сила изменения", h("input", { type: "range", min: 0, max: 100,
        value: p.strength, oninput: e => { p.strength = Number(e.target.value); value.textContent = p.strength + "%"; } }), value));
    }
    const ta = textArea(() => sceneText(p), v => sceneDrafts.set(p.id, v), "Добавь детали своими словами", true);
    ta.maxLength = 1500;
    const options = h("div", { class: "sol-options" }, ta,
      h("small", null, "Пример · " + (p.id === "urban" && p.kind === "edit" ? "Герой фото на фоне небоскрёбов" : recipe.example)));
    for (const [key, [title, choices]] of Object.entries(catalog.groups)) {
      const row = h("div", { class: "chips" }, h("b", null, title));
      for (const [id, [label]] of Object.entries({ auto: ["Авто"], ...choices })) {
        const btn = solutionButton(label, () => { p[key] = id; refresh(); }, p[key] === id);
        btn.setAttribute("aria-pressed", String(p[key] === id));
        row.append(btn);
      }
      options.append(row);
    }
    options.append(h("small", null, "Поза и сходство приблизительны. Для точной позы нужен контроль скелета или референс."));
    f.append(block("sol-options", next(), "🎨", "Детали кадра", "По желанию", options));
    const models = h("div", { class: "chips" });
    for (const id of recipe.engines) {
      const e = S.schema.engines.find(m => m.id === id);
      if (!e) continue;
      const size = catalog.missing_bytes[id];
      models.append(solutionButton(e.name + (e.available ? " ✓" : " · скачать " + (size / 1073741824).toFixed(size >= 10737418240 ? 0 : 1) + " ГБ"),
        () => { p.engine = id; refresh(); }, p.engine === id));
    }
    const installed = S.schema.comfy_installed !== false;
    const ready = installed && S.schema.engines.some(e => e.id === p.engine && e.available);
    if (window.GenExt) models.append(solutionButton(ready ? "Модели и папка" : "＋ Добавить модель",
      () => GenExt.openModels(p.kind, { ids: recipe.engines, selected: p.engine })));
    const note = !installed ? "Нужен ComfyUI. В «Добавить модель» подключи свою папку Portable или открой «Функции» и скачай ComfyUI. Размеры моделей указаны отдельно."
      : ready ? (p.engine === "ideogram" ? "Можно писать по-русски." : "Для этой модели лучше короткие английские теги. Русский текст сохранится.")
      : "Нет файлов выбранной модели. Выбери вариант с ✓ или открой «Добавить модель».";
    f.append(block("sol-engine", next(), "🧠", "Модель", "Локально", [models, h("small", null, note),
      h("div", { class: "chips" }, solutionButton("Зерно " + p.seed + " · сменить", () => { p.seed = newSeed(); refresh(); }),
        solutionButton("Сохранить вариант", () => saveSolution(p)), solutionButton("Экспорт JSON", () => exportSolution(p))),
      h("small", null, "Файл содержит настройки без фото и личного текста. Локальный вариант сохраняет текст.")]));
    const actions = actionsBlock("Создать кадр");
    actions.id = "sol-create";
    actions.querySelector(".btn-gen").disabled ||= !canCreateSolution();
    if (!ready) actions.append(solutionButton("Выбрать модель", () => focusBlock("sol-engine")));
    else if (p.kind === "edit" && !S.photos.length)
      actions.append(solutionButton("Добавить фото", () => $("gb-photos").querySelector("input[type=file]").click()));
    f.append(actions);
  }

  /* ---- вкладка: картинка по описанию ---- */
  function templateNotice(c, e) {
    const same = c.engine && c.engine === e.id && e.available;
    const origin = [c.base, c.model].filter(Boolean).join(" · ") || "модель не указана";
    const notes = [];
    if (c.lora) notes.push("LoRA автора не подключены.");
    if (c.inpaint) notes.push("Для оригинала использовалась маска.");
    if (c.upscale) notes.push("Увеличение изображения не повторяется.");
    if (c.seed_missing) notes.push("Автор не указал зерно.");
    if (e.family === "ideogram") notes.push("Ideogram использует Euler, 12 шагов, без CFG и негативного промпта.");
    else if (e.family === "sdxl") notes.push(`Сэмплер автора — ${[c.sampler,c.scheduler].filter(Boolean).join(" / ") || "не указан"}. Здесь — ${c.local_sampler || "по умолчанию"}.`);
    else notes.push("Сэмплер задаёт выбранная модель.");
    if (S.mp > e.max_mp) notes.push(`Размер ограничен до ${e.max_mp} Мп.`);
    return h("div", { class: "gb", id: "cv-applied" },
      h("b", null, same ? "Модель автора выбрана" : "Приблизительный результат · модель автора не подтверждена"),
      h("div", null, `Civitai #${c.id} · ${origin} → ${e.name || "выбери модель"}`),
      h("div", null, notes.join(" ")),
      h("button", { type:"button", class:"btn-sm", onclick: () => { S.civitai = null; renderForm(); } }, "Отключить размер и сэмплер автора"));
  }

  function formT2i(f, next) {
    const e = eng() || {};
    if (S.civitai) f.append(templateNotice(S.civitai, e));
    f.append(blockEngine(next(), "t2i"));
    const anime = e.family === "sdxl";
    const placeholder = S.adult ? (anime ? PLACEHOLDER_T2I_ANIME_ADULT : PLACEHOLDER_T2I_ADULT) : (anime ? PLACEHOLDER_T2I_ANIME : PLACEHOLDER_T2I);
    const area = textArea(() => S.prompt, v => { S.prompt = v; }, placeholder);
    f.append(block("gb-prompt", next(), "📝", "Что нарисовать", "тема и описание",
      h("div", null, GenTopics.panel(S,h,area,e.family,() => switchTab("lab")), area, promptTools()), anime ? HINT_T2I_ANIME : HINT_T2I));
    f.append(blockNegative(next()));
    f.append(blockSize(next()));
    f.append(blockAdvanced());
    f.append(actionsBlock("✨ Сгенерировать"));
    if (e.prompt_tip) f.append(h("div", { class: "note", style: "max-width:46rem;margin:0 auto 12px" }, "💡 " + e.name + ": " + e.prompt_tip));
  }

  /* ---- вкладка: править фото ---- */
  function formEdit(f, next) {
    $("gen-view").dataset.photoPanel = S.panel;
    const changePanel = panel => {
      if (PhotoDesk.busy() || PhotoDesk.pending()) return;
      if (panel !== "ai" && S.refine) { S.refine = null; renderResult(); }
      if (S.view || S.job) { S.view = S.job = null; renderResult(); }
      if (panel === "retouch" || panel === "ai") selectMaskTool(panel === "retouch" ? "heal" : "brush");
      else {
        S.panel = panel; renderForm(); f.scrollTop = 0;
        PhotoDesk.preview();
      }
    };
    const command = (label, fn, on = false) => h("button", { type:"button", class:"chip" + (on ? " on" : ""), onclick:fn }, label);
    f.append(h("div", { class:"pd-tabs" }, [["retouch","Ретушь"],["color","Цвет"],["crop","Кадр"],["ai","ИИ-правка"]]
      .map(([id,label]) => command(label, () => changePanel(id), S.panel === id))));
    if (S.panel === "retouch" || PhotoDesk.hasPatch() || S.tutor) {
      const save = h("button", { type:"button", class:"btn-gen", id:"pd-save", disabled:!PhotoDesk.hasPatch() || PhotoDesk.busy(),
        onclick:() => run({ kind:"edit", localHeal:true, patch:PhotoDesk.patch(), photos:[S.photos[0].path],
          adult:S.adult, prompt:"Ретушь кистью без ИИ" }) }, "Сохранить копию");
      const before = command("Удерживай для сравнения", () => {});
      before.onpointerdown = e => { before.setPointerCapture(e.pointerId); $("gen-result").classList.add("pd-before"); };
      before.onlostpointercapture = () => $("gen-result").classList.remove("pd-before");
      f.append(block("pd-local", next(), "", "Ретушь без ИИ", "", [
        h("div", { class:"chips" }, command("Восстановление", () => selectMaskTool("heal"), S.maskTool === "heal"),
          command("Штамп", () => selectMaskTool("clone"), S.maskTool === "clone")),
        h("div", { class:"note" }, "J · Закрась дефект, проверь выделение и нажми Enter. Для штампа S задай образец через Alt + клик."),
        before, save, h("small", {class:"note"}, "После сохранения нажми «Править дальше», чтобы продолжить на копии.")]));
    }
    if (S.panel === "retouch" && !S.tutor) return;
    // быстрые улучшения
    const quick = h("div", { class: "chips" });
    for (const p of S.schema.color_presets) {
      if (!p.id) continue;
      quick.append(h("button", { class: "chip" + (isPreset(p) ? " on" : ""), type: "button", title: "Без нейросети, 2 секунды", onclick: () => runColorPreset(p) }, p.name));
    }
    const lab = h("div", { id:"gb-colorlab", oninput:() => PhotoDesk.preview(), onchange:() => PhotoDesk.preview() },
      h("div", { class:"note" }, "Предпросмотр на холсте · сохранение в полном разрешении"));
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
    if (S.panel === "color" || S.tutor) {
      f.append(block("gb-quick", next(), "", "Проявка", "", quickBody));
      PhotoDesk.preview();
    }
    if (S.panel === "color" && !S.tutor) return;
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
    if (S.panel === "crop" || S.tutor) f.append(block("pd-crop", next(), "", "Поворот и кадрирование", "", geometry,
      "Обрезка симметричная по центру. Каждая операция создаёт копию."));
    if (S.panel === "crop" && !S.tutor) return;
    if (S.refine) {
      f.append(block("pd-refine", next(), "", "Уточнить границы", "", [
        PhotoDesk.peekButton(),
        h("div",{class:"note"},"Если на полном слое деталь целая, открой её кистью. Если и там есть дефект, измени запрос и запусти новую правку."),
        h("div", {class:"note"}, "Кисть открывает больше готового слоя, ластик возвращает оригинал. Модель повторно не запускается."),
        command("Новая ИИ-правка", () => { S.refine = null; renderForm(); renderResult(); })]),
        actionsBlock("Сохранить границы без ИИ"));
      return;
    }
    // нейросеть
    const isSdxl = (eng() || {}).family === "sdxl";
    const area = textArea(() => S.prompt, v => { S.prompt = v; S.localHeal = false; }, S.adult ? PLACEHOLDER_EDIT_ADULT : (isSdxl ? PLACEHOLDER_RESTYLE : PLACEHOLDER_EDIT));
    const recipes = h("div", { class: "chips gx-edit-recipes" });
    for (const [name, prompt, type] of (S.adult ? EDIT_PRESETS_ADULT : EDIT_PRESETS)) {
      recipes.append(command(name, () => {
        delete S.topics.edit;
        S.prompt = prompt; S.maskRequired = type === "clothes"; S.magicEdit = false; S.recompose=false;
        if (S.maskRequired) { S.editMask = null; S.maskUsed = false; renderResult(); }
        selectMaskTool(S.maskRequired ? "wand" : "brush");
      }));
    }
    const examples = h("details", {class:"pd-examples"}, h("summary",null,"Проверенные сценарии Ideogram"));
    for (const [label,prompt,hint,masked] of PhotoDesk.examples) {
      examples.append(command(label, () => {
        if (!masked && S.maskUsed) {
          S.formError="Этот сценарий меняет композицию. Нажми «Весь кадр», чтобы снять выделение, затем выбери сценарий.";
          renderForm(); $("gen-form").scrollTop=0; return;
        }
        delete S.topics.edit;
        S.formError=""; S.prompt=prompt; S.maskRequired=masked; S.recompose=!masked;
        S.focusEdit=true; S.magicEdit=false; S.seed="421"; S.reference=null;
        selectMaskTool("brush");
      },S.prompt===prompt),h("div",{class:"note"},hint));
    }
    const example = PhotoDesk.examples.find(([,prompt])=>prompt===S.prompt);
    const options = h("div", {class:"pd-ai"}, h("div",{class:"chips"},
      command("Заменить", () => { S.maskRequired = true; selectMaskTool("brush"); }, S.maskRequired),
      command("Удалить с ИИ", () => { S.maskRequired = true; S.magicEdit = false;
        delete S.topics.edit;
        S.prompt = "Удали объект в выделенной области. Продолжи естественную текстуру фона без новых предметов."; selectMaskTool("brush"); }),
      command("Весь кадр", () => { S.formError=""; S.maskRequired = false; S.maskUsed = false; S.editMask = null; renderResult(); renderForm(); })),
      eng()?.family==="ideogram" && !S.refine ? examples : null,
      example ? h("div",{class:"note"},example[2]) : null,
      h("div", {class:"note"}, "Выдели место для всей правки с запасом. Для очков — оба глаза и дужки. При смене позы — старое и новое положение руки до кончиков пальцев. За границей маски фото останется прежним."),
      recipes, GenTopics.panel(S,h,area,eng()?.family), area, PhotoDesk.poseHint(area));
    if (S.maskTool === "wand") options.append(h("label", {class:"note"}, "Допуск цвета",
      h("input",{type:"range",min:10,max:145,value:S.tolerance,oninput:e=>{ S.tolerance = +e.target.value; }})));
    if (eng()?.family === "ideogram") {
      options.append(h("label", {class:"note"}, h("input",{type:"checkbox",checked:S.focusEdit !== false,
        onchange:e=>{S.focusEdit=e.target.checked;}}), " Увеличивать область выделения для ИИ"),
        h("label",{class:"note"},h("input",{type:"checkbox",checked:S.recompose,
          onchange:e=>{S.recompose=e.target.checked;}}), " Свободная композиция без маски · для смены позы и крупных объектов. Может изменить весь кадр."));
      const ref = h("input", { type:"file", hidden:true, accept:"image/png,image/jpeg,image/webp", onchange:() => uploadPhoto(ref.files,true) });
      options.append(ref, S.reference ? h("div", { class:"chips" }, h("img", { width:52, src:S.reference.url, alt:"Образец" }),
        command("Убрать образец", () => { S.reference = null; renderForm(); })) : command("＋ Фото-образец", () => ref.click()));
    }
    options.append(promptTools());
    f.append(block("gb-ai", next(), "", "Что изменить", "", options));
    if (eng()?.negative) f.append(blockNegative(next()));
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
    f.append(actionsBlock("Применить ИИ-правку"));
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
    f.append(h("div", { class: "note warn-note", style: "max-width:46rem;margin:0 auto 12px" }, "⏱ Ролик считается около 40–45 минут. Компьютер в это время можно не трогать: вкладку «Студия» можно закрыть — задача дойдёт до конца, результат появится в «Моих работах»."));
    f.append(actionsBlock("🎬 Сделать видео"));
  }

  /* ---------- запуск ---------- */
  function spec() {
    if (S.tab === "solutions") return { solution: { ...solution }, description: sceneText(solution), kind: solution.kind,
      photos: solution.kind === "edit" ? S.photos.map(p => p.path) : [] };
    const base = { kind: S.tab, engine: S.engine, prompt: S.prompt.trim(), seed: S.seed ? Number(S.seed) : null, photos: S.photos.map(p => p.path), adult: S.adult };
    const e = eng() || {};
    if (S.tab === "t2i") Object.assign(base, { ratio: S.ratio, mp: S.mp == null ? (e.default_mp || 1) : S.mp, count: S.count, negative: S.negative, magic: S.magic, steps: S.steps || null, cfg: S.cfg || null });
    if (S.tab === "t2i" && S.civitai) {
      base.civitai = S.civitai;
      if (S.seed && !Number.isSafeInteger(Number(S.seed))) base.seed = S.seed;
      if (e.family === "ideogram") Object.assign(base, {steps:12, cfg:null});
    }
    if (S.tab === "edit") Object.assign(base, { magic: S.magicEdit, keep: S.keep, denoise: S.denoise, negative: S.negative, steps: S.steps || null,
      focusEdit:S.focusEdit !== false, recompose:!!S.recompose && !S.maskUsed,
      mask: S.maskUsed && S.editMask ? S.editMask : null, maskRequired:S.maskRequired || S.maskUsed || /^поменяй одежду на/i.test(base.prompt), localHeal: S.localHeal });
    if (S.tab === "t2i" || S.tab === "edit") {
      const {prompt, topic, maskRequired} = GenTopics.compile(S,e.family);
      if (topic) Object.assign(base,{prompt,topic});
      if (maskRequired) base.maskRequired = true;
    }
    if (S.tab === "edit" && S.reference && e.family === "ideogram") base.photos.push(S.reference.path);
    if (S.tab === "edit" && S.refine) base.refine = S.refine;
    if (S.tab === "collage") { base.prompt = ""; base.collage = Object.assign({}, S.collage); }   // заголовок коллажа — в collage.title
    if (S.tab === "video") base.engine = "wan";
    return base;
  }
  async function run(specObj) {
    if (S.job && (S.job.state === "queued" || S.job.state === "running")) return null;
    let sp = specObj || spec();
    if (S.tab === "edit" && PhotoDesk.pending()) return null;
    if (S.tab === "edit" && !sp.localHeal && PhotoDesk.hasPatch()) {
      S.formError = "Сначала сохрани ретушь и нажми «Править дальше» на копии.";
      selectMaskTool("heal"); return null;
    }
    if (sp.kind === "edit" && !sp.localHeal && sp.maskRequired && !sp.mask) {
      S.formError = "Выдели место правки на фото кистью или по цвету."; renderForm(); $("gen-form").scrollTop = 0; return null;
    }
    if (S.tab === "edit" && sp.kind === "edit" && sp.mask && !sp.refine && !sp.localHeal) {
      const warning = PhotoDesk.maskWarning(sp.prompt);
      if (warning && !window.confirm(warning + "\n\nПродолжить с текущим выделением? Отмена вернёт к маске.")) return null;
    }
    const historyBefore = S.tab === "edit" && ["edit", "color"].includes(sp.kind) ? editSnapshot() : null;
    let r;
    try { r = await api("run", sp); }
    catch (e) { S.formError = e.message || "не запустилось"; renderForm(); $("gen-form").scrollTop = 0; return null; }
    if (!r.ok) { S.formError = r.msg || "не запустилось"; renderForm(); if (S.tutor) renderTutor(); return null; }
    S.formError = ""; S.lastSpec = sp; S.view = null; S.activeFile = 0; S.compare = true;
    if (historyBefore) { editUndo.push(historyBefore); if (editUndo.length > 50) editUndo.shift(); editRedo = []; }
    S.job = { id: r.id, kind: sp.kind, title: sp.prompt || (sp.collage || {}).title || "", state: "queued", text: "Ставлю в очередь…", files: [], notes: [], step: 0, max: 0, total: 1, current: 1 };
    startJobPoll(); renderResult(); renderForm();
    if (S.tutor) renderTutor();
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
      const d = S.tutor?.practice;
      if (d?.pending?.id === j.id) {
        if (j.state === "done" && j.files?.length)
          d.results[d.pending.key] = { prompt: d.pending.prompt, file: j.files[0] };
        d.pending = null;
      }
      renderResult(); loadGallery(); renderForm();
      if (S.tutor) renderTutor();
    }
  }
  async function pollPreview() {
    const img = document.querySelector("#gen-result img.wip");
    if (!img || !S.job || !S.job.preview) return;
    img.src = `/api/gen/preview?id=${encodeURIComponent(S.job.id)}&t=${S.job.preview_t || Date.now()}`;
  }

  /* ---------- рабочая область редактора: история и масштаб ---------- */
  function resetEditHistory() {
    editUndo = []; editRedo = []; maskHistory = null;
    updateEditToolbar();
  }
  function editSnapshot() {
    return JSON.parse(JSON.stringify({ photos: S.photos, job: S.job, view: S.view, prompt: S.prompt, color: S.color,
      transform: S.transform, editMask: S.editMask, maskUsed: S.maskUsed, localHeal: S.localHeal,
      activeFile: S.activeFile, compare: S.compare, editTopic:S.topics.edit || null }));
  }
  function restoreEditSnapshot(snap) {
    endJobPoll();
    const {editTopic,...state} = snap;
    Object.assign(S, state);
    S.topics.edit = editTopic?.id === "hentai" && !S.adult ? null : editTopic;
    renderForm(); renderResult();
  }
  function resultHasBefore() {
    return !!(S.job && S.job.before || S.view && S.view.spec && S.view.spec.photos && S.view.spec.photos.length);
  }
  function undoEdit() {
    if (S.tab !== "edit" || S.job && ["queued", "running"].includes(S.job.state)) return;
    const resultVisible = !!(S.job && S.job.state === "done" || S.view);
    if (!resultVisible && S.panel === "retouch" && PhotoDesk.undo(false)) return;
    if (!resultVisible && S.panel === "ai" && maskHistory && maskHistory.canUndo()) { maskHistory.undo(); return; }
    if (editUndo.length) { editRedo.push(editSnapshot()); restoreEditSnapshot(editUndo.pop()); return; }
    if (resultVisible && resultHasBefore()) {
      editRedo.push(editSnapshot());
      stepBack(S.job, S.view);
    }
  }
  function redoEdit() {
    if (S.tab !== "edit" || S.job && ["queued", "running"].includes(S.job.state)) return;
    const resultVisible = !!(S.job && S.job.state === "done" || S.view);
    if (!resultVisible && S.panel === "retouch" && PhotoDesk.undo(true)) return;
    if (!resultVisible && S.panel === "ai" && maskHistory && maskHistory.canRedo()) { maskHistory.redo(); return; }
    if (editRedo.length) { editUndo.push(editSnapshot()); restoreEditSnapshot(editRedo.pop()); }
  }
  function updateEditToolbar() {
    const undoBtn = $("edit-undo"), redoBtn = $("edit-redo");
    const active = !!(S.job && ["queued", "running"].includes(S.job.state));
    const resultVisible = !!(S.job?.state === "done" || S.view);
    const history = redo => S.panel === "retouch" ? window.PhotoDesk?.can(redo) :
      S.panel === "ai" && maskHistory && (redo ? maskHistory.canRedo() : maskHistory.canUndo());
    if (undoBtn) undoBtn.disabled = active || !(history(false) || editUndo.length || resultVisible && resultHasBefore());
    if (redoBtn) redoBtn.disabled = active || !(history(true) || editRedo.length);
    const pending = window.PhotoDesk?.pending();
    if ($("pd-save")) $("pd-save").disabled = active || !PhotoDesk.hasPatch() || !!pending;
    const confirm = document.querySelector(".pd-confirm");
    if (confirm) {
      confirm.hidden = !pending;
      $("pd-count").textContent = "Мазков · " + (pending || 0);
      document.querySelectorAll(".pd-tabs button,.pd-rail button,#pd-local .chip").forEach(b=>b.disabled=!!pending || active);
    }
    const label = $("edit-zoom-value");
    if (label) label.textContent = workspaceZoom ? Math.round(workspaceZoom.getZoom() * 100) + "%" : "—";
    for (const id of ["edit-zoom-out", "edit-zoom-in", "edit-zoom-fit", "edit-zoom-100"]) {
      const b = $(id); if (b) b.disabled = !workspaceZoom;
    }
  }
  function editWorkspaceBar() {
    return h("div", { class: "edit-workspace-bar" },
      h("b", null, "Рабочая область"),
      h("button", { id: "edit-undo", class: "r-btn", type: "button", title: "Отменить действие (Ctrl+Z)", onclick: undoEdit }, "↶ Отменить"),
      h("button", { id: "edit-redo", class: "r-btn", type: "button", title: "Повторить действие (Ctrl+Shift+Z или Ctrl+Y)", onclick: redoEdit }, "↷ Повторить"),
      h("span", { class: "spacer" }),
      h("button", { id: "edit-zoom-out", class: "r-btn", type: "button", title: "Уменьшить (Ctrl+−)", onclick: () => workspaceZoom && workspaceZoom.zoomBy(1 / 1.25) }, "−"),
      h("span", { id: "edit-zoom-value", class: "edit-zoom-value" }, "—"),
      h("button", { id: "edit-zoom-in", class: "r-btn", type: "button", title: "Увеличить (Ctrl++)", onclick: () => workspaceZoom && workspaceZoom.zoomBy(1.25) }, "+"),
      h("button", { id: "edit-zoom-fit", class: "r-btn", type: "button", title: "Вписать в окно (Ctrl+0)", onclick: () => workspaceZoom && workspaceZoom.fit() }, "По размеру"),
      h("button", { id: "edit-zoom-100", class: "r-btn", type: "button", title: "Фактический размер (Ctrl+1)", onclick: () => workspaceZoom && workspaceZoom.setZoom(1) }, "1:1"));
  }
  function renderEditWorkspace(body, foot) {
    body.classList.add("edit-source");
    if (!S.photos.length) {
      const { drop, input } = dropZone(false, 1);
      const empty = h("div", { class: "edit-empty", id: "gb-photos" },
        h("div", { class: "edit-empty-title" }, h("span", { class: "big" }, "🖼"), h("b", null, "Фото и область обработки")),
        drop, input,
        h("div", { class: "note" }, "После загрузки выбери J для ретуши или B для выделения под ИИ-правку."));
      if (S.hints) empty.append(h("div", { class: "note edit-photo-hint" }, "Один снимок за раз. Лучше всего подходят фото с хорошим светом и лицом крупно. Очень большие файлы программа сама уменьшит до ~1,3 Мп. Не стоит брать размытый снимок — ретушь не вернёт резкость."));
      body.append(empty);
      foot.append(h("div", { class: "r-status" }, h("span", { class: "dot", style: "background:var(--muted-2);animation:none" }), h("span", { class: "t" }, "Добавь фото в рабочую область")));
    } else {
      const editor = maskEditor(S.photos[0]); editor.id = "gb-photos";
      body.append(editor);
      foot.append(h("div", { class: "r-status ok" }, h("span", { class: "dot" }), h("span", { class: "t" }, "Фото загружено · отметь область правки или опиши изменение слева")));
    }
    foot.append(h("div", { class: "r-notes" }, "Ctrl + колесо · масштаб     Пробел · панорама     J · ретушь     S · штамп     B / W / R / E · выделение"));
  }
  function attachWorkspaceZoom(scroll, content, image) {
    const stage = h("div", { class: "workspace-zoom-stage" }, content);
    scroll.classList.add("zoom-scroll"); scroll.append(stage);
    content.classList.add("workspace-zoom-content");
    let zoom = 1, fitted = true, pan = null;
    const sourceImage = () => image || (content.tagName === "IMG" ? content : content.querySelector("img"));
    const apply = () => {
      const img = sourceImage(); if (!img || !img.naturalWidth) return;
      content.style.width = Math.max(1, Math.round(img.naturalWidth * zoom)) + "px";
      content.style.height = Math.max(1, Math.round(img.naturalHeight * zoom)) + "px";
      updateEditToolbar();
    };
    const center = () => {
      scroll.scrollLeft = (scroll.scrollWidth - scroll.clientWidth) / 2;
      scroll.scrollTop = (scroll.scrollHeight - scroll.clientHeight) / 2;
    };
    const fit = () => {
      const img = sourceImage(); if (!img || !img.naturalWidth || !scroll.clientWidth || !scroll.clientHeight) return;
      zoom = Math.max(0.02, Math.min(1, (scroll.clientWidth - 40) / img.naturalWidth, (scroll.clientHeight - 40) / img.naturalHeight));
      fitted = true; apply(); center();
    };
    const setZoom = (next, cx, cy) => {
      const img = sourceImage(); if (!img || !img.naturalWidth) return;
      next = Math.max(0.05, Math.min(8, next));
      const old = zoom, x = cx == null ? scroll.clientWidth / 2 : cx, y = cy == null ? scroll.clientHeight / 2 : cy;
      const px = scroll.scrollLeft + x, py = scroll.scrollTop + y;
      zoom = next; fitted = false; apply();
      scroll.scrollLeft = px * zoom / old - x; scroll.scrollTop = py * zoom / old - y;
    };
    workspaceZoom = { fit, setZoom, zoomBy: factor => setZoom(zoom * factor), getZoom: () => zoom };
    const img = sourceImage();
    if (img) {
      img.addEventListener("load", fit);
      if (img.complete) setTimeout(fit, 0);
    }
    scroll.addEventListener("wheel", e => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault(); const r = scroll.getBoundingClientRect();
      setZoom(zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15), e.clientX - r.left, e.clientY - r.top);
    }, { passive: false });
    scroll.addEventListener("pointerdown", e => {
      if (e.button !== 1 && !(spacePan && e.button === 0)) return;
      e.preventDefault(); pan = { x: e.clientX, y: e.clientY, left: scroll.scrollLeft, top: scroll.scrollTop };
      scroll.setPointerCapture(e.pointerId); scroll.classList.add("panning");
    });
    scroll.addEventListener("pointermove", e => {
      if (!pan) return;
      scroll.scrollLeft = pan.left - (e.clientX - pan.x); scroll.scrollTop = pan.top - (e.clientY - pan.y);
    });
    const stopPan = () => { pan = null; scroll.classList.remove("panning"); };
    scroll.addEventListener("pointerup", stopPan); scroll.addEventListener("pointercancel", stopPan);
    updateEditToolbar();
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
    if (S.tab === "shoot") return GenShoot.result(R);
    if (window.GenExt && GenExt.handles(S.tab) && !S.view) { GenExt.renderResult(R); return; }
    const body = h("div", { class: "r-body" }), foot = h("div", { class: "r-foot" });
    maskHistory = null; workspaceZoom = null;
    R.innerHTML = "";
    if (S.tab === "edit") R.append(editWorkspaceBar(), PhotoDesk.strip(openPhoto, files => uploadPhoto(files)));
    R.append(body, foot); updateEditToolbar();
    const j = S.job;
    if (j && ["queued", "running"].includes(j.state)) return renderJob(body, foot);
    if (j && j.state === "error") return renderError(body, foot, j);
    if (j && j.state === "stopped") return renderStopped(body, foot, j);
    if (j && j.state === "done" && j.files && j.files.length) return renderDone(body, foot, j.files, j.title, j, 0);
    if (S.view) return renderDone(body, foot, S.view.files.map(f => ({ path: f.path, url: f.url, name: (f.path || "").split(/[\\/]/).pop() })), S.view.title, null, 0, S.view);
    if (S.tab === "edit") return renderEditWorkspace(body, foot);
    if (S.tab === "solutions" && solution && catalog) {
      const recipe = catalog.recipes[solution.id];
      const photo = solution.kind === "edit" && S.photos[0];
      const image = h("img", { class: "r-img example-image", alt: "" });
      const caption = h("strong", { "aria-live": "polite" });
      const before = h("button", { class: "r-btn", type: "button", onclick: () => show(true) }, "До");
      const after = h("button", { class: "r-btn", type: "button", onclick: () => show(false) }, "После");
      function show(original) {
        image.src = original ? MODEL_WORK.image : "/demo/" + recipe.preview;
        caption.textContent = original ? "Пример · Исходное фото" : "Пример · " + recipe.title;
        image.alt = caption.textContent;
        before.setAttribute("aria-pressed", String(original));
        after.setAttribute("aria-pressed", String(!original));
      }
      body.append(image);
      if (photo) {
        image.src = photo.url;
        image.alt = "Исходное фото";
        foot.append(h("strong", null, "Исходное фото · " + photo.name));
      } else {
        show(false);
        foot.append(h("div", { class: "example-bar" }, caption, before, after));
      }
      return;
    }
    body.append(h("div", { class: "r-empty canvas-welcome" },
      lineIcon("M3 5h13v3 M21 12v8H3V5 M3 17l6-6 6 6 3-3 3 3 M20 2v6 M17 5h6"),
      h("b", null, "Здесь появится результат"),
      S.tab === "solutions" ? "Выбери пример и добавь своё фото или попробуй демо." :
      "Настрой параметры и запусти создание. Готовые файлы появятся в разделе «Мои работы»." ));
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
    if (S.tab === "edit" && isImg(f.path)) attachWorkspaceZoom(body, media);
    else body.append(media);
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
    if (S.tab === "edit" && (before || view && ["edit", "color"].includes(view.kind))) btns.append(h("button", { class: "r-btn", type: "button", title: "Вернуться к исходнику этого шага (Ctrl+Z); готовый файл останется на диске", onclick: undoEdit }, "↩ Шаг назад"));
    if (isImg(f.path)) btns.append(h("button", { class: "r-btn", type: "button", onclick: () => openImageViewer(f.url, f.name) }, "🔍 Приблизить"));
    if (before) btns.append(h("button", { class: "r-btn", type: "button", onclick: () => { S.compare = !S.compare; renderDone(body, foot, files, title, j, idx, view); } }, S.compare ? "Только результат" : "Сравнить до/после"));
    btns.append(h("a", { class: "r-btn", href: "/api/gen/download?p=" + encodeURIComponent(f.path), style: "text-decoration:none" }, "⬇ Скачать"));
    btns.append(h("button", { class: "r-btn", type: "button", title: "Открыть папку с работами", onclick: async () => { try { const d = await api("open", { path: f.path }); if (!d.ok) alert(d.msg || "Папку открыть не удалось"); } catch (e) { alert(e.message); } } }, "📁 Папка"));
    if (isImg(f.path)) {
      btns.append(h("button", { class: "r-btn", type: "button", title: "Взять этот файл как исходник для правки", onclick: () => sendTo("edit", f) }, "✏️ Править дальше"));
      btns.append(h("button", { class: "r-btn", type: "button", title: "Оживить этот кадр (видео Wan 2.2, ~40 мин)", onclick: () => sendTo("video", f) }, "🎬 Оживить"));
      btns.append(h("button", { class: "r-btn", type: "button", title: "Использовать в коллаже", onclick: () => sendTo("collage", f) }, "📇 В коллаж"));
    }
    if (j?.spec?.solution) btns.append(solutionButton("↻ Изменить", () => restoreSolution(j.spec)));
    const resultSpec = view?.spec || j?.spec;
    if (resultSpec?.solution) {
      if (resultSpec.kind === "edit") btns.append(solutionButton("↻ Другое фото", () => restoreSolution(resultSpec, true)));
      btns.append(solutionButton("Экспорт JSON", () => exportSolution(resultSpec.solution)));
    }
    if (S.tab === "edit" && j?.spec?.layer_id && S.lastSpec?.mask) btns.append(h("button", {
      class:"r-btn", type:"button", onclick:() => {
        S.panel = "ai"; S.refine = j.spec.layer_id; S.maskRequired = true;
        S.editMask = S.lastSpec.mask; S.maskUsed = true; S.maskTool = "brush";
        GenTopics.restore(S,j.spec,eng()?.family); S.job = S.view = null; S.formError = "";
        renderForm(); renderResult(); $("gen-form").scrollTop = 0;
      }
    }, "Уточнить границы"));
    if (j?.spec?.lab) btns.append(solutionButton("↻ Вернуть в конструктор", () => applySpec(j.spec)));
    if (S.lastSpec && j && !S.lastSpec.lab && !S.lastSpec.localHeal && !S.lastSpec.refine) btns.append(h("button", { class: "r-btn", type: "button", title: "Те же настройки, новая случайность", onclick: () => {
      const sp = { ...S.lastSpec, seed: null };
      if (sp.solution) sp.solution = { ...sp.solution, seed: newSeed() };
      S.job = null; run(sp);
    } }, "🎲 Ещё варианты"));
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
      if (savedSpec.solution) {
        facts.push((savedSpec.solution_title || savedSpec.solution.id) + " v" + savedSpec.solution.version);
        if (savedSpec.kind === "edit") facts.push("Сила " + savedSpec.solution.strength + "%");
      }
      if (modelName) facts.push("Модель: " + modelName);
      if (savedSpec.seed != null) facts.push("Зерно: " + savedSpec.seed);
      if (savedSpec.mask_used) facts.push(savedSpec.edit_crop ? "Маска · увеличенный участок" : "Маска · весь кадр для модели");
      else if (savedSpec.recompose && model==="ideogram") facts.push("Свободная композиция");
      if (savedSpec.ratio) facts.push("Пропорции: " + savedSpec.ratio);
      if (savedSpec.steps) facts.push("Шаги: " + savedSpec.steps);
      if (facts.length) info.append(h("div", { class: "r-prompt-meta" }, facts.join(" · ")));
      foot.append(info);
    }
    if (j && j.notes && j.notes.length) foot.append(h("div", { class: "r-notes" }, "ℹ️ " + j.notes.join(" ")));
    if (j && j.caption) foot.append(h("div", { class: "r-caption", title: "Нейросеть переписала описание в свой внутренний формат" }, "📝 " + j.caption.slice(0, 600)));
  }
  function sendTo(tab, f) {
    S.refine = null;
    if (window.GenExt && GenExt._state) GenExt._state.batchOpen = false;
    S.tab = tab; S.job = null; S.view = null; S.photos = [{ path: f.path, url: f.url, name: f.name }]; S.prompt = ""; S.activeFile = 0;
    delete S.topics[tab];
    S.editMask = null; S.maskUsed = false; S.localHeal = false;
    if (tab === "edit") { S.magicEdit = false; S.reference = null; S.focusEdit=true; S.recompose=false; }
    renderTabs(); renderForm(); renderResult();
    setTimeout(() => focusBlock(tab === "video" ? "gb-motion" : "gb-ai"), 100);
  }
  function applySpec(sp) {
    if (!sp) return;
    S.refine = null;
    if (sp.solution) return restoreSolution(sp);
    if (sp.adult && !S.adult && !setAdult(true)) return;
    if (sp.kind !== "batch" && !sp.adult && S.adult) setAdult(false);
    if (sp.kind === "batch" && window.GenExt) { GenExt.applyBatchSpec(sp.batch || {}); return; }
    if (window.GenExt && GenExt._state) GenExt._state.batchOpen = false;
    if (sp.lab) {
      GenLab.restore(sp);
      return switchTab("lab");
    }
    S.tab = sp.kind || S.tab; S.job = null; S.view = null;
    S.civitai = sp.kind === "t2i" ? sp.civitai || null : null;
    if (S.civitai) {
      Object.assign(S, { seed:"", steps:"", cfg:"", count:1, magic:false, mp:null, ratio:"1:1", negative:"", formError:"" });
      $("gen-form").scrollTop = 0;
    }
    if (sp.engine) S.engine = sp.engine;
    ensureEngine();
    if (S.civitai && !eng()?.available) S.engine = enginesFor("t2i").find(e => e.available)?.id || S.engine;
    const cap = S.tab === "t2i" ? "t2i" : (S.tab === "edit" ? "edit" : null);
    if (cap && S.schema && !enginesFor(cap).some(e => e.id === S.engine)) S.engine = (enginesFor(cap).find(e => e.available) || enginesFor(cap)[0] || {}).id || S.engine;
    if (cap) GenTopics.restore(S,sp,eng()?.family);
    else if (sp.prompt != null) S.prompt = sp.prompt;
    if (sp.negative != null) S.negative = sp.negative;
    if (sp.ratio) S.ratio = sp.ratio;
    if (sp.mp != null) S.mp = sp.mp;
    if (sp.count) S.count = sp.count;
    if (sp.seed != null) S.seed = String(sp.seed);
    if (sp.steps != null) S.steps = String(sp.steps);
    if (sp.cfg != null) S.cfg = String(sp.cfg);
    if (sp.keep != null) S.keep = sp.keep;
    if (sp.kind === "edit") { S.focusEdit=sp.focusEdit !== false; S.recompose=!!sp.recompose; }
    if (sp.denoise != null) S.denoise = sp.denoise;
    if (S.tab === "edit") {
      S.localHeal = false;
      S.maskRequired = !!(sp.maskRequired || sp.mask_used);
      S.panel = sp.localHeal ? "retouch" : "ai";
      S.maskTool = sp.localHeal ? "heal" : "brush";
      S.reference = sp.photos?.[1] ? { path:sp.photos[1], url:"/file?p=" + encodeURIComponent(sp.photos[1]) } : null;
    }
    if (sp.magic != null) { if (S.tab === "edit") S.magicEdit = !!sp.magic; else S.magic = !!sp.magic; }
    if (sp.collage) S.collage = Object.assign({}, S.collage, sp.collage);
    if (sp.color) S.color = Object.assign({}, S.color, sp.color);
    if (sp.photos && sp.photos.length) {
      S.photos = (sp.kind === "edit" ? sp.photos.slice(0, 1) : sp.photos).map(p => ({ path: p, url: "/file?p=" + encodeURIComponent(p), name: String(p).split(/[\\/]/).pop() }));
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
  const jobCheck = (label, kind = S.tab) => {
    const j = S.job;
    if (!j || j.id === S.tutor.previousJob) return `Нажми «${label}», чтобы запустить.`;   // ждём НОВУЮ задачу, а не прошлую
    if (kind !== "solutions" && j.kind !== kind) return "Для этого шага нажми «" + label + "».";
    if (j.state === "error") return "Что-то пошло не так: " + (j.error || "неизвестная ошибка");
    if (j.state === "stopped") return "Генерация остановлена — запусти ещё раз.";
    if (j.state !== "done") return "Жду результат…";
    return null;
  };
  const shootCheck = (test, msg) => () => {
    const state = GenShoot.lessonState();
    if (!state.ready) return "Открой съёмку и дождись конца обработки. Если разбор на паузе, нажми «Продолжить».";
    return test(state) ? null : msg;
  };
  // Черновики практикума живут только до выхода из урока.
  const promptLesson = {
    tab: "t2i", title: "Как писать промпт", sub: "Практика вдвоём · кот у окна и город после дождя",
    steps: [
      { focus: "gb-engine", title: "Что такое промпт", html: "Это описание будущего кадра. Вместе соберём первый запрос, затем ты исправишь второй. Выбери модель или тренируйся без неё. Для Ideogram подойдут фразы по-русски, для Animagine попробуй короткие английские теги." },
      { title: "1 · Кто в кадре", html: "«Красивый кот, шедевр, лучшее качество» почти ничего не говорит о внешности. Назови героя и одну видимую особенность. Какая у кота шерсть?",
        field: "hero", label: "Герой и примета", samples: [["Рыжий кот с белыми лапами", "ginger cat, white paws"], ["Пушистый серый кот", "fluffy grey cat"]],
        hint: "Добавь видимую примету, например цвет шерсти или полоски." },
      { title: "1 · Что происходит", html: "Теперь дай герою занятие и место. Вместо «уютная атмосфера» покажи, из чего она складывается. Что делает кот у окна?",
        field: "scene", label: "Действие и место", samples: [["спит на пледе у окна", "sleeping on a blanket, window"], ["смотрит на дождь с подоконника", "sitting on windowsill, watching rain"]],
        hint: "Соедини действие с местом. Например, «дремлет на подоконнике»." },
      { title: "1 · Как падает свет", html: "«Хорошее освещение» можно понять по-разному. Укажи источник или направление. Выбери один вариант и представь, где окажутся тени.",
        field: "light", label: "Свет", samples: [["мягкий утренний свет слева", "soft morning light from the left"], ["тёплый свет настольной лампы", "warm desk lamp light"]],
        hint: "Уточни, откуда идёт свет или какого он оттенка." },
      { title: "1 · Проверь кадр", html: "Прочитай собранный промпт. Сможет ли другой человек представить кота, его занятие и свет? Если хочешь, создай кадр. Для сравнения вернись на шаг назад и поменяй только свет. Зерно останется тем же.", review: "cat" },
      { title: "2 · Найди противоречие", html: "Второй пример — город после дождя. Для одного кадра выбери согласованное описание. Какой вариант даст более ясную задачу?",
        quiz: true },
      { title: "2 · Напиши свой вариант", html: "Замени «красивый город, без людей» видимой сценой. Что на переднем плане? Где это происходит? Что отражается в лужах? Начни самостоятельно или возьми подсказку и измени одну деталь.",
        field: "city", label: "Твой городской пейзаж", samples: [["Красный трамвай на пустой улице после дождя, в лужах отражаются огни витрин", "red tram, empty street after rain, shop lights reflected in puddles"]],
        hint: "Добавь предмет, место и источник света. Например, фонари могут отражаться на мокрой мостовой." },
      { title: "2 · Проверь замысел", html: "Попробуй создать кадр и сверь его со своим описанием. Что получилось точно? Если фон отвлекает, вернись и уточни план. Меняй по одной детали, чтобы понять её влияние.", review: "city" },
      { title: "Два твоих промпта", html: "Сравни черновики с исходными фразами. Рабочая памятка — герой, действие, место, свет, план. Выбирай только важные детали. Забери нужный текст в «По описанию» до выхода из урока." },
    ],
  };

  function practiceText(d, key) {
    return key === "city" ? d.city.trim() : [d.hero, d.scene, d.light]
      .map(v => v.trim().replace(/[.,;]+$/, "")).filter(Boolean).join(", ");
  }

  function practiceHint(st, d) {
    if (st.quiz) return d.choice === 1 ? null : "Выбери одно время суток и один план для этого кадра.";
    if (!st.field) return null;
    const value = d[st.field].trim().toLowerCase();
    const words = value.match(/[\p{L}\d]+/gu) || [];
    if (!words.length) return "Попробуй написать свой ответ или нажми на пример под полем.";
    if (value.split(/[,!.]+/).every(part => /^(красивый кот|красивый город|красиво|хорошее освещение|уютная атмосфера|шедевр|лучшее качество|masterpiece|best quality)?$/.test(part.trim())))
      return "Пока есть только общая оценка. " + st.hint;
    if (st.field === "city") {
      if (/ноч[ьи]|ночн|night/.test(value) && /полден|полдня|\bnoon\b|midday/.test(value))
        return "Ночь и полдень задают разный свет. Оставь одно время суток.";
      if (/крупн[а-яё]* план|close.up/u.test(value) && /панорам|panorama/.test(value))
        return "Оставь один план. Для улицы целиком подойдёт панорама.";
      if (st.samples[0].some(example => value === example.toLowerCase()))
        return "Теперь сделай пример своим. Замени трамвай велосипедом или выбери другой цвет.";
    }
    return new Set(words).size < (st.field === "city" ? 5 : 2) ? st.hint : null;
  }

  function practiceBlock(t, next) {
    const d = t.practice, st = promptLesson.steps[t.step];
    const box = h("div", { class: "prompt-practice" });
    const tags = eng()?.family === "sdxl";
    const note = text => h("div", { class: "note" }, text);
    const chip = (label, fn) => h("button", { class: "chip", type: "button", onclick: fn }, label);
    const resetHint = () => {
      const tip = $("gen-tutor").querySelector(".tut-tip");
      if (tip) { tip.textContent = ""; tip.className = ""; }
    };
    const weak = key => key === "cat" ? "Красивый кот, шедевр" : "Красивый город, без людей";
    if (st.field) {
      const key = st.field === "city" ? "city" : "cat";
      const preview = h("output");
      const update = value => {
        d[st.field] = value;
        preview.textContent = practiceText(d, key) || "Здесь появится твой текст";
        resetHint();
      };
      const area = textArea(() => d[st.field], update, st.hint, false);
      area.setAttribute("aria-label", st.label);
      area.rows = key === "cat" ? 2 : 3;
      preview.textContent = practiceText(d, key) || "Здесь появится твой текст";
      box.append(note("Было · " + weak(key)), h("strong", null, st.label), area,
        h("div", { class: "chips" }, st.samples.map(pair => {
          const sample = pair[tags ? 1 : 0];
          return chip(sample, () => { area.value = sample; update(sample); area.focus(); });
        })), note("Получается"), preview);
    } else if (st.quiz) {
      const feedback = h("div", { role: "status" });
      const answers = [
        ["Крупный план фонаря, панорама всего города, полдень и глубокая ночь", "Здесь спорят два масштаба и два времени суток. Выбери один план и одно время."],
        ["Вечерняя улица после дождя, отражения фонарей в лужах, общий план", "Да. Время, источник света и план помогают представить одну сцену."],
        ["Город, очень красиво, шедевр, суперкачество, 8K", "Оценки качества не подскажут, что показать. Дай зрителю конкретный ориентир."],
      ];
      const select = i => {
        d.choice = i;
        box.querySelectorAll("button").forEach((b, n) => b.setAttribute("aria-pressed", String(n === i)));
        feedback.textContent = answers[i][1];
        resetHint();
      };
      box.append(...answers.map(([label], i) => chip(label, () => select(i))), feedback);
      if (d.choice != null) select(d.choice);
    } else if (t.step === 0) {
      box.append(note("Слишком общо"), h("output", null, "Сделай красиво, как в кино"),
        note("С видимыми деталями"), h("output", null, "Велосипед у синей двери, длинные тени от вечернего солнца, общий план"),
        note("Тренировка не изменит твою тему и текст. Генерация запускается только по кнопке. Черновики доступны до выхода из урока."));
    } else {
      for (const key of st.review ? [st.review] : ["cat", "city"]) {
        const value = practiceText(d, key);
        box.append(note("Было · " + weak(key)), h("output", null, value || "Пример пропущен"));
        if (!value) continue;
        const result = d.results[key];
        if (result) {
          box.append(note("Создано по запросу · " + result.prompt),
            h("button", { type: "button", class: "practice-result", title: "Рассмотреть результат",
              onclick: () => openImageViewer(result.file.url, result.prompt) },
              h("img", { src: result.file.url, alt: result.prompt })));
        }
        if (!st.review) {
          box.append(chip("Перенести в «По описанию»", () => {
            if ((S.prompt || S.topics.t2i) && !confirm("Заменить текущий текст и убрать выбранную тему?")) return;
            delete S.topics.t2i;
            S.prompt = value;
            closeTutor();
            focusBlock("gb-prompt");
          }));
        } else if (!eng()?.available) {
          box.append(note("Для генерации выбери установленную модель. Урок можно продолжить без неё."));
        } else {
          const go = h("button", { type: "button", class: "btn-gen",
            disabled: d.starting || ["queued", "running"].includes(S.job?.state),
            onclick: async () => {
              if (d.starting) return;
              go.disabled = d.starting = true;
              const request = spec();
              delete request.topic;
              Object.assign(request, { prompt: value, count: 1, seed: 421, magic: false, negative: "" });
              try {
                const id = await run(request);
                if (id) d.pending = { key, id, prompt: value };
              } finally {
                d.starting = false;
                if (S.tutor === t) renderTutor();
              }
            } }, "Создать один кадр");
          box.append(note("Зерно 421 · без темы, негативного промпта и автодополнения. Модель и размер из формы."), go);
        }
      }
    }
    return block("practice-draft", next(), "✎", "Практикум", "Шаг " + (t.step + 1), box);
  }

  const LESSONS = [
    { title: "Знакомство со студией", sub: "Режимы, разделы и холст", steps: [
      { focus: "mode-switch", title: "Агент и Студия", html: "В «Агенте» обсуждай задачи проекта. В «Студии» создавай изображения и обрабатывай снимки. Переключатель в шапке возвращает к текущей работе." },
      { focus: "nav-toggle", title: "Освободи место", html: "Кнопка меню или <b>Ctrl+B</b> показывает и скрывает разделы слева. Для первого опыта открой урок «Готовые решения», для папки фотографий выбери «Съёмка»." },
      { focus: "preview-toggle", title: "Рассмотри детали", html: "«Развернуть холст» временно скрывает настройки и урок. Нажми ту же кнопку ещё раз, чтобы вернуться. В любой момент можно открыть список уроков." },
    ] },
    promptLesson,
    { tab: "solutions", title: "Готовые решения", sub: "От примера до своего кадра", steps: [
      { focus: "sol-example", title: "Сравни примеры", html: "Переключай карточки «Кадр из боевика» и «Городское аниме». Пока фото не добавлено, нажми «До» и «После» на холсте. Это готовая демонстрация." },
      { focus: "gen-form", title: "Выбери исходник", html: "Для боевика добавь фото или нажми «Взять кота из примера». Сила задаёт степень изменения. В аниме можно выбрать «По описанию» и перейти к деталям без фото.",
        check: () => !solution ? "Дождись загрузки решений." : solution.kind === "edit" && !S.photos.length ? "Добавь фото или выбери аниме по описанию." : null },
      { focus: "sol-options", title: "Собери сцену", html: "Выбери стиль, позу, план, свет и фон. Оставь «Авто» там, где нет предпочтений. Попробуй поменять только свет. Для Animagine подойдут короткие теги, например <b>city street, rain, sunset</b>.",
        check: () => solution?.kind === "t2i" && !sceneText(solution).trim() ? "Введи описание сцены в поле над настройками." : null },
      { focus: "sol-engine", title: "Проверь модель", html: "Галочка означает, что модель есть на компьютере. Для отсутствующих показан размер загрузки. Зерно влияет на случайные детали. Оставь его прежним, чтобы сравнить настройки.",
        check: () => S.schema?.engines.some(e => e.id === solution?.engine && e.available) ? null : "Выбери модель с галочкой или пропусти запуск. Сохранить настройки можно без генерации." },
      { focus: "sol-create", title: "Создай кадр", html: "Нажми «Создать кадр» внизу формы и дождись результата. При первом запуске загрузка модели в память может занять несколько минут.", wait: true, check: () => jobCheck("Создать кадр") },
      { focus: "gen-result", title: "Повтори с другим снимком", html: "Под готовой работой нажми «Скачать». Если работал по фото, «Другое фото» вернёт те же настройки и освободит место для нового снимка. Для обмена открой урок «Сохранение и обмен»." },
    ] },
    { tab: "solutions", title: "Сохранение и обмен", sub: "Личный вариант и файл JSON", steps: [
      { focus: "sol-engine", title: "Сохрани для себя", html: "В блоке «Модель» нажми «Сохранить вариант» и задай имя. Личный вариант с описанием появится под карточками со звёздочкой.",
        check: () => variants.length ? null : "Сохрани хотя бы один вариант решения." },
      { focus: "sol-engine", title: "Передай настройки", html: "«Экспорт JSON» в форме сохраняет текущие параметры, под результатом — параметры той работы. В файле нет фото, путей, личного названия и свободного текста.",
        check: () => S.tutor.exported ? null : "Нажми «Экспорт JSON» для скачивания файла." },
      { focus: "sol-example", title: "Открой файл решения", html: "Нажми «Импорт решения (.json)» и выбери файл. Импорт заменит настройки и очистит фото и описание этой сцены. Добавь свой снимок или текст и проверь наличие модели.",
        check: () => S.tutor.imported ? null : "Выбери экспортированный JSON версии 1." },
    ] },
    { tab: "shoot", title: "Отбор съёмки", sub: "Папка, сетка, резкость и метки", steps: [
      { focus: "gen-form", title: "Открой папку", html: "Через «Обзор…» выбери папку с JPEG, PNG или WebP и запусти разбор. Вложенные папки пропускаются. Можно открыть сохранённую съёмку. Пауза срабатывает после кадра.",
        check: shootCheck(() => true) },
      { focus: "gen-result", title: "Найди похожие кадры", html: "Открой «Сетка». Сравни снимки одной группы, проверь выражения лиц и сценический свет. Фильтр «Все» вернёт скрытые кадры.",
        check: shootCheck(s => s.grid, "Нажми «Сетка» над снимками.") },
      { focus: "gen-result", title: "Проверь резкость", html: "Открой миниатюру, выбери 2× или 4× и перетащи увеличенное превью. Стрелками перейди к соседнему кадру. Окончательно оцени резкость на оригинале.",
        check: shootCheck(s => !s.grid && s.zoom > 1, "Открой кадр и увеличь его.") },
      { focus: "gen-result", title: "Оставь лучшие", html: "Клавиши <b>1–4</b> ставят метки «В отборе», «Запас», «Проверить», «Пропустить». Проверь автоматический выбор. На экспорт идут только снимки в отборе.",
        check: shootCheck(s => s.kept, "Добавь хотя бы один кадр в отбор.") },
    ] },
    { tab: "shoot", title: "Цвет и локальный свет", sub: "Гистограмма, маски и перенос на серию", steps: [
      { focus: "gen-result", title: "Выбери кадр", html: "Открой разобранную съёмку и выбери снимок в ленте. Удерживай кнопку сравнения, чтобы увидеть исходник.", check: shootCheck(s => !s.grid && !!$("sh-color"), "Открой снимок без ошибки.") },
      { focus: "sh-color", title: "Проверь свет", html: "У гистограммы слева тени, справа света. Включи «Показать провалы и пересветы». Подстрой экспозицию, света и тени. Для сравнения отключи индикацию после этого шага.",
        check: shootCheck(s => s.clipping, "Включи индикацию под гистограммой.") },
      { focus: "sh-color", title: "Осветли участок", html: "Включи «Локальный свет», задай радиус и свет под кнопкой и нажми на нужную область фотографии. Для отмены используй ↶.",
        check: shootCheck(s => s.spots, "Добавь круглую маску кликом по снимку.") },
      { focus: "sh-color", title: "Перенеси цвет", html: "Нажми «Копировать», выбери другой снимок и нажми «Вставить». «На серию» и «На весь отбор» меняют несколько снимков сразу. Маски остаются на своём кадре.",
        check: shootCheck(s => s.copied, "Скопируй настройки цвета.") },
    ] },
    { tab: "shoot", title: "Экспорт съёмки", sub: "Пробные копии, JPEG и отчёт CSV", steps: [
      { focus: "gen-form", title: "Проверь отбор", html: "Открой съёмку и проверь число выбранных фото. Кадры с ошибками можно найти через фильтр «Ошибки».", check: shootCheck(s => s.kept, "Отметь нужные снимки клавишей 1.") },
      { focus: "sh-export", title: "Сделай пробу", html: "Выбери папку назначения и нажми «Проба до 3». Дождись записи. Каждый запуск создаёт новую папку с полноразмерными JPEG качества 95% и отчётом CSV.",
        check: shootCheck(s => s.exported, "Запусти экспорт с актуальными настройками и дождись отчёта.") },
      { focus: "sh-export", title: "Проверь копии", html: "Открой папку и проверь цвет и резкость. После пробы нажми «Экспортировать» с числом кадров для всего отбора. При ошибках проверь отчёт и воспользуйся «Досохранить», если кнопка доступна." },
    ] },
    { tab: "edit", batch: true, title: "Пакетный режим", sub: "Одна операция для нескольких файлов", steps: [
      { focus: "gen-form", title: "Открой очередь", html: "Внизу редактора нажми «Пакетный режим». Выбери обработку фотографий. Для отбора и индивидуальной коррекции кадров есть отдельный раздел «Съёмка».",
        check: () => $("gx-source-path") ? null : "Открой пакетный режим и выбери задачу с файлами." },
      { focus: "gx-batch-source", title: "Проверь список", html: "Выбери папку или несколько файлов. Нажми «Проверить файлы» перед запуском. Для первого опыта достаточно двух снимков.",
        check: () => GenExt._state.scan?.n > 0 ? null : "Выполни проверку списка файлов." },
      { focus: "gx-batch-output", title: "Настрой вывод", html: "Проверь способ обработки и папку результатов. Сохрани настройки как шаблон, если планируешь повторять эту операцию." },
      { focus: "gx-batch-run", title: "Запуск по готовности", html: "«Запустить пакет» отправит задания в очередь. Следи за ходом работы, при необходимости поставь её на паузу. После завершения проверь отчёт. Для окончания урока запуск не нужен." },
    ] },
    { tab: "solutions", title: "Мои работы", sub: "Галерея и повторная правка", steps: [
      { focus: "gen-toggle-gallery", title: "Найди результат", html: "Внизу студии раскрой «Мои работы» и выбери миниатюру. Если список пуст, сначала создай изображение или коллаж. Копии из «Съёмки» находятся в папке экспорта.",
        check: () => S.view ? null : "Нажми на миниатюру в галерее." },
      { focus: "gen-result", title: "Продолжи работу", html: "«Скачать» сохранит файл, «Папка» покажет его на диске. Изображение можно передать в редактор кнопкой «Править дальше» или добавить в коллаж. Для решения по фото доступно «Другое фото»." },
    ] },
    { tab: "templates", title: "Шаблоны и промпты", sub: "Своя библиотека описаний", steps: [
      { focus: "gen-form", title: "Выбери библиотеку", html: "В «Подборках Clone Code» собраны готовые идеи. Для собственных описаний нажми «Мои промпты».",
        check: () => $("gx-my-templates") ? null : "Перейди в «Мои промпты»." },
      { focus: "gen-form", title: "Сохрани описание", html: "Нажми «Новый шаблон», задай название, режим и описание. Например, «Городской парк на рассвете, мягкий туман». Нажми «Сохранить». Можно использовать существующую карточку.",
        check: () => document.querySelector("#gx-my-templates .gx-my-card") ? null : "Добавь шаблон в свою библиотеку." },
      { focus: "gx-my-templates", title: "Используй снова", html: "«Изменить» открывает настройки шаблона. «Применить» перенесёт их в нужный раздел. Перед запуском проверь модель, текст и исходные файлы." },
    ] },
    { tab: "video", title: "Видео из изображения", sub: "Стартовый кадр и движение", steps: [
      { focus: "gb-photos", title: "Задай первый кадр", html: "Добавь одну картинку с простым фоном. Оставь место вокруг главного объекта на случай обрезки. Можно взять результат из галереи кнопкой «Оживить».",
        check: () => S.photos.length ? null : "Добавь стартовый кадр." },
      { focus: "gb-motion", title: "Опиши движение", html: "Напиши, что должно измениться. Например, «Листья слегка колышутся на ветру, камера неподвижна».",
        check: () => S.prompt.trim() ? null : "Введи описание движения." },
      { focus: "gb-engine", title: "Проверь готовность", html: "Для ролика нужна модель Wan. Проверь её наличие. Генерация видео может занять много времени, поэтому запускай её кнопкой «Сделать видео» только по готовности. Результат появится в «Мои работы»." },
    ] },
    { tab: "t2i", title: "Картинка по описанию", sub: "Модель, описание и размер", steps: [
      { title: "По описанию", html: "Выбери модель и тему. В «Людях» попробуй позу «В шаге» и мягкий свет. Раскрой «Запрос перед запуском», чтобы увидеть итоговое описание. В режиме «Без темы» можно написать всё самостоятельно." },
      { focus: "gb-engine", title: "Выбери модель", html: "Для реалистичной фотографии подойдёт Ideogram. Для аниме попробуй Animagine и короткие английские теги.", check: () => eng()?.available ? null : "Выбери установленную модель или пропусти шаг." },
      { focus: "gb-prompt", title: "Опиши картинку", html: "Опиши героя, действие, место и свет. Вставь пример или напиши свой текст. Попробуй поменять время суток. Если «без людей» не сработало, попробуй «пустая улица».", apply: ["Вставить пример", () => { S.prompt = eng()?.family === "sdxl" ? "city park, evening light, blooming trees, sunset" : "Городской парк вечером, цветущие деревья в мягком свете заката."; renderForm(); }], check: () => { const p = GenTopics.compile(S,eng()?.family).prompt; if (p.length < 20) return "Слишком коротко. Добавь: кто? что делает? где? какой свет?"; return null; } },
      { focus: "gb-size", title: "Размер и варианты", html: "Выбери вертикальный формат 2:3 и два варианта для сравнения.", apply: ["Поставить портрет 2:3 и 2 варианта", () => { S.ratio = "2:3"; S.count = 2; S.mp = null; renderForm(); }], check: () => (S.ratio === "2:3" && S.count >= 2) ? null : "В блоке «Размер» выбери пропорцию «2:3 Портрет» и поставь 2 варианта." },
      { focus: "gen-result", title: "Запусти генерацию", wait: true, html: "Нажми «Сгенерировать». Первый запуск может занять больше времени из-за загрузки модели.", apply: ["Сгенерировать", () => run()], check: () => jobCheck("Сгенерировать") },
      { focus: "gen-result", title: "Выбери вариант", html: "Переключи варианты под изображением. Скачай лучший или выбери «Править дальше». Все сохранённые результаты ищи в «Мои работы»." },
    ] },
    { tab: "collage", title: "Коллаж для выпускного альбома", sub: "Страница с фото ребёнка и надписями, как в настоящем альбоме", steps: [
      { title: "Как это работает", html: `<p>Коллаж — это страница с фотографиями и надписями. Здесь работают двое: <b>фон</b> может нарисовать нейросеть, а <b>фото раскладывает и надписи печатает программа</b> — поэтому буквы всегда точные, а лица не искажаются.</p>` },
      { focus: "gb-photos", title: "Добавь фотографии", html: `<p>Перетащи 4–6 фото ребёнка в поле «Фотографии» (или нажми на него и выбери файлы). Лучше — светлые снимки, где лицо видно. Порядок = порядок на странице.</p>`, apply: null, check: () => S.photos.length >= 2 ? null : "Добавь хотя бы два фото: нажми на поле «Фотографии» и выбери файлы." },
      { focus: "gb-texts", title: "Надписи", html: `<p>Первая строка — крупная: имя ребёнка или «Выпускной 2026». Вторая — мелкая: группа и год. Печатает программа, без опечаток.</p>`, apply: ["Вставить пример", () => { S.collage.title = "Маша Иванова"; S.collage.subtitle = "Выпускной 2026 · группа «Ромашка»"; renderForm(); }], check: () => S.collage.title.trim() ? null : "Напиши имя (или «Выпускной 2026») в первой строке блока «Надписи»." },
      { focus: "gb-layout", title: "Макет", html: "«Автоматически» подберёт сетку по числу снимков. «Один герой» выделит первое фото, а «Полароиды вразброс» разложит фотографии под углом." },
      { focus: "gb-style", title: "Стиль страницы", html: "Выбери готовый фон для быстрой сборки. Если выбираешь «Нарисует нейросеть», опиши фон и проверь наличие Ideogram." },
      { focus: "gen-result", title: "Собираем", wait: true, html: `<p>Жми <b>📎 Собрать коллаж</b>. Готовый файл — A4, 200 dpi: его печатают в фотолаборатории как страницу альбома.</p>`, apply: ["📎 Собрать коллаж", () => run()], check: () => jobCheck("📎 Собрать коллаж") },
      { title: "Коллаж готов", html: `<p>Скачай файл кнопкой «⬇ Скачать» или открой папку — и отнеси в печать. Таким же способом делаются страницы на любой праздник: день рождения, Новый год, окончание школы.</p>` },
    ] },
    { tab: "edit", title: "Обработка фото как у фотографа", sub: "Цветокоррекция, ретушь и стиль — по шагам", steps: [
      { title: "Редактор фото", html: "Для ретуши без модели нажми J, закрась дефект и подтверди через Enter. Esc сбрасывает выделение. Ctrl+Z отменяет действие, Ctrl+Y возвращает его. Для изменения позы нужна модель. Выдели старое и новое положение руки и опиши, куда её переместить." },
      { focus: "gen-result", title: "Загрузи фото", html: "Перетащи файл прямо на холст, даже поверх готового результата. К предыдущим снимкам можно вернуться через нижнюю ленту.", check: () => S.photos.length ? null : "Перетащи фото на холст." },
      { focus: "pd-local", title: "Ретушь без ИИ", html: "Кисть J подбирает соседнюю текстуру. Для штампа S зажми Alt и щёлкни по образцу, затем закрась дефект. Если сделал правки, нажми «Сохранить копию» и «Править дальше»." },
      { focus: "gb-quick", title: "Авто-коррекция", wait: true, html: `<p>Нажми <b>✨ Авто</b> — программа выровняет баланс белого и вытянет свет. Справа появится сравнение «до/после»: потяни ползунок по картинке.</p>`, apply: ["✨ Авто", () => { const p = S.schema.color_presets.find(x => x.id === "auto"); runColorPreset(p); }], check: () => jobCheck("✨ Авто", "color") },
      { focus: "gb-quick", title: "Лаборатория цвета", html: "Открой «Настроить вручную». Поставь теплоту +15, виньетку +20 и нажми «Применить обработку». Сравни оттенок и затемнение краёв.", apply: ["Поставить +15 / +20 и открыть лабораторию", () => { S.colorOpen = true; S.color.warmth = 15; S.color.vignette = 20; S.color.auto = true; renderForm(); }], check: () => (S.color.warmth >= 10 && S.color.vignette >= 10) ? null : "В лаборатории цвета поставь Теплоту хотя бы +10 и Виньетку хотя бы +10 (или нажми кнопку здесь)." },
      { focus: "gen-result", title: "Сравни результат", html: "После применения цвета нажми «Править дальше», чтобы продолжить с обработанным снимком. Для точечной правки выдели участок кистью B или прямоугольником R. Ластик E убирает лишнее выделение." },
      { focus: "gb-ai", title: "Опиши одно изменение", html: "В «ИИ-правке» выбери «Поменять одежду». Щёлкни по ткани инструментом W, дополни выделение кистью B и убери лишнее ластиком E. Оставь лицо, руки и волосы вне красной области. После генерации «Уточнить границы» позволит поправить выделение без нового запуска модели.", check: () => S.prompt.trim() ? null : "Введи описание или выбери рецепт." },
      { focus: "gen-result", title: "Проверь ретушь", wait: true, html: "Запусти правку кнопкой внизу редактора. Название зависит от модели и режима выделения. Сравни результат с исходником и скачай нужную версию.", check: () => jobCheck("Поправить фото") },
    ] },
  ];

  function clearFocus() {
    document.querySelectorAll(".tut-focus").forEach(e => e.classList.remove("tut-focus"));
  }
  function showLessons() {
    S.tutor = { lesson: null, step: 0 };
    renderTutor();
  }
  function closeTutor() {
    S.tutor = null;
    renderTutor();
  }
  function startLesson(i) {
    const L = LESSONS[i];
    if (L.tab && (S.tab !== L.tab || (!L.batch && window.GenExt?._state.batchOpen))) {
      if (["queued", "running"].includes(S.job?.state)) {
        $("tut-note").textContent = "Дождись завершения работы перед сменой раздела.";
        return;
      }
      if (S.photos.length && !confirm("Для урока нужно сменить раздел. Текущие фото будут убраны из формы. Продолжить?")) return;
      switchTab(L.tab);
    }
    S.tutor = { lesson: i, step: 0 };
    if (L === promptLesson) S.tutor.practice = { hero: "", scene: "", light: "", city: "", results: {} };
    renderTutor();
  }
  function renderTutor() {
    const panel = $("gen-tutor"), toggle = $("studio-learn"), t = S.tutor;
    if (!panel || !toggle) return;
    clearFocus();
    if (t?.practice || $("practice-draft")) renderForm();
    panel.replaceChildren();
    panel.scrollTop = 0;
    toggle.classList.toggle("on", !!t);
    toggle.setAttribute("aria-expanded", String(!!t));
    panel.classList.toggle("hidden", !t);
    if (!t) return;
    const L = LESSONS[t.lesson];
    panel.classList.toggle("menu", !L);
    const button = (label, fn, cls = "tut-link", disabled = false) =>
      h("button", { class: cls, type: "button", onclick: fn, disabled }, label);
    const head = h("div", { class: "tut-head" },
      h("div", { class: "tut-title" }, L?.title || "Обучение"),
      L && h("span", { class: "tut-step" }, "Шаг " + (t.step + 1) + " из " + L.steps.length),
      L && button("Все уроки", showLessons),
      h("button", { class: "tut-x", title: "Закрыть обучение", onclick: closeTutor }, "✕"));
    panel.append(head);
    if (!L) {
      panel.append(h("div", { id: "tut-note", role: "status", class: "note" }, "Выбери урок. Практические шаги можно пропустить."),
        h("div", { class: "tut-lessons" }, LESSONS.map((lesson, i) =>
          h("button", { class: "tut-lesson" + (lesson.tab === S.tab ? " current" : ""), type: "button", onclick: () => startLesson(i) },
            h("b", null, lesson.title), h("small", null, lesson.sub),
            h("span", { class: "mins" }, lesson.steps.length + (lesson.steps.length < 5 ? " шага" : " шагов"))))));
      return;
    }
    const st = L.steps[t.step];
    const exercise = t.practice && (st.field || st.quiz);
    if (!st.wait) t.waitStep = null;
    if (st.wait && t.waitStep !== t.step) {
      t.waitStep = t.step;
      t.previousJob = S.job?.id;
    }
    const running = ["queued", "running"].includes(S.job?.state);
    const tip = h("div", { role: "status" });
    const advance = () => {
      if (t.step === L.steps.length - 1) return showLessons();
      t.step++;
      renderTutor();
    };
    const next = () => {
      const msg = exercise ? practiceHint(st, t.practice) : st.check?.();
      if (!msg) return advance();
      tip.className = "tut-tip";
      tip.textContent = msg;
      tip.scrollIntoView({ block: "nearest" });
    };
    panel.append(h("div", { class: "tut-body" }, h("b", null, st.title + ". "), h("span", { html: st.html })),
      h("div", { class: "tut-btns" },
        t.step > 0 && button("Назад", () => { t.step--; renderTutor(); }),
        st.apply && button(st.apply[0], () => { tip.replaceChildren(); tip.className = ""; st.apply[1](); }, "btn-tutor", running || !S.schema),
        t.practice && running && button("Стоп", () => stopJob()),
        button((st.wait || t.practice) && running ? "Жду результат…" : t.step === L.steps.length - 1 ? "К урокам" : "Дальше →", next, "btn-gen", (st.wait || !!t.practice) && running),
        (st.check || exercise) && button("Пропустить шаг", advance)), tip);
    const target = $(st.focus || (t.practice ? "practice-draft" : ""));
    if (target) {
      target.classList.add("tut-focus");
      if (target.id === "gen-form") target.scrollTop = 0;
      target.scrollIntoView({ block: "nearest" });
    }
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
    const target = $("gen-result");
    const accept = e => S.tab === "edit" && !window.GenExt?._state.batchOpen && e.dataTransfer?.types.includes("Files");
    target.addEventListener("dragover", e => {
      if (!accept(e)) return;
      e.preventDefault(); e.stopPropagation();
      e.dataTransfer.dropEffect = "copy"; target.classList.add("pd-drop");
    }, true);
    target.addEventListener("dragleave", e => { if (!target.contains(e.relatedTarget)) target.classList.remove("pd-drop"); });
    target.addEventListener("drop", e => {
      target.classList.remove("pd-drop");
      if (!accept(e)) return;
      e.preventDefault(); e.stopPropagation(); uploadPhoto(e.dataTransfer.files);
    }, true);
    $("studio-learn").onclick = () => S.tutor ? closeTutor() : showLessons();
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
    if (imageViewer || !document.body.classList.contains("gen-mode") || S.tab !== "edit") return;
    const target = e.target;
    if (target && (target.matches("input, textarea, select") || target.isContentEditable)) return;
    const mod = e.ctrlKey || e.metaKey, key = e.key.toLowerCase();
    if (mod && e.code === "KeyZ") { e.preventDefault(); e.shiftKey ? redoEdit() : undoEdit(); return; }
    if (mod && e.code === "KeyY") { e.preventDefault(); redoEdit(); return; }
    if (mod && ["+", "=", "-", "0", "1"].includes(key) && workspaceZoom) {
      e.preventDefault();
      if (key === "0") workspaceZoom.fit();
      else if (key === "1") workspaceZoom.setZoom(1);
      else workspaceZoom.zoomBy(key === "-" ? 1 / 1.25 : 1.25);
      return;
    }
    if (mod || e.altKey) return;
    if (PhotoDesk.pending() && ["Enter","Escape"].includes(e.key)) {
      e.preventDefault(); PhotoDesk.apply(e.key === "Escape"); return;
    }
    if (e.code === "Space") { e.preventDefault(); spacePan = true; document.body.classList.add("space-pan"); return; }
    const tool = { KeyJ:"heal", KeyS:"clone", KeyB:"brush", KeyW:"wand", KeyR:"rect", KeyE:"erase" }[e.code];
    if (tool && !PhotoDesk.busy()) { e.preventDefault(); selectMaskTool(tool); }
    if (key === "[" || key === "]") { e.preventDefault(); changeMaskSize(key === "[" ? -8 : 8); }
  });
  document.addEventListener("keyup", e => {
    if (e.code === "Space") { spacePan = false; document.body.classList.remove("space-pan"); }
  });
  window.addEventListener("blur", () => { spacePan = false; document.body.classList.remove("space-pan"); });
  initStatic();
  if (document.body.classList.contains("gen-mode")) setTimeout(() => Gen.enter(), 0);   // страницу открыли сразу в режиме генерации
  document.body.classList.add("gen-ready");                                               // скрипт студии загружен

  return { enter, leave, run, S, h, api, block, textArea, applySpec, enginesFor, loadSchema, loadGallery, openImage: openImageViewer,
    renderForm, renderTabs, renderResult, renderGallery, refreshSolutionModels, get state() { return S; } };
})();
