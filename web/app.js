/* Clone Code — логика интерфейса (в духе Kimi Code / Hermes) */
const chat = document.getElementById("chat");
const input = document.getElementById("input");
const btnSend = document.getElementById("btn-send");
const btnStop = document.getElementById("btn-stop");
const btnNew = document.getElementById("btn-new");
const btnCompact = document.getElementById("btn-compact");
const btnAttach = document.getElementById("btn-attach");
const fileInput = document.getElementById("file-input");
const attachName = document.getElementById("attach-name");
const statusDot = document.getElementById("status-dot");
const askBox = document.getElementById("ask-box");
const sessionsBox = document.getElementById("sessions");
const todosBox = document.getElementById("todos");
const todosHead = document.getElementById("todos-head");
const searchBox = document.getElementById("session-search");
const btnProjectNew = document.getElementById("btn-project-new") || (() => {
  const b = document.createElement("button");   // кнопка живит в заголовке «Проекты» (рендер в loadSessions)
  b.id = "btn-project-new"; b.className = "sect-btn"; b.title = "Новый проект";
  b.textContent = "＋ Создать";
  return b;
})();
const modelPill = document.getElementById("model-pill");
const modelTag = document.getElementById("model-tag");
const modelPicker = document.getElementById("model-picker");
const modelMenu = document.getElementById("model-menu");
const crumbSession = document.getElementById("crumb-session");
const ctxMeter = document.getElementById("ctx-meter");
const ctxFill = document.querySelector("#ctx-meter .ctx-fill");
const ctxLabel = document.getElementById("ctx-label");

let busy = false;

/* ---------- выбор модели (панель как в Hermes: поиск, звёзды, свои GGUF) ---------- */
const MODE_META = {
  auto:  { tag: s => s + " · авто",  label: "Авто",         hint: "короткое — 4B, сложное — 35B", icon: "✨" },
  fast:  { tag: _ => "Быстрая · 4B", label: "Быстрая · 4B", hint: "всегда Qwen3-4B", icon: "⚡", badge: "FAST" },
  brain: { tag: _ => "Мозг · 35B",   label: "Мозг · 35B",   hint: "всегда Qwen3.6-35B", icon: "🧠" },
};
const BUILTIN_MODES = ["auto", "fast", "brain"];
const FAV_KEY = "klod_fav_models";
let modelMode = "auto";
let shortModelName = "";
let customModels = [];        // [{name, path}] — свои GGUF из config.json
let mmManage = false;         // режим «Изменить модели» (крестики на своих)
let mmView = "list";          // list | browse (выбор gguf-файла)
let mmPath = "";              // текущий путь в браузере файлов

const modelSearch = document.getElementById("model-search");
const modelList = document.getElementById("model-list");
const mmAdd = document.getElementById("mm-add");
const mmManageBtn = document.getElementById("mm-manage");

const favs = () => { try { return JSON.parse(localStorage.getItem(FAV_KEY)) || []; } catch (e) { return []; } };
function toggleFav(mode) {
  const f = favs();
  const i = f.indexOf(mode);
  if (i >= 0) f.splice(i, 1); else f.push(mode);
  localStorage.setItem(FAV_KEY, JSON.stringify(f));
  renderModelList();
}
function allModels() {
  return [
    ...BUILTIN_MODES.map(m => ({ mode: m, name: MODE_META[m].label, ...MODE_META[m] })),
    ...customModels.map(c => ({
      mode: "custom:" + c.name, label: c.name, name: c.name,
      hint: c.path, icon: "🧬", tag: _ => c.name, custom: true,
    })),
  ];
}
function modeMeta(mode) {
  if (mode && mode.startsWith("custom:")) {
    const c = customModels.find(x => "custom:" + x.name === mode);
    const n = c ? c.name : mode.slice(7);
    return { tag: _ => n, label: n };
  }
  return MODE_META[mode] || MODE_META.auto;
}

function setModeUI(mode) {
  modelMode = (mode && (MODE_META[mode] || mode.startsWith("custom:"))) ? mode : "auto";
  const meta = modeMeta(modelMode);
  modelTag.textContent = meta.tag(shortModelName);
  modelTag.title = `Модель: ${meta.label}. Клик — сменить`;
  renderModelList();
}

function toggleModelMenu(show) {
  const open = show === undefined ? modelMenu.classList.contains("hidden") : show;
  modelMenu.classList.toggle("hidden", !open);
  if (open) { mmView = "list"; modelSearch.value = ""; renderModelList(); modelSearch.focus(); }
  else if (mmManage) { mmManage = false; mmManageBtn.classList.remove("on"); }
}

async function pickMode(mode) {
  toggleModelMenu(false);
  if (mode === modelMode) return;
  const meta = modeMeta(mode);
  setStatus(`переключаю на «${meta.label}» (модель поднимется при следующей задаче)`);
  try {
    const r = await fetch("/api/model", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode }) });
    const data = await r.json();
    if (data.ok) { setModeUI(data.mode); setStatus("модель: " + data.msg); }
    else setStatus(data.msg || "не переключилось", true);
  } catch (e) { setStatus("ошибка: " + e.message, true); }
}

function modelRow(m, isFav) {
  const b = document.createElement("button");
  b.className = "model-opt" + (m.mode === modelMode ? " active" : "");
  b.dataset.mode = m.mode;
  b.title = m.mode.startsWith("custom:") ? m.hint : m.label + " — " + (m.hint || "");
  b.innerHTML = `<span class="mo-star"></span><span class="mo-icon"></span>` +
    `<span class="mo-body"><b></b><small></small></span>` +
    `<span class="mo-badge"></span><span class="mo-check">✓</span><span class="mo-del">✕</span>`;
  const star = b.querySelector(".mo-star");
  star.textContent = isFav ? "★" : "☆";
  star.title = isFav ? "Убрать из избранного" : "В избранное";
  star.onclick = e => { e.stopPropagation(); toggleFav(m.mode); };
  b.querySelector(".mo-icon").textContent = m.icon;
  b.querySelector(".mo-body b").textContent = m.name;
  b.querySelector(".mo-body small").textContent = m.hint || "";
  if (m.badge) b.querySelector(".mo-badge").textContent = m.badge;
  else b.querySelector(".mo-badge").remove();
  const del = b.querySelector(".mo-del");
  if (mmManage && m.custom) {
    del.title = "Удалить модель из списка";
    del.onclick = async e => {
      e.stopPropagation();
      try {
        const r = await fetch("/api/model/remove", { method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: m.mode.slice(7) }) });
        const d = await r.json();
        if (d.ok) { customModels = customModels.filter(c => "custom:" + c.name !== m.mode); renderModelList(); }
        setStatus(d.msg, !d.ok);
      } catch (err) { setStatus("ошибка: " + err.message, true); }
    };
  } else del.remove();
  b.onclick = () => pickMode(m.mode);
  return b;
}

function renderModelList() {
  if (mmView === "browse") { renderModelBrowse(); return; }
  const q = (modelSearch.value || "").toLowerCase().trim();
  const f = favs();
  const ordered = allModels().sort((a, b) =>
    (f.includes(b.mode) - f.includes(a.mode)) || (f.includes(a.mode) ? f.indexOf(a.mode) - f.indexOf(b.mode) : 0));
  modelList.innerHTML = "";
  let lastGroup = null, any = false;
  for (const m of ordered) {
    const hit = !q || m.name.toLowerCase().includes(q) || (m.hint || "").toLowerCase().includes(q);
    if (!hit) continue;
    any = true;
    const isFav = f.includes(m.mode);
    const group = isFav ? "★ Избранное" : (m.custom ? "Свои модели" : "Clone Code · режимы");
    if (group !== lastGroup) {
      const h = document.createElement("div");
      h.className = "mm-group";
      h.textContent = group;
      modelList.appendChild(h);
      lastGroup = group;
    }
    modelList.appendChild(modelRow(m, isFav));
  }
  if (!any) {
    const e = document.createElement("div");
    e.className = "mm-empty";
    e.textContent = q ? "ничего не найдено" : "моделей нет";
    modelList.appendChild(e);
  }
}

/* ---------- браузер GGUF-файлов (внутри той же панели) ---------- */
function mmJoin(base, name) {
  if (!base) return name;
  const sep = /[\\/]$/.test(base) ? "" : (base.includes("\\") ? "\\" : "/");
  return base + sep + name;
}

async function renderModelBrowse() {
  modelList.innerHTML = "";
  const bar = document.createElement("div");
  bar.className = "mm-browse-bar";
  bar.innerHTML = `<button class="mini-btn" id="mm-back" title="К списку моделей">←</button>` +
    `<button class="mini-btn" id="mm-up" title="На уровень выше">↑</button>` +
    `<span class="mm-path"></span>`;
  modelList.appendChild(bar);
  const files = document.createElement("div");
  files.className = "mm-files";
  modelList.appendChild(files);
  bar.querySelector("#mm-back").onclick = () => { mmView = "list"; renderModelList(); };
  bar.querySelector("#mm-up").onclick = () => mmBrowseTo(parentPath(mmPath));
  let d;
  try {
    d = await (await fetch("/api/fs/list?p=" + encodeURIComponent(mmPath || "") +
      "&files=1&ext=.gguf")).json();
  } catch (e) { files.textContent = "ошибка: " + e.message; return; }
  if (!d.ok) { files.textContent = d.msg; return; }
  mmPath = d.path || "";
  bar.querySelector(".mm-path").textContent = mmPath || "диски";
  const addRow = (label, cls, onclick, title) => {
    const b = document.createElement("button");
    b.className = "mm-row " + cls;
    b.textContent = label;
    if (title) b.title = title;
    b.onclick = onclick;
    files.appendChild(b);
  };
  for (const name of d.dirs) addRow("📁 " + name, "", () => mmBrowseTo(mmJoin(mmPath, name)));
  for (const name of d.files || []) {
    addRow("🧬 " + name, "gguf", async () => {
      setStatus("добавляю модель…");
      try {
        const r = await fetch("/api/model/add", { method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: mmJoin(mmPath, name) }) });
        const data = await r.json();
        if (data.ok) {
          customModels = data.custom_models || customModels;
          mmView = "list";
          renderModelList();
          setStatus("добавлена модель: " + data.name + " — кликни её в списке, чтобы включить");
        } else setStatus(data.msg || "не добавилось", true);
      } catch (e) { setStatus("ошибка: " + e.message, true); }
    }, mmJoin(mmPath, name));
  }
  if (!(d.dirs || []).length && !(d.files || []).length) {
    const e = document.createElement("div");
    e.className = "mm-empty";
    e.textContent = "пусто (ищем .gguf)";
    files.appendChild(e);
  }
}
function mmBrowseTo(p) { mmPath = p || ""; renderModelBrowse(); }

modelTag.onclick = e => { e.stopPropagation(); toggleModelMenu(); };
document.addEventListener("click", e => {
  if (!modelMenu.classList.contains("hidden") && !modelPicker.contains(e.target)) toggleModelMenu(false);
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && !modelMenu.classList.contains("hidden")) { e.stopPropagation(); toggleModelMenu(false); }
}, true);

modelSearch.oninput = renderModelList;
mmAdd.onclick = () => { mmView = "browse"; renderModelBrowse(); };
document.getElementById("mm-download").onclick = () => {
  toggleModelMenu(false);
  if (window.GenExt) GenExt.openModels("agent");
};
document.getElementById("studio-models").onclick = () => {
  closeDrawer();
  if (window.GenExt) GenExt.openModels("agent");
};
mmManageBtn.onclick = () => {
  mmManage = !mmManage;
  mmManageBtn.classList.toggle("on", mmManage);
  modelMenu.classList.toggle("manage", mmManage);
  renderModelList();
};

/* ---------- автономность: спрашивать всегда / по необходимости / полная ---------- */
const autonomyPicker = document.getElementById("autonomy-picker");
const autonomyTag = document.getElementById("autonomy-tag");
const autonomyMenu = document.getElementById("autonomy-menu");
const autonomyList = document.getElementById("autonomy-list");
const AUTONOMY_META = {
  always_ask: { icon: "🛡", label: "Спрашивать всегда", hint: "каждое меняющее действие — с одобрения" },
  ask_needed: { icon: "⚖️", label: "По необходимости", hint: "рутина сама; команды, откаты, делегаты, проекты — с вопросом" },
  never:      { icon: "🚀", label: "Полная автономия", hint: "всё делает сам, вопросы не задаются" },
};
let autonomyMode = "never";

function renderAutonomy() {
  if (!AUTONOMY_META[autonomyMode]) autonomyMode = "never";
  const m = AUTONOMY_META[autonomyMode];
  autonomyTag.textContent = m.icon + " " + m.label;
  autonomyTag.title = `Автономность: ${m.label} — ${m.hint}. Клик — сменить`;
  autonomyList.innerHTML = "";
  for (const [mode, meta] of Object.entries(AUTONOMY_META)) {
    const b = document.createElement("button");
    b.className = "aut-opt" + (mode === autonomyMode ? " active" : "");
    b.innerHTML = `<span class="ao-icon"></span><span class="ao-body"><b></b><small></small></span><span class="ao-check">✓</span>`;
    b.querySelector(".ao-icon").textContent = meta.icon;
    b.querySelector(".ao-body b").textContent = meta.label;
    b.querySelector(".ao-body small").textContent = meta.hint;
    b.onclick = () => pickAutonomy(mode);
    autonomyList.appendChild(b);
  }
}

function toggleAutonomyMenu(show) {
  const open = show === undefined ? autonomyMenu.classList.contains("hidden") : show;
  autonomyMenu.classList.toggle("hidden", !open);
  if (open) renderAutonomy();
}

async function pickAutonomy(mode) {
  toggleAutonomyMenu(false);
  if (mode === autonomyMode) return;
  const meta = AUTONOMY_META[mode];
  setStatus("меняю автономность: " + meta.label + "…");
  try {
    const r = await fetch("/api/autonomy", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode }) });
    const d = await r.json();
    if (d.ok) { autonomyMode = d.mode; renderAutonomy(); setStatus("автономность: " + d.msg); }
    else setStatus(d.msg || "не переключилось", true);
  } catch (e) { setStatus("ошибка: " + e.message, true); }
}

autonomyTag.onclick = e => { e.stopPropagation(); toggleAutonomyMenu(); };
document.addEventListener("click", e => {
  if (!autonomyMenu.classList.contains("hidden") && !autonomyPicker.contains(e.target)) toggleAutonomyMenu(false);
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && !autonomyMenu.classList.contains("hidden")) { e.stopPropagation(); toggleAutonomyMenu(false); }
}, true);

/* ---------- индикатор контекста (как в Claude Code) ---------- */
function fmtK(n) {
  return n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, "") + "k" : String(n);
}

function ctxPct(u) { return Math.min(100, Math.round(u.prompt / u.n_ctx * 100)); }

function updateCtx(u) {
  if (!u || !u.n_ctx) {
    ctxLabel.textContent = "—";
    ctxFill.style.width = "0%";
    ctxMeter.classList.remove("warn", "danger");
    ctxMeter.title = "Контекст ещё не измерен — задай вопрос. Клик — подробнее (/context)";
    return;
  }
  const pct = ctxPct(u);
  ctxFill.style.width = pct + "%";
  ctxLabel.textContent = `${fmtK(u.prompt)} / ${fmtK(u.n_ctx)} · ${pct}%${u.estimated ? "≈" : ""}`;
  ctxMeter.classList.toggle("warn", pct >= 75 && pct < 90);
  ctxMeter.classList.toggle("danger", pct >= 90);
  ctxMeter.title = `Контекст: ${u.prompt} из ${u.n_ctx} токенов (${pct}%). ` +
    (u.estimated ? "Оценка (сервер не вернул usage)." : "Точно от сервера.") +
    " Клик — подробнее (/context)";
}

ctxMeter.onclick = () => { if (!busy) slash("/context"); };

/* ---------- утилиты ---------- */
let stickBottom = true;   // автоскролл только пока юзер у низа: листает во время ответа — не дёргаем
chat.addEventListener("scroll", () => {
  stickBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 80;
});

function scrollEnd(force) {
  if (act && act.live) chat.appendChild(act.el);   // строка активности всегда внизу, пока идёт задача
  if (force) stickBottom = true;
  if (stickBottom) chat.scrollTop = chat.scrollHeight;
}

function renderMd(text) {
  const div = document.createElement("div");
  div.className = "bubble-md";
  div.innerHTML = marked.parse(text, { breaks: true });
  div.querySelectorAll("pre code").forEach(b => { try { hljs.highlightElement(b); } catch (e) {} });
  return div;
}

function nowTime() {
  return new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
}

function fmtDur(ms) {
  if (ms < 1000) return Math.round(ms) + "ms";
  if (ms < 60000) return (ms / 1000).toFixed(1) + "s";
  return Math.round(ms / 60000) + "м";
}

function addWho(cls, who) {
  const m = document.createElement("div");
  m.className = "msg " + cls;
  m.innerHTML = `<div class="who">${who}</div>`;
  chat.appendChild(m);
  scrollEnd();
  return m;
}

function addMeta(msgEl, textForCopy, when) {
  const meta = document.createElement("div");
  meta.className = "meta";
  const btn = document.createElement("button");
  btn.className = "copy-btn";
  btn.textContent = "⧉ копировать";
  btn.onclick = () => {
    navigator.clipboard.writeText(textForCopy || "");
    btn.textContent = "✓";
    setTimeout(() => btn.textContent = "⧉ копировать", 1200);
  };
  meta.appendChild(btn);
  const t = document.createElement("span");
  t.textContent = when || nowTime();
  meta.appendChild(t);
  msgEl.appendChild(meta);
  scrollEnd();
}

function addUser(text, badge) {
  const m = addWho("user", badge ? "Ты · " + badge : "Ты");
  const wrap = document.createElement("div");
  wrap.className = "u-wrap";
  const b = document.createElement("div");
  b.className = "bubble";
  b.textContent = text;
  wrap.appendChild(b);
  m.appendChild(wrap);
  addMeta(wrap, text);
  scrollEnd(true);   // своё сообщение — всегда проматываем вниз
}

let streamMsg = null, streamParts = [], streamDiv = null, statusEl = null;

function streamReset() {
  streamParts = [];
  streamDiv = null;
  streamMsg = addWho("klod", "Clone Code");
  statusEl = null;
}

function streamText(delta) {
  streamParts.push(delta);
  if (!streamDiv) {
    streamDiv = document.createElement("div");
    streamDiv.className = "bubble-md";
    streamMsg.appendChild(streamDiv);
  }
  const txt = streamParts.join("");
  streamDiv.innerHTML = marked.parse(txt, { breaks: true });
  streamDiv.querySelectorAll("pre code").forEach(b => { try { hljs.highlightElement(b); } catch (e) {} });
  scrollEnd();
}

function finishAssistant() {
  if (streamParts.length && streamMsg) addMeta(streamMsg, streamParts.join(""));
}

function agentStatus(s, warn) {
  // статус агента во время задачи идёт в строку активности (и в её хронологию), вне задачи — как раньше
  if (act && act.live && actStatus(s, warn)) return;
  setStatus(s, warn);
}

function setStatus(s, warn) {
  if (!streamMsg) streamReset();
  if (!statusEl) {
    statusEl = document.createElement("div");
    statusEl.className = "status-line" + (warn ? " warn" : "");
    streamMsg.appendChild(statusEl);
  }
  statusEl.textContent = (warn ? "⏳ " : "· ") + s;
  scrollEnd();
}

/* ---------- активность агента: кликабельная строка «что делает» (как в Hermes) ----------
   Пока идёт задача, строка живёт внизу чата и тикает временем; клик раскрывает панель:
   хронология шагов (ход модели → инструменты → ответ) с длительностями, живые «раздумья»
   модели, токены и контекст. После завершения остаётся сводкой «Готово · 2м 13с · 7 шагов».
   Клик по «● работаю…» в сайдбаре раскрывает ту же панель. */
let act = null;        // текущая (или последняя) панель: {el, live, t0, timer, cur, step, gen…}
let actPoll = null;    // опрос /api/state, если страницу перезагрузили во время задачи (SSE потерян)

function fmtSpan(ms) {
  if (ms < 10000) return (ms / 1000).toFixed(1) + "с";
  if (ms < 60000) return Math.floor(ms / 1000) + "с";
  const s = Math.floor(ms / 1000), m = Math.floor(s / 60);
  if (m < 60) return m + "м " + (s % 60) + "с";
  return Math.floor(m / 60) + "ч " + (m % 60) + "м";
}
function fmtTok(n) { return n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, "") + "k" : String(n); }
function plural(n, forms) {
  const a = n % 10, b = n % 100;
  return forms[(b >= 11 && b <= 14) ? 2 : a === 1 ? 0 : (a >= 2 && a <= 4) ? 1 : 2];
}
function actModelLabel(m) {
  if (!m) return "";
  if (m.startsWith("custom:")) return m.slice(7);
  return ({ fast: "4B", brain: "35B" })[m] || m;
}
function toolBrief(name, args) {
  const [icon, title, detail] = (TOOL_META[name] || ["🔧", name, () => ""]);
  return { icon, title, detail: detail(args || {}) || "" };
}

function actStart(text, dotLabel) {
  if (act && act.live) actDispose();
  const el = document.createElement("div");
  el.className = "status-line act live";
  el.innerHTML = `
    <div class="a-row" title="Чем занят агент — клик: подробности">
      <span class="a-icon">●</span>
      <span class="a-text"></span>
      <span class="a-metrics hidden"></span>
      <span class="a-sub"></span>
      <span class="a-chev">▸</span>
    </div>
    <div class="a-bar indeterminate"><div class="a-bar-fill"></div></div>
    <div class="a-live hidden"></div>
    <div class="act-panel hidden">
      <div class="a-think hidden"><div class="a-think-head">🧠 размышления модели (вживую)</div><pre class="a-think-body"></pre></div>
      <div class="a-log"></div>
      <div class="a-foot"></div>
    </div>`;
  chat.appendChild(el);
  act = {
    el, rowEl: el.querySelector(".a-row"), iconEl: el.querySelector(".a-icon"),
    textEl: el.querySelector(".a-text"), subEl: el.querySelector(".a-sub"),
    metricsEl: el.querySelector(".a-metrics"),
    barEl: el.querySelector(".a-bar"), barFill: el.querySelector(".a-bar-fill"),
    liveEl: el.querySelector(".a-live"),
    panelEl: el.querySelector(".act-panel"), thinkEl: el.querySelector(".a-think"),
    thinkBody: el.querySelector(".a-think-body"), logEl: el.querySelector(".a-log"),
    footEl: el.querySelector(".a-foot"),
    live: true, t0: Date.now(), timer: null, cur: null, stateKey: "",
    step: 0, maxStep: 0, model: "", gen: 0, genTotal: 0, content: 0, thinkBuf: "",
    warn: false, dotLabel: dotLabel || "работаю", usage: null, lastStatus: text || "думаю…",
    // прозрачность выполнения: скорость, фаза стрима, план (для % выполнения)
    tps: 0, streamPhase: "", promptTok: 0, todos: [], progressPct: null, stopping: false,
  };
  act.rowEl.onclick = () => actToggle();
  act.textEl.textContent = act.lastStatus;
  act.timer = setInterval(actTick, 500);
  actTick();
  scrollEnd();
}

/* прогресс = доля выполненных шагов плана агента (todo). Плана нет — честно показываем
   «бегущую» полосу вместо выдуманного процента */
function actMetrics() {
  if (!act) return;
  const parts = [];
  if (act.tps > 0) parts.push("⚡ " + (act.tps >= 10 ? act.tps.toFixed(0) : act.tps.toFixed(1)) + " т/с");
  const tok = act.genTotal + act.gen;
  if (tok) parts.push("≈" + fmtTok(tok) + " ток.");
  act.metricsEl.textContent = parts.join(" · ");
  act.metricsEl.classList.toggle("hidden", !parts.length);
  if (act.todos.length) {
    const done = act.todos.filter(t => t.status === "done").length;
    const cur = act.todos.find(t => t.status === "in_progress");
    act.progressPct = Math.round(done / act.todos.length * 100);
    act.barEl.classList.remove("indeterminate");
    act.barFill.style.width = act.progressPct + "%";
    act.barEl.title = "План: " + done + " из " + act.todos.length + " шагов · " + act.progressPct + "%"
      + (cur ? " · сейчас: " + cur.task : "");
  } else {
    act.progressPct = null;
    act.barEl.classList.add("indeterminate");
    act.barEl.title = "Агент ещё не составил план (todo) — процент недоступен; полоса означает «идёт работа»";
  }
}

/* живой хвост размышлений модели под строкой статуса (2 строки, без раскрытия панели) */
function actLiveText(text) {
  if (!act || !act.live) return;
  if (!text) { act.liveEl.classList.add("hidden"); return; }
  act.liveEl.textContent = text;
  act.liveEl.classList.remove("hidden");
}

function actDispose() {
  if (!act) return;
  if (act.timer) clearInterval(act.timer);
  if (actPoll) { clearInterval(actPoll); actPoll = null; }
  act = null;
}

function actToggle(force) {
  if (!act) return;
  const open = force === undefined ? act.panelEl.classList.contains("hidden") : !!force;
  act.panelEl.classList.toggle("hidden", !open);
  act.el.classList.toggle("open", open);
  if (open) act.logEl.scrollTop = act.logEl.scrollHeight;
}

/* новый шаг в хронологии; предыдущий закрывается со своей длительностью */
function actEntry(type, icon, text, extra, warn) {
  if (!act || !act.live) return null;
  actEndCur();
  if (type === "think") {            // новый ход модели — «раздумья» предыдущего хода больше не показываем
    act.thinkBuf = ""; act.content = 0;
    act.thinkEl.classList.add("hidden");
  }
  const row = document.createElement("div");
  row.className = "al-row cur" + (warn ? " warn" : "");
  row.innerHTML = `<span class="al-t"></span><span class="al-icon"></span><span class="al-text"></span><span class="al-dur"></span>`;
  row.querySelector(".al-t").textContent = "+" + fmtSpan(Date.now() - act.t0);
  row.querySelector(".al-icon").textContent = icon;
  const te = row.querySelector(".al-text");
  te.textContent = text;
  if (extra) {
    const d = document.createElement("span");
    d.className = "al-detail";
    d.textContent = " " + extra;
    te.appendChild(d);
  }
  act.logEl.appendChild(row);
  act.logEl.scrollTop = act.logEl.scrollHeight;
  act.cur = { type, phase: type === "think" ? "think" : "", el: row, t0: Date.now(),
              text, extra: extra || "", line: null };
  actBar();
  return row;
}

function actEndCur() {
  if (!act || !act.cur) return;
  const c = act.cur;
  if (c.type === "think") { act.genTotal += act.gen; act.gen = 0; }
  c.el.classList.remove("cur");
  c.el.querySelector(".al-dur").textContent = fmtSpan(Date.now() - c.t0);
  act.cur = null;
}

function actBar() {
  if (!act) return;
  const c = act.cur;
  act.el.classList.toggle("warn", act.warn);
  act.textEl.textContent = c ? (c.type === "tool" ? c.text + " " + c.extra : c.text) : act.lastStatus;
}

function actThinkText() {
  const st = act.step ? "шаг " + act.step + " · " + actModelLabel(act.model) : "";   // лимит шагов — не в строке, чтобы не путать
  if (act.cur && act.cur.phase === "write") return (st ? st + " · " : "") + "пишу ответ…";
  if (act.thinkBuf) return (st ? st + " · " : "") + "размышляю…";
  // префилл: модель читает контекст, токенов ещё нет — на CPU это 1–3 минуты, говорим об этом
  if (act.streamPhase === "prefill" && act.promptTok >= 2000 && act.cur && Date.now() - act.cur.t0 > 6000)
    return (st ? st + " · " : "") + "читаю контекст (~" + fmtK(act.promptTok) + " ток., 1–3 мин)…";
  return (st ? st + " · " : "") + "думаю…";
}

function actCurText() {
  if (!act || !act.cur) return;
  const c = act.cur;
  let t = actThinkText();
  if (act.gen) t += " ≈" + fmtTok(act.gen) + " ток.";
  c.text = t;
  c.el.querySelector(".al-text").textContent = t;
  c.el.querySelector(".al-icon").textContent = c.phase === "write" ? "✍️" : "🧠";
  actBar();
}

function actFoot() {
  if (!act) return;
  const parts = [];
  const tok = act.genTotal + act.gen;
  if (tok) parts.push("сгенерировано ≈" + fmtTok(tok) + " ток.");
  const u = act.usage;
  if (u && u.n_ctx) parts.push("контекст " + fmtK(u.prompt) + " / " + fmtK(u.n_ctx) + " (" + ctxPct(u) + "%)");
  if (act.model) parts.push("модель: " + actModelLabel(act.model));
  act.footEl.textContent = parts.join(" · ");
}

function actTick() {
  if (!act) return;
  if (!act.live) { if (act.timer) { clearInterval(act.timer); act.timer = null; } return; }
  const now = Date.now();
  const pct = act.progressPct != null ? act.progressPct + "%" : "";
  act.subEl.textContent = (pct ? pct + " · " : "") + fmtSpan(now - act.t0) + (act.step ? " · шаг " + act.step : "");
  if (act.cur) {
    act.cur.el.querySelector(".al-dur").textContent = fmtSpan(now - act.cur.t0);
    if (act.cur.line) {                                    // живой таймер и в строке инструмента
      const t = act.cur.line.querySelector(".t-time");
      if (t) t.textContent = fmtDur(now - act.cur.t0);
    }
    // «читаю контекст…» появляется не сразу, а после 6 с префилла — обновляем строку по таймеру
    if (act.cur.type === "think" && act.streamPhase === "prefill" && !act.thinkBuf) actCurText();
  }
  statusDot.textContent = "● " + act.dotLabel + "… " + fmtSpan(now - act.t0)
    + (pct ? " · " + pct : "") + (act.tps > 0 ? " · " + (act.tps >= 10 ? act.tps.toFixed(0) : act.tps.toFixed(1)) + " т/с" : "");
  statusDot.title = "Чем занят: " + act.textEl.textContent + " — клик: подробности";
}

/* ---- события агента ---- */
function actStatus(s, warn) {
  if (!act || !act.live) return false;
  act.lastStatus = s;
  act.warn = !!warn;
  actEntry("status", warn ? "⏳" : "·", s, "", !!warn);
  actLiveText("");
  actBar();
  return true;
}
function actStep(n, max, model) {
  if (!act || !act.live) return;
  act.step = n || 0; act.maxStep = max || 0; act.model = model || act.model;
  act.warn = false;
  act.tps = 0; act.streamPhase = "";
  if (act.cur && act.cur.type === "think") { actCurText(); actFoot(); return; }
  actEntry("think", "🧠", actThinkText());
  actFoot();
}
function actThink(delta) {
  if (!act || !act.live) return;
  if (!act.cur || act.cur.type !== "think") actEntry("think", "🧠", actThinkText());
  act.thinkBuf = (act.thinkBuf + delta).slice(-3000);
  act.thinkEl.classList.remove("hidden");
  act.thinkBody.textContent = act.thinkBuf;
  act.thinkBody.scrollTop = act.thinkBody.scrollHeight;
  actLiveText(act.thinkBuf.trim().slice(-600));    // хвост размышлений виден и без раскрытия панели
  actCurText();
}
function actProgress(ev) {
  if (!act || !act.live) return;
  act.gen = ev.gen || 0;
  act.content = ev.content || 0;
  act.tps = ev.tps || 0;
  act.streamPhase = ev.phase || "";
  act.promptTok = ev.prompt_tokens || act.promptTok;
  if (act.cur && act.cur.type === "think") {
    act.cur.phase = act.content ? "write" : "think";
    actCurText();
  } else if ((ev.gen || ev.phase === "prefill") && (!act.cur || act.cur.type === "status")) {
    actEntry("think", "🧠", actThinkText());
    actCurText();
  }
  actMetrics();
  actFoot();
}
function actText(delta) {
  if (!act || !act.live) return;
  act.content += delta.length;
  actLiveText("");                                   // текст ответа идёт в пузырь — хвост мыслей не нужен
  if (act.cur && act.cur.type === "think") { act.cur.phase = "write"; actCurText(); }
  else if (!act.cur || act.cur.type === "status") actEntry("think", "✍️", "пишу ответ…");
}
function actTextDone() {               // текстовый блок дописан — закрываем шаг «пишу ответ»
  if (act && act.live && act.cur && act.cur.phase === "write") actEndCur();
}
function actTool(line, name, args) {
  if (!act || !act.live) return;
  const b = toolBrief(name, args);
  actLiveText("");
  const row = actEntry("tool", b.icon, b.title, b.detail);
  if (row && act.cur) act.cur.line = line;
}
function actFinish() {
  if (!act || !act.live) return;
  actEndCur();
  act.live = false;
  clearInterval(act.timer);
  act.timer = null;
  if (actPoll) { clearInterval(actPoll); actPoll = null; }
  act.el.classList.remove("live");
  actLiveText("");
  const ls = (act.lastStatus || "").toLowerCase();
  let icon = "✔", text = "Готово";
  if (ls.includes("остановлено")) { icon = "■"; text = "Остановлено"; }
  else if (ls.includes("уже работаю")) { icon = "⚠"; text = "Не запущено"; }
  else if (ls.startsWith("⚠️ ошибка") || ls.startsWith("ошибка")) { icon = "⚠"; text = "Ошибка"; }
  else if (act.warn && (ls.includes("не удалось") || ls.includes("не получилось"))) {
    icon = "⚠"; text = "Ошибка";
  }
  if (act.outcome === "timeout") { icon = "◷"; text = "Время истекло"; }
  else if (act.outcome === "error") { icon = "⚠"; text = "Ошибка"; }
  else if (act.outcome === "stopped") { icon = "■"; text = "Остановлено"; }
  else if (act.outcome === "incomplete" || (icon === "✔" && act.progressPct != null && act.progressPct < 100)) {
    icon = "◐"; text = "Работа не завершена";
  }
  if (act.progressPct == null) act.barEl.classList.add("hidden");   // «бегущая» полоса — только пока идёт работа
  act.iconEl.textContent = icon;
  act.textEl.textContent = text;
  const n = act.logEl.children.length;
  const tok = act.genTotal + act.gen;
  act.subEl.textContent = (act.progressPct != null ? act.progressPct + "% · " : "") + fmtSpan(Date.now() - act.t0)
    + " · " + n + " " + plural(n, ["шаг", "шага", "шагов"])
    + (tok ? " · ≈" + fmtTok(tok) + " ток." : "");
  act.el.classList.add("done");
  act.el.classList.toggle("warn", icon === "⚠");
  act.rowEl.title = "Что делал агент — клик: хронология";
}

/* страницу перезагрузили во время задачи — SSE уже нет, восстанавливаем грубую хронологию по /api/state */
function actFromState(a) {
  if (!act || !act.live || !a) return;
  act.step = a.step || 0; act.maxStep = a.max_step || 0; act.model = a.model || act.model;
  act.tps = a.tps || 0; act.streamPhase = a.stream_phase || ""; act.promptTok = a.prompt_tokens || act.promptTok;
  if (a.stopping && !act.stopping) { act.stopping = true; actEntry("status", "⏳", "⏹ останавливаю…", "", true); }
  const key = (a.phase || "") + "|" + (a.tool || "") + "|" + (a.step || 0) + "|" + (a.phase === "status" ? a.text : "");
  const staleTool = a.phase === "think" && act.cur && act.cur.type === "tool";
  if (key !== act.stateKey || staleTool) {
    act.stateKey = key;
    act.lastStatus = a.text || act.lastStatus;
    if (a.phase === "tool") { const b = toolBrief(a.tool, a.args || {}); actEntry("tool", b.icon, b.title, b.detail); }
    else if (a.phase === "think" || a.phase === "text") {
      actEntry("think", a.phase === "text" ? "✍️" : "🧠", "");
      act.cur.phase = a.phase === "text" ? "write" : "think";
      if (a.since) act.cur.t0 = a.since * 1000;      // фаза началась раньше F5 — таймер и «читаю контекст» честные
      actCurText();
    } else actEntry("status", a.phase === "ask" ? "❓" : "·", a.text || "работаю…");
    actBar();
  }
  if (a.gen) { act.gen = a.gen; actCurText(); }
  if (a.think_tail && act.streamPhase !== "prefill") actLiveText(a.think_tail.trim().slice(-600));
  actMetrics();
  actTick();
}
async function actPollState() {
  if (!act || !act.live) return;
  let st;
  try { st = await (await fetch("/api/state")).json(); } catch (e) { return; }
  if (!act || !act.live) return;
  renderTodos(st.todos);
  if (!st.busy) { act.outcome = st.last_outcome; finish(); return; }        // задача закончилась, пока страница была без SSE
  actFromState(st.activity);
}

function mediaFile(p) { return "/file?p=" + encodeURIComponent(p); }

function addMedia(paths) {
  if (!streamMsg) streamReset();
  const strip = document.createElement("div");
  strip.className = "media-strip";
  for (const p of paths) {
    const ext = p.split(".").pop().toLowerCase();
    if (["png", "jpg", "jpeg", "webp", "gif"].includes(ext)) {
      const img = document.createElement("img");
      img.src = mediaFile(p);
      img.title = p;
      img.onclick = () => window.open(mediaFile(p), "_blank");
      strip.appendChild(img);
    } else if (ext === "mp4" || ext === "webm") {
      const v = document.createElement("video");
      v.src = mediaFile(p); v.controls = true; v.loop = true; v.muted = true;
      strip.appendChild(v);
    } else if (ext === "html" || ext === "htm") {
      // игра/страница — живой предпросмотр во фрейме + ссылка «открыть»
      const wrap = document.createElement("div");
      wrap.className = "html-frame";
      const bar = document.createElement("div");
      bar.className = "html-bar";
      const label = document.createElement("span");
      label.textContent = "▶ " + p.split(/[\\/]/).pop();
      const open = document.createElement("a");
      open.href = mediaFile(p); open.target = "_blank"; open.textContent = "открыть ↗";
      bar.appendChild(label); bar.appendChild(open);
      const fr = document.createElement("iframe");
      fr.src = mediaFile(p);
      fr.setAttribute("sandbox", "allow-scripts allow-pointer-lock allow-same-origin");
      wrap.appendChild(bar); wrap.appendChild(fr);
      strip.appendChild(wrap);
    }
  }
  if (strip.children.length) { streamMsg.appendChild(strip); scrollEnd(); }
}

function showNotify(text) {
  if (!streamMsg) streamReset();
  const n = document.createElement("div");
  n.className = "notice";
  n.textContent = "📣 " + text;
  streamMsg.appendChild(n);
  scrollEnd();
}

/* ---------- строка-коллапс инструмента ---------- */
const TOOL_META = {
  write_file:   ["📝", "Пишу файл",           a => a.path || ""],
  edit_file:    ["✏️", "Правлю файл",         a => a.path || ""],
  read_file:    ["📖", "Читаю файл",          a => a.path + (a.offset ? " с " + a.offset : "")],
  list_dir:     ["📁", "Смотрю папку",        a => a.path || ""],
  find_files:   ["🔎", "Ищу файлы",           a => a.pattern || ""],
  grep:         ["🔍", "Ищу в файлах",        a => a.pattern || ""],
  run_cmd:      ["⚙️", "Выполняю команду",    a => (a.background ? "[фон] " : "") + (a.command || "")],
  task_output:  ["⏳", "Фоновая задача",      a => (a.task_id || "") + " " + (a.action || "")],
  restore_file: ["↩️", "Откатываю файл",      a => a.path || ""],
  notify_user:  ["📣", "Сообщение",           a => (a.text || "").slice(0, 90)],
  search_sessions: ["🔎", "Ищу в диалогах",   a => a.query || ""],
  todo:         ["📋", "Обновляю план",       a => (a.todos || []).length + " шаг(ов)"],
  web_search:   ["🌐", "Ищу в интернете",     a => a.query || ""],
  web_fetch:    ["🌐", "Читаю страницу",      a => a.url || ""],
  save_memory:  ["🧠", "Запоминаю",           a => (a.text || "").slice(0, 90)],
  load_skill:   ["📚", "Читаю скилл",         a => a.name || ""],
  save_skill:   ["📚", "Сохраняю скилл",      a => a.name || ""],
  delegate:     ["🤖", "Субагент работает",   a => (a.run_in_background ? "[фон] " : "") + (a.task || "").slice(0, 90)],
  delegate_result: ["🤖", "Результат субагента", a => a.task_id || ""],
  projects:     ["🗂", "Проекты",             a => (a.action || "list") + (a.name ? " " + a.name : "")],
  cron:         ["⏰", "Фоновые задачи",      a => (a.action || "list") + (a.name ? " " + a.name : "")],
  gen_image:    ["🎨", "Генерирую картинку",  a => (a.prompt || "").slice(0, 90)],
  gen_video:    ["🎬", "Делаю видео",         a => (a.motion_prompt || "").slice(0, 90)],
  vision_check: ["👀", "Проверяю картинку",   a => (a.question || "").slice(0, 90)],
  ask_user:     ["❓", "Вопрос",              a => (a.question || "").slice(0, 90)],
};

function addToolLine(name, args) {
  const [icon, title, detail] = (TOOL_META[name] || ["🔧", name, () => ""]);
  const line = document.createElement("div");
  line.className = "tool-line";
  line.innerHTML = `
    <span class="t-icon">${icon}</span>
    <span class="t-title">${title}</span>
    <span class="t-detail"></span>
    <span class="t-spin">…</span>
    <span class="t-time"></span>
    <span class="t-chev">▸</span>
    <div class="t-result"></div>`;
  line.querySelector(".t-detail").textContent = detail(args || {});
  line.onclick = () => line.classList.toggle("open");
  if (!streamMsg) streamReset();
  streamMsg.appendChild(line);
  scrollEnd();
  return line;
}

function renderResult(el, preview, name) {
  const box = el.querySelector(".t-result");
  if (name === "edit_file" && preview && preview.includes("--- ДИФ ---")) {
    box.innerHTML = "";
    for (const ln of preview.split("\n")) {
      const d = document.createElement("div");
      if (ln.startsWith("+ ")) d.className = "d-add";
      else if (ln.startsWith("- ")) d.className = "d-del";
      d.textContent = ln;
      box.appendChild(d);
    }
  } else {
    box.textContent = preview || "";
  }
}

function finishToolLine(line, preview, name, durMs) {
  if (!line) return;
  line.classList.add("done");
  if (durMs != null) line.querySelector(".t-time").textContent = fmtDur(durMs);
  renderResult(line, preview, name);
}

/* карточка изменения файлов (как «1 file changed +267») */
function addFileChangeCard(path, ok) {
  if (!streamMsg) streamReset();
  const card = document.createElement("div");
  card.className = "file-change";
  const add = ok ? "+1" : "!";
  card.innerHTML = `<div class="fc-line">
    <span>📝 ${path.replace(/^.*[\\/]/, "")}</span>
    <span class="spacer" style="flex:1"></span>
    <span class="fc-add">${add}</span>
    <span class="fc-bar" style="width:${ok ? 18 : 8}px;${ok ? "" : "background:var(--danger)"}"></span>
  </div>`;
  card.title = path;
  streamMsg.appendChild(card);
  scrollEnd();
}

/* ---------- панель задач (todo) ---------- */
function renderTodos(todos) {
  if (act && act.live) { act.todos = Array.isArray(todos) ? todos : []; actMetrics(); }   // план = процент выполнения
  if (!todos || !todos.length) {
    todosBox.classList.add("hidden");
    todosHead.classList.add("hidden");
    todosBox.innerHTML = "";
    return;
  }
  todosBox.classList.remove("hidden");
  todosHead.classList.remove("hidden");
  todosBox.innerHTML = "";
  const icon = { pending: "○", in_progress: "◐", done: "●" };
  for (const t of todos) {
    const d = document.createElement("div");
    d.className = "todo-item " + (t.status || "pending");
    d.title = t.task;
    d.textContent = icon[t.status || "pending"] + " " + t.task;
    todosBox.appendChild(d);
  }
}

/* ---------- сессии ---------- */
function fmtAge(ts) {
  const s = Math.max(1, (Date.now() / 1000 - ts) | 0);
  if (s < 3600) return Math.round(s / 60) + "м";
  if (s < 86400) return Math.round(s / 3600) + "ч";
  return Math.round(s / 86400) + "д";
}

let archiveMode = false;
let projFold = JSON.parse(localStorage.getItem("klod_proj_fold") || "{}"); // свёрнутые проекты
let projAll = new Set();   // проекты с раскрытым «показать все»

function activeProjectName() {
  const p = projectsCache.find(p => p.active);
  return p ? p.name : null;
}

function sessionItem(s, projName, opts) {
  opts = opts || {};
  const b = document.createElement("button");
  const isActive = s.id === currentSessionId && projName === activeProjectName();
  b.className = "session-item" + (isActive ? " active" : "");
  b.innerHTML = `<span class="dot"></span><span class="s-title"></span>` +
    (opts.projBadge ? `<span class="s-proj"></span>` : "") + `<span class="s-age"></span>`;
  b.querySelector(".s-title").textContent = s.title + (s.snippet ? " — " + s.snippet : "");
  if (opts.projBadge) b.querySelector(".s-proj").textContent = "@" + projName;
  b.querySelector(".s-age").textContent = fmtAge(s.ts);
  b.title = s.title + (s.snippet ? "\n…" + s.snippet : "") +
    " · Shift-клик — " + (s.pinned ? "открепить" : "закрепить") +
    (s.archived ? " · в архиве" : "");
  b.dataset.id = s.id;
  b.dataset.meta = JSON.stringify({ pinned: !!s.pinned, archived: !!s.archived, title: s.title, project: projName });
  b.onclick = e => {
    if (e.shiftKey) {   // как в Hermes: shift-клик по чату = закрепить/открепить
      e.preventDefault();
      sessOp(s.id, "pin", { value: !s.pinned, src: projName });
      return;
    }
    openSession(projName, s.id);
  };
  return b;
}

async function openSession(projName, id) {
  if (busy) { setStatus("дождись завершения текущей задачи", true); return; }
  if (projName !== activeProjectName()) {
    await switchProject(projName, true);
    if (projName !== activeProjectName()) return;   // свитч не прошёл
  }
  resumeSession(id);
}

async function loadSessions() {
  sessionsBox.innerHTML = "";
  const q = (searchBox.value || "").trim();
  const deep = q.length >= 2;           // 2+ символа — сервер ищет и по тексту сообщений, по всем проектам
  if (deep) {
    let list = [];
    try { list = await (await fetch("/api/sessions?q=" + encodeURIComponent(q))).json(); } catch (e) { return; }
    for (const s of list.slice(0, 40)) {
      sessionsBox.appendChild(sessionItem(s, s.project, { projBadge: true }));
    }
    if (!list.length) {
      const d = document.createElement("div");
      d.className = "empty-note";
      d.textContent = "ничего не найдено";
      sessionsBox.appendChild(d);
    }
    return;
  }
  // дерево как в Hermes: «📌 Закреплённые» → «Проекты» → диалоги с точкой и временем
  let tree = [];
  try { tree = await (await fetch("/api/sessions?tree=1" + (archiveMode ? "&archived=1" : ""))).json(); } catch (e) { return; }

  if (!archiveMode) {
    // --- секция закреплённых (все проекты) ---
    const pinned = [];
    for (const g of tree) for (const s of g.sessions) if (s.pinned) pinned.push([s, g.name]);
    const pinHead = document.createElement("div");
    pinHead.className = "sidebar-section pin-head";
    pinHead.innerHTML = `<span class="sect-ico">📌</span>Закреплённые`;
    if (pinned.length) sessionsBox.appendChild(pinHead);
    const hint = document.createElement("div");
    hint.className = "side-hint";
    hint.textContent = "Shift-клик по чату, чтобы закрепить";
    if (pinned.length) sessionsBox.appendChild(hint);
    if (pinned.length) {
      const box = document.createElement("div");
      box.className = "proj-sessions";
      for (const [s, proj] of pinned) box.appendChild(sessionItem(s, proj, { projBadge: true }));
      sessionsBox.appendChild(box);
    }
  }

  // --- заголовок «Проекты» (кнопка «+ проект» переезжает из статики в скролл) ---
  const ph = document.createElement("div");
  ph.className = "sidebar-section sect-row";
  const phLabel = document.createElement("span");
  phLabel.innerHTML = `Проекты`;
  ph.appendChild(phLabel);
  ph.appendChild(btnProjectNew);
  sessionsBox.appendChild(ph);

  for (const g of tree) {
    const folded = !!projFold[g.name];
    const row = document.createElement("button");
    row.className = "proj-row" + (folded ? " folded" : "");
    row.innerHTML = `<span class="p-chev">▾</span><span class="p-icon" aria-hidden="true"></span><span class="p-name"></span>` +
      (g.active ? `<span class="p-act" title="активный проект">●</span>` : "");
    row.querySelector(".p-name").textContent = g.name;
    row.title = "проект «" + g.name + "» — код: " + g.path + (g.active ? " (активный)" : "");
    row.dataset.name = g.name;
    sessionsBox.appendChild(row);
    const box = document.createElement("div");
    box.className = "proj-sessions" + (folded ? " hidden" : "");
    row.onclick = () => {
      const nowFolded = !box.classList.contains("hidden");
      projFold[g.name] = nowFolded;
      localStorage.setItem("klod_proj_fold", JSON.stringify(projFold));
      row.classList.toggle("folded", nowFolded);
      box.classList.toggle("hidden", nowFolded);
    };
    // закреплённые уже показаны в своей секции — в списке проекта не дублируем
    const unpinned = g.sessions.filter(s => !s.pinned);
    const shown = projAll.has(g.name) ? unpinned : unpinned.slice(0, 8);
    for (const s of shown) box.appendChild(sessionItem(s, g.name));
    const totalAll = g.total;   // закреплённые остаются в общем счётчике
    if (!archiveMode && totalAll > shown.length + (g.sessions.length - unpinned.length)) {
      const more = document.createElement("button");
      more.className = "proj-more";
      more.textContent = projAll.has(g.name) ? "свернуть" : "Показать все сессии (" + totalAll + ")";
      more.onclick = () => { projAll.has(g.name) ? projAll.delete(g.name) : projAll.add(g.name); loadSessions(); };
      box.appendChild(more);
    }
    if (!g.sessions.length) {
      const d = document.createElement("div");
      d.className = "empty-note";
      d.textContent = archiveMode ? "архива нет" : "диалогов нет";
      box.appendChild(d);
    }
    sessionsBox.appendChild(box);
  }
}

/* ---------- контекстное меню (как в Hermes: правый клик по диалогу/проекту) ---------- */
const ctxMenu = document.getElementById("ctx-menu");
const pmModal = document.getElementById("prompt-modal");
const pmTitle = document.getElementById("pm-title");
const pmInput = document.getElementById("pm-input");
const pmOkBtn = document.getElementById("pm-ok");
const pmCancelBtn = document.getElementById("pm-cancel");
const btnArchive = document.getElementById("btn-archive");

function closeCtx() { ctxMenu.classList.add("hidden"); ctxMenu.innerHTML = ""; }
document.addEventListener("click", e => { if (!ctxMenu.contains(e.target)) closeCtx(); });
window.addEventListener("blur", closeCtx);
sessionsBox.addEventListener("scroll", closeCtx);

function ctxButton(it) {
  const b = document.createElement("button");
  b.className = "ctx-item" + (it.danger ? " danger" : "") + (it.sub ? " has-sub" : "");
  b.innerHTML = `<span class="ci-icon"></span><span class="ci-label"></span>` +
    (it.sub ? `<span class="ci-chev">▸</span>` : "");
  b.querySelector(".ci-icon").textContent = it.icon || "";
  b.querySelector(".ci-label").textContent = it.label;
  if (it.sub) {
    const sm = document.createElement("div");
    sm.className = "ctx-sub";
    for (const s of it.sub) {
      const sb = document.createElement("button");
      sb.className = "ctx-item" + (s.danger ? " danger" : "");
      sb.innerHTML = `<span class="ci-icon"></span><span class="ci-label"></span>`;
      sb.querySelector(".ci-icon").textContent = s.icon || "";
      sb.querySelector(".ci-label").textContent = s.label;
      sb.onclick = ev => { ev.stopPropagation(); closeCtx(); s.fn(); };
      sm.appendChild(sb);
    }
    b.appendChild(sm);
  } else {
    b.onclick = () => { closeCtx(); it.fn(); };
  }
  return b;
}

function openCtx(x, y, items) {
  ctxMenu.innerHTML = "";
  for (const it of items) {
    if (it.sep) {
      const d = document.createElement("div");
      d.className = "ctx-sep";
      ctxMenu.appendChild(d);
      continue;
    }
    ctxMenu.appendChild(ctxButton(it));
  }
  ctxMenu.classList.remove("hidden");
  const r = ctxMenu.getBoundingClientRect();
  ctxMenu.style.left = Math.max(4, Math.min(x, window.innerWidth - r.width - 6)) + "px";
  ctxMenu.style.top = Math.max(4, Math.min(y, window.innerHeight - r.height - 6)) + "px";
}

/* маленькая модалка ввода текста (переименования, подтверждения) */
function askText(title, value, onOk) {
  pmTitle.textContent = title;
  pmInput.value = value || "";
  pmModal.classList.remove("hidden");
  pmInput.focus();
  pmInput.select();
  const done = v => {
    pmModal.classList.add("hidden");
    pmOkBtn.onclick = null; pmCancelBtn.onclick = null; pmInput.onkeydown = null;
    if (v !== null) onOk(v);
  };
  pmOkBtn.onclick = () => done(pmInput.value.trim());
  pmCancelBtn.onclick = () => done(null);
  pmInput.onkeydown = e => {
    if (e.key === "Enter") done(pmInput.value.trim());
    else if (e.key === "Escape") done(null);
  };
}

async function sessOp(id, action, extra) {
  try {
    const r = await fetch("/api/session/op", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({ id, action }, extra || {})) });
    const data = await r.json();
    if (action === "delete" && data.ok && id === currentSessionId) await doNew();
    if (data.msg) setStatus(data.msg, !data.ok);
  } catch (e) { setStatus("ошибка: " + e.message, true); }
  loadSessions();
}

async function exportSession(id, src) {
  try {
    const r = await fetch("/api/session/export?id=" + encodeURIComponent(id) +
      (src ? "&project=" + encodeURIComponent(src) : ""));
    if (!r.ok) { setStatus("экспорт не удался", true); return; }
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "session_" + id + ".md";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    setStatus("Экспортировал диалог в .md — смотрим загрузки");
  } catch (e) { setStatus("ошибка: " + e.message, true); }
}

sessionsBox.addEventListener("contextmenu", e => {
  const row = e.target.closest(".proj-row");
  if (row && row.dataset.name) { e.preventDefault(); openProjectMenu(row.dataset.name, e.clientX, e.clientY); return; }
  const b = e.target.closest(".session-item");
  if (!b || !b.dataset.id) return;
  e.preventDefault();
  const id = b.dataset.id;
  const meta = JSON.parse(b.dataset.meta || "{}");
  const src = meta.project || activeProjectName();
  openCtx(e.clientX, e.clientY, [
    { icon: "✏️", label: "Переименовать",
      fn: () => askText("Переименовать диалог", meta.title, v => sessOp(id, "rename", { title: v, src })) },
    { icon: "📌", label: meta.pinned ? "Открепить" : "Закрепить",
      fn: () => sessOp(id, "pin", { value: !meta.pinned, src }) },
    { sep: true },
    { icon: "🆔", label: "Копировать ID",
      fn: () => { navigator.clipboard.writeText(id); setStatus("ID в буфере: " + id); } },
    { icon: "📤", label: "Экспорт (.md)", fn: () => exportSession(id, src) },
    { icon: "🗂", label: "Переместить в проект",
      sub: projectsCache.filter(p => p.name !== src)
        .map(p => ({ icon: "📁", label: p.name + (p.active ? " ●" : ""),
          fn: () => sessOp(id, "move", { project: p.name, src }) })) },
    { sep: true },
    meta.archived
      ? { icon: "♻️", label: "Из архива", fn: () => sessOp(id, "archive", { value: false, src }) }
      : { icon: "🗄", label: "В архив", fn: () => sessOp(id, "archive", { value: true, src }) },
    { icon: "🗑", label: "Удалить", danger: true,
      fn: () => askText("Удалить диалог? Введи «да» для подтверждения", "",
        v => { if (v.toLowerCase() === "да" || v.toLowerCase() === "da") sessOp(id, "delete", { src });
               else setStatus("удаление отменено"); }) },
  ]);
});

btnArchive.onclick = () => {
  archiveMode = !archiveMode;
  btnArchive.classList.toggle("on", archiveMode);
  btnArchive.textContent = archiveMode ? "↩ к диалогам" : "Архив диалогов";
  btnArchive.title = archiveMode ? "Вернуться к обычному списку" : "Показать архив";
  loadSessions();
};

async function projectOp(body) {
  try {
    const r = await fetch("/api/project/op", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await r.json();
    if (data.msg) setStatus(data.msg, !data.ok);
  } catch (e) { setStatus("ошибка: " + e.message, true); }
  await loadProjects();
  await loadSessions();
}

function openProjectMenu(name, x, y) {
  openCtx(x, y, [
    { icon: "●", label: "Сделать активным",
      sub: projectsCache.map(p => ({ icon: p.active ? "●" : "", label: p.name,
        fn: () => switchProject(p.name) })) },
    { sep: true },
    { icon: "✏️", label: "Переименовать проект",
      fn: () => askText("Новое имя проекта «" + name + "»", name,
        v => projectOp({ name, action: "rename", new_name: v })) },
    { icon: "📁", label: "Добавить папку (новый проект)", fn: () => openProjectModal() },
    { sep: true },
    { icon: "📂", label: "Показать в папке (код)",
      fn: () => projectOp({ name, action: "open", target: "code" }) },
    { icon: "🗄", label: "Показать в папке (данные)",
      fn: () => projectOp({ name, action: "open", target: "data" }) },
    { icon: "📋", label: "Копировать путь",
      fn: () => { const pr = projectsCache.find(p => p.name === name);
        navigator.clipboard.writeText(pr ? pr.path : "");
        setStatus("Путь в буфере: " + (pr ? pr.path : "?")); } },
    { sep: true },
    { icon: "🗑", label: "Убрать проект из списка", danger: true,
      fn: () => askText("Убрать «" + name + "» из списка? Код и данные сохранятся. Введи имя проекта", "",
        v => { if (v === name) projectOp({ name, action: "delete" });
               else setStatus("имя не совпало — отмена"); }) },
  ]);
}

let currentSessionId = null;

function clearChat(hello) {
  chat.innerHTML = "";
  stickBottom = true;   // новая сессия — начинаем снизу
  actDispose();
  streamMsg = null; streamParts = []; streamDiv = null; statusEl = null;
  if (hello) {
    const s = document.createElement("div");
    s.className = "status-line";
    s.textContent = hello;
    chat.appendChild(s);
  }
}

async function resumeSession(id) {
  if (busy) return;
  try {
    const r = await fetch("/api/resume", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }) });
    if (!r.ok) { return; }
    const data = await r.json();
    currentSessionId = id;
    clearChat();
    updateCtx(null);
    let openLine = null;
    for (const m of data.messages || []) {
      if (m.role === "user") {
        addUser(m.content || "");
      } else if (m.role === "assistant") {
        const msg = addWho("klod", "Clone Code");
        if (m.content) {
          const d = document.createElement("div");
          d.className = "bubble-md";
          d.innerHTML = marked.parse(m.content, { breaks: true });
          msg.appendChild(d);
          addMeta(msg, m.content);
        }
        for (const tc of m.tool_calls || []) {
          let args = {};
          try { args = JSON.parse(tc.function.arguments || "{}"); } catch (e) {}
          openLine = addToolLine(tc.function.name, args);
        }
      } else if (m.role === "tool" && openLine) {
        finishToolLine(openLine, (m.content || "").slice(0, 4000), "", null);
        openLine = null;
      }
    }
    crumbSession.textContent = (data.messages || []).find(m => m.role === "user")?.content?.slice(0, 60) || id;
    loadSessions();
  } catch (e) { setStatus("не удалось загрузить диалог: " + e.message, true); }
}

/* ---------- проекты (как профили в Hermes) ---------- */
let projectsCache = [];

async function loadProjects() {
  let list = [];
  try { list = await (await fetch("/api/projects")).json(); } catch (e) { return; }
  projectsCache = list;
}

async function switchProject(name, silent) {
  if (busy) { setStatus("дождись завершения текущей задачи", true); loadProjects(); return; }
  try {
    const r = await fetch("/api/project/switch", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
    const data = await r.json();
    if (!data.ok) { setStatus(data.msg || "не переключилось", true); loadProjects(); return; }
    if (!silent) {
      clearChat("— проект «" + name + "»: своя память, скиллы и диалоги —");
      crumbSession.textContent = "проект: " + name;
      renderTodos([]);
    }
    await loadProjects();
    await loadSessions();
    if (!silent) setStatus(data.msg);
  } catch (e) { setStatus("ошибка: " + e.message, true); }
}

/* ---------- модалка нового проекта: выбор папки в системном проводнике ---------- */
const modalOverlay = document.getElementById("modal-overlay");
const npName = document.getElementById("np-name");
const npPath = document.getElementById("np-path");
const npPick = document.getElementById("np-pick");
const npCancel = document.getElementById("np-cancel");
const npOk = document.getElementById("np-ok");
const npSel = document.getElementById("np-sel");

function openProjectModal() {
  npName.value = "";
  npSel.textContent = "";
  modalOverlay.classList.remove("hidden");
  npName.focus();
}

function closeProjectModal() { modalOverlay.classList.add("hidden"); }

npPick.onclick = async () => {
  npPick.disabled = true;
  npSel.textContent = "";
  npPick.textContent = "открываю проводник…";
  try {
    const r = await fetch("/api/fs/pick", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ start: npPath.value.trim() }) });
    const d = await r.json();
    if (d.ok && d.path) npPath.value = d.path;
    else if (!d.ok) npSel.textContent = d.msg || "папку не выбрал";
  } catch (e) { npSel.textContent = "ошибка: " + e.message; }
  npPick.disabled = false;
  npPick.textContent = "📁 Выбрать папку…";
};

function parentPath(p) {
  const norm = p.replace(/[\\\/]+$/, "");                 // "E:\a\b" -> "E:\a\b", "E:\" -> "E:"
  const i = Math.max(norm.lastIndexOf("\\"), norm.lastIndexOf("/"));
  if (i < 0) return "";                                    // уже диск -> список дисков
  const up = norm.slice(0, i + 1);                         // "E:\a\"
  return (up === p) ? "" : up;                             // застрахуемся от залипания на месте
}

npCancel.onclick = closeProjectModal;
modalOverlay.onclick = e => { if (e.target === modalOverlay) closeProjectModal(); };
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && !modalOverlay.classList.contains("hidden")) closeProjectModal();
});

npOk.onclick = () => {
  const name = npName.value.trim();
  if (!name || !/^[a-zA-Z0-9_-]+$/.test(name)) { npSel.textContent = "имя: латиница, цифры, - и _"; return; }
  const path = npPath.value.trim();
  fetch("/api/project/create", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, path: path || undefined }) })
    .then(r => r.json())
    .then(data => {
      if (!data.ok) { npSel.textContent = data.msg; return; }
      closeProjectModal();
      return fetch("/api/project/switch", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: data.name }) })
        .then(() => {
          clearChat("— новый проект «" + data.name + "» создан и активирован —");
          crumbSession.textContent = "проект: " + data.name;
          renderTodos([]);
          return loadProjects();
        })
        .then(() => loadSessions())
        .then(() => setStatus(data.msg));
    })
    .catch(e => { npSel.textContent = "ошибка: " + e.message; });
};

btnProjectNew.onclick = openProjectModal;

/* ---------- вопрос с вариантами ---------- */
function showAsk(question, options) {
  askBox.innerHTML = "";
  const card = document.createElement("div");
  card.className = "ask-card";
  card.innerHTML = `<div class="q"></div><div class="ask-opts"></div>`;
  card.querySelector(".q").textContent = question;
  const opts = card.querySelector(".ask-opts");
  options.forEach((o, i) => {
    const b = document.createElement("button");
    b.className = "ask-opt";
    b.textContent = (i + 1) + ". " + o;
    b.onclick = () => answerAsk(o, b);
    opts.appendChild(b);
  });
  askBox.appendChild(card);
  askBox.classList.remove("hidden");
}

function answerAsk(text, btn) {
  askBox.querySelectorAll(".ask-opt").forEach(b => b.classList.remove("picked"));
  if (btn) btn.classList.add("picked");
  fetch("/api/answer", { method: "POST", headers: { "Content-Type": "application/json" },
                         body: JSON.stringify({ text }) });
  setTimeout(() => askBox.classList.add("hidden"), 400);
}

/* ---------- поток событий ---------- */
const taskLimit = document.getElementById("task-limit");
const taskNote = document.getElementById("task-limit-note");
const defaultNote = taskNote.textContent;
taskLimit.onchange = () => {
  taskNote.textContent = +taskLimit.value
    ? "Только следующая задача. Разрешения не меняются. Вопросы отложим, после проверки можем закончить раньше."
    : defaultNote;
};
function showDeadline(until) {
  taskLimit.disabled = true;
  taskNote.textContent = "Работа до " + new Date(until * 1000).toLocaleString("ru-RU", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"
  }) + " · Вопросы отложены до отчёта";
}

async function sendStream(text) {
  const resp = await fetch("/api/send", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, minutes: Number(taskLimit.value) }),
  });
  if (resp.status === 409) { agentStatus("уже работаю над предыдущей задачей (другое окно)", true); return; }
  if (!resp.ok) throw new Error("HTTP " + resp.status);
  taskLimit.disabled = true;
  const reader = resp.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  let curLine = null;
  let lineStart = 0;
  const finishLine = (ev) => finishToolLine(curLine, ev.preview, ev.name,
    lineStart ? Date.now() - lineStart : null);
  while (true) {
    // ОБЯЗАТЕЛЬНО await: без него read() возвращает Promise, done/value — undefined,
    // и цикл крутится синхронно millions раз/с — страница полностью замерзает
    // (ни прогресса, ни Стопа — «стоит пару часов и ничего не делает»)
    const { done, value } = await reader.read();
    if (done) {
      if (busy) throw new Error("Поток прервался до получения итога");
      break;
    }
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const raw = buf.slice(0, idx); buf = buf.slice(idx + 2);
      if (!raw.startsWith("data:")) continue;
      let ev;
      try { ev = JSON.parse(raw.slice(5)); } catch (e) { continue; }
      handleEvent(ev, () => curLine, l => { curLine = l; lineStart = l ? Date.now() : 0; }, finishLine);
    }
  }
}

function handleEvent(ev, getLine, setLine, finishLine) {
  switch (ev.type) {
    case "status": agentStatus(ev.s, true); break;
    case "notify": showNotify(ev.text); break;
    case "step": actStep(ev.n, ev.max, ev.model); break;
    case "thinking": actThink(ev.s); break;
    case "progress": actProgress(ev); break;
    case "text_reset":
      finishAssistant();
      actTextDone();
      streamReset();
      break;
    case "text": streamText(ev.s); actText(ev.s); break;
    case "tool": {
      const l = addToolLine(ev.name, ev.args);
      actTool(l, ev.name, ev.args);
      setLine(l);
      break;
    }
    case "tool_result":
      actEndCur();                       // шаг инструмента закрыт (длительность — в хронологии)
      finishLine(ev);
      if (ev.name === "write_file" || ev.name === "edit_file") {
        const a = null; // путь уже виден в строке инструмента
      }
      if (ev.files && ev.files.length) addMedia(ev.files);
      setLine(null);
      break;
    case "state": renderTodos(ev.todos); break;
    case "usage":
      if (act) { act.usage = ev; actFoot(); }
      updateCtx(ev);
      if (ev.n_ctx && ev.prompt / ev.n_ctx >= 0.85) {
        agentStatus("⚠️ контекст почти полон (" + ctxPct(ev) + "%) — жми «⤺ сжать контекст»", true);
      }
      break;
    case "ask":
      showAsk(ev.question, ev.options || []);
      agentStatus("жду твой ответ (кнопки внизу или пиши в поле)");
      break;
    case "cron_done":
      agentStatus("⏰ cron «" + ev.name + "» выполнена — результат: " + ev.result_file, false);
      break;
    case "steer":
      agentStatus("⚡ получил твоё дополнение — корректирую план на лету");
      break;
    case "queued":
      agentStatus("🕐 в очереди: «" + (ev.text || "").slice(0, 60) + "» — выполнится после текущей задачи");
      break;
    case "queue_run":
      taskNote.textContent = "Задача из очереди · без таймера";
      actFinish();
      actStart("из очереди: " + (ev.text || "").slice(0, 70), "работаю");
      agentStatus("▶ взял задачу из очереди");
      break;
    case "deadline": showDeadline(ev.until); break;
    case "task_end": {
      if (act) act.outcome = ev.outcome;
      if (ev.usage) updateCtx(ev.usage);
      if (ev.todos) renderTodos(ev.todos);
      const shown = streamParts.join("");
      if (ev.text && ev.text !== shown) {
        if (shown && ev.text.startsWith(shown)) streamText(ev.text.slice(shown.length));
        else if (shown && ev.outcome === "incomplete" && streamDiv) {
          streamParts = [];
          streamText(ev.text);
        } else { streamReset(); streamText(ev.text); }
      }
      break;
    }
    case "done":
      if (act) act.outcome = ev.outcome;
      if (ev.usage) updateCtx(ev.usage);
      finish();
      break;
  }
}

function finish() {
  if (taskLimit.disabled) {
    taskLimit.value = "0";
    taskLimit.disabled = false;
    taskLimit.onchange();
  }
  busy = false;
  actFinish();
  finishAssistant();
  btnSend.disabled = false;
  btnStop.classList.add("hidden");
  btnStop.disabled = false;
  btnStop.title = "Остановить (Esc)";
  askBox.classList.add("hidden");          // вопрос остался без ответа (Стоп) — форму убираем
  statusDot.className = "ready";
  statusDot.textContent = "● готов";
  statusDot.title = "Готов";
  loadSessions();
  input.focus();
}

/* ---------- слэш-команды ---------- */
const SLASH_HELP = [
  "**Команды:**",
  "- `/new` — новый диалог (Ctrl+N)",
  "- `/compact` — сжать контекст в сводку",
  "- `/sessions` — список диалогов (слева)",
  "- `/todos` — текущий план задач",
  "- `/tools` — список инструментов",
  "- `/projects` — список проектов",
  "- `/project <имя>` — переключить проект",
  "- `/cron` — фоновые задачи по расписанию",
  "- `/model` — какая модель",
  "- `/context` — сколько контекста занято (токены, %)",
  "- `/stop` — остановить агента (Esc)",
  "- `/help` — эта справка",
].join("\n");

async function slash(text) {
  const cmd = text.split(/\s/)[0].toLowerCase();
  addUser(text);
  switch (cmd) {
    case "/help": {
      const m = addWho("klod", "Clone Code");
      m.appendChild(renderMd(SLASH_HELP));
      break;
    }
    case "/new": doNew(); break;
    case "/stop": doStop(); break;
    case "/todos": {
      const st = await (await fetch("/api/state")).json();
      const m = addWho("klod", "Clone Code");
      m.appendChild(renderMd(st.todos.length
        ? st.todos.map(t => `- ${t.status === "done" ? "✔" : t.status === "in_progress" ? "▶" : "○"} ${t.task}`).join("\n")
        : "План задач пуст."));
      break;
    }
    case "/tools": {
      const m = addWho("klod", "Clone Code");
      m.appendChild(renderMd(Object.entries(TOOL_META).map(([k, v]) => `- **${k}** — ${v[1].toLowerCase()}`).join("\n")));
      break;
    }
    case "/model": {
      const st = await (await fetch("/api/state")).json();
      const m = addWho("klod", "Clone Code");
      m.appendChild(renderMd(`Модель: **${st.model}** (локально, llama-server :8900). Режим: **${modeMeta(st.model_mode).label}** — сменить можно кликом по пилюле возле кнопки отправки${(st.custom_models || []).length ? `, свои GGUF: ${st.custom_models.map(c => c.name).join(", ")}` : ""}. Скиллы: ${st.skills.length ? st.skills.join(", ") : "нет"}.`));
      break;
    }
    case "/sessions": loadSessions(); setStatus("диалоги — в сайдбаре слева"); break;
    case "/context": {
      const st = await (await fetch("/api/state")).json();
      const m = addWho("klod", "Clone Code");
      const u = st.usage;
      if (!u || !u.n_ctx) {
        m.appendChild(renderMd("Контекст ещё не измерен — задай вопрос, и покажу занятые токены."));
        break;
      }
      const pct = ctxPct(u);
      const free = Math.max(0, u.n_ctx - u.prompt);
      const w = 40, filled = Math.round(w * pct / 100);
      m.appendChild(renderMd(
        "**Контекст модели**\n\n" +
        "`[" + "█".repeat(filled) + "·".repeat(w - filled) + "]` " + pct + "%\n\n" +
        "- занято: **" + u.prompt + "** tok (" + fmtK(u.prompt) + ")\n" +
        "- свободно: **" + free + "** tok (" + fmtK(free) + ")\n" +
        "- окно: **" + u.n_ctx + "** tok (" + fmtK(u.n_ctx) + ")\n" +
        "- сообщений в истории: **" + st.messages + "**\n" +
        "- источник: " + (u.estimated ? "оценка (сервер не вернул usage)" : "точно от сервера") + "\n\n" +
        (pct >= 85 ? "⚠️ Контекст почти полон — жми «⤺ сжать контекст» или `/compact`."
                   : "Норма. При 85%+ стоит сжать контекст (`/compact`).")));
      break;
    }
    case "/projects": {
      const list = await (await fetch("/api/projects")).json();
      const m = addWho("klod", "Clone Code");
      m.appendChild(renderMd(list.map(p =>
        `- **${p.name}**${p.active ? " ← активный" : ""} — код: \`${p.path}\``).join("\n") +
        "\n\nПереключить: `/project <имя>`, создать — «＋» над поиском."));
      break;
    }
    case "/project": {
      const name = text.split(/\s+/)[1];
      const m = addWho("klod", "Clone Code");
      if (!name) { m.appendChild(renderMd("Использование: `/project <имя>`. Список: `/projects`.")); break; }
      const r = await fetch("/api/project/switch", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
      const data = await r.json();
      if (data.ok) {
        clearChat("— проект «" + name + "»: своя память, скиллы и диалоги —");
        crumbSession.textContent = "проект: " + name;
        renderTodos([]);
        await loadProjects();
        await loadSessions();
        m.appendChild(renderMd("✅ " + data.msg));
      } else {
        m.appendChild(renderMd("⚠️ " + data.msg));
      }
      break;
    }
    case "/cron": {
      let jobs = [];
      try { jobs = await (await fetch("/api/cron")).json(); } catch (e) {}
      const m = addWho("klod", "Clone Code");
      m.appendChild(renderMd(jobs.length
        ? "**Фоновые задачи:**\n" + jobs.map(j =>
            `- **${j.name}** [${j.enabled ? "вкл" : "выкл"}] ${j.schedule} — ${j.last_run ? new Date(j.last_run * 1000).toLocaleString("ru-RU") : "ещё не запускалась"}\n  ${(j.prompt || "").slice(0, 100)}`).join("\n") +
          "\n\nУправляй через агента: «сделай задачу по cron …»"
        : "Фоновых задач нет. Скажи агенту: «добавь cron-задачу: каждые 30 минут проверяй …»"));
      break;
    }
    case "/compact": await doCompact(); break;
    default:
      setStatus("неизвестная команда — /help");
  }
}

async function doCompact() {
  if (busy) { setStatus("дождись завершения текущей задачи", true); return; }
  busy = true;
  btnSend.disabled = true;
  btnStop.classList.remove("hidden");
  statusDot.className = "busy";
  statusDot.textContent = "● сжимаю…";
  actStart("сжимаю контекст диалога в сводку (это вызов модели, ~30-60 c)", "сжимаю");
  try {
    const r = await fetch("/api/compact", { method: "POST" });
    const data = await r.json();
    if (act) { act.warn = !data.ok; act.lastStatus = data.ok ? "готово" : "ошибка: " + data.msg; }
    const m = addWho("klod", "Clone Code");
    m.appendChild(renderMd(data.ok ? "✅ " + data.msg : "⚠️ " + data.msg));
    crumbSession.textContent = "сжатый диалог";
    updateCtx((await (await fetch("/api/state")).json()).usage);
  } catch (e) { agentStatus("ошибка: " + e.message, true); }
  finish();
}

/* ---------- стоп ---------- */
async function doStop() {
  if (!busy) return;
  btnStop.disabled = true;                   // защита от двойного клика; вернётся в finish()
  btnStop.title = "Останавливаю… (обрываю запрос к модели и текущий инструмент)";
  agentStatus("⏹ останавливаю… (обрываю запрос к модели и запущенные команды)", true);
  try {
    const r = await fetch("/api/stop", { method: "POST" });
    const d = await r.json();
    if (!d.ok) agentStatus("останавливать нечего — агент не запущен", true);
  } catch (e) {
    agentStatus("ошибка остановки: " + e.message, true);
  }
}

/* ---------- отправка ---------- */
let pendingAttach = null;

/* файл-вложение добавляется к тексту в момент фактической отправки */
function withAttach(text) {
  if (!pendingAttach) return text;
  const t = text + `\n(прикреплён файл: ${pendingAttach})`;
  pendingAttach = null;
  attachName.textContent = "";
  return t;
}

/* ---------- сообщение во время задачи: вмешаться сейчас / в очередь ---------- */
const steerModal = document.getElementById("steer-modal");
const steerText = document.getElementById("steer-text");
const steerNowBtn = document.getElementById("steer-now");
const steerQueueBtn = document.getElementById("steer-queue");
const steerCancelBtn = document.getElementById("steer-cancel");
let steerPending = null;

function openSteerModal(text) {
  steerPending = text;
  steerText.textContent = text;
  steerModal.classList.remove("hidden");
}
function closeSteerModal() {
  steerModal.classList.add("hidden");
  steerPending = null;
}

async function sendBusy(kind) {              // kind: "steer" | "queue"
  const text = steerPending;
  closeSteerModal();
  if (!text) return;
  const full = withAttach(text);
  try {
    const r = await fetch("/api/" + kind, { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: full }) });
    if (r.status === 409) {
      const d = await r.json().catch(() => ({}));
      if (d && d.busy === false) {           // агент уже закончил — отправим как обычную задачу
        input.value = "";
        input.style.height = "auto";
        startTask(full);
        return;
      }
      input.value = text;                    // не потеряем текст
      setStatus("агент больше не занят — отправь сообщение ещё раз", true);
      return;
    }
    const d = await r.json();
    if (!d.ok) {
      setStatus(d.msg || "не отправилось", true);
      input.value = text;
      return;
    }
    input.value = "";
    input.style.height = "auto";
    addUser(full, kind === "steer" ? "⚡ вмешательство" : "🕐 в очереди");
    if (kind === "steer") setStatus("⚡ дополнение отправлено — агент скорректирует план на лету");
    else setStatus("🕐 поставлено в очередь — выполнится после текущей задачи");
  } catch (e) {
    setStatus("ошибка: " + e.message, true);
    input.value = text;
  }
}
steerNowBtn.onclick = () => sendBusy("steer");
steerQueueBtn.onclick = () => sendBusy("queue");
steerCancelBtn.onclick = closeSteerModal;
steerModal.onclick = e => { if (e.target === steerModal) closeSteerModal(); };
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && !steerModal.classList.contains("hidden")) { e.stopPropagation(); closeSteerModal(); }
}, true);

async function submit() {
  const text = input.value.trim();
  if (!text) return;
  // если ждём ответ на вопрос — отправляем как ответ
  if (!askBox.classList.contains("hidden")) {
    answerAsk(text, null);
    input.value = "";
    return;
  }
  if (text.startsWith("/")) {
    if (busy) { setStatus("слэш-команды — после завершения задачи", true); return; }
    input.value = "";
    await slash(text);
    return;
  }
  if (busy) { openSteerModal(text); return; }   // агент работает: сейчас или в очередь?
  input.value = "";
  input.style.height = "auto";
  startTask(withAttach(text));
}

async function startTask(full) {
  addUser(full);
  busy = true;
  btnSend.disabled = true;
  btnStop.classList.remove("hidden");
  statusDot.className = "busy";
  statusDot.textContent = "● работаю…";
  actStart("думаю…", "работаю");
  try {
    await sendStream(full);
  } catch (e) {
    if (act) act.outcome = "error";
    agentStatus("ошибка соединения: " + e.message, true);
  }
  if (busy) finish();
}

/* ---------- голосовой ввод (whisper ru на сервере) ---------- */
const btnMic = document.getElementById("btn-mic");
const MIC_MAX_MS = 120000;   // авто-стоп: 2 минуты речи максимум

let micRec = null;   // {stream, rec, chunks, timer}

function micState(cls, title) {
  btnMic.className = "round ghost mic" + (cls ? " " + cls : "");
  btnMic.replaceChildren(cls === "rec" ? "⏺" : cls === "busy" ? "…" :
    lineIcon("M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0z M5 10v2a7 7 0 0 0 14 0v-2 M12 19v3"));
  if (title !== undefined) btnMic.title = title;
}

async function micToggle() {
  if (micRec) { micRec.rec.stop(); return; }          // второй клик — стоп
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  } catch (e) {
    setStatus("микрофон недоступен (" + e.name + "). В нативном окне перезапусти " +
      "Clone Code, в браузере — разреши доступ к localhost в адресной строке", true);
    return;
  }
  const rec = new MediaRecorder(stream);
  const chunks = [];
  rec.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
  micRec = { stream, rec, chunks, timer: null };
  rec.onstop = () => micFinish();
  rec.start();
  micState("rec", "Идёт запись — клик, чтобы остановить и распознать");
  micRec.timer = setTimeout(() => { if (micRec && micRec.rec.state === "recording") micRec.rec.stop(); },
                            MIC_MAX_MS);
}

async function micFinish() {
  const { stream, rec, chunks, timer } = micRec;
  micRec = null;
  clearTimeout(timer);
  stream.getTracks().forEach(t => t.stop());
  micState("busy", "Распознаю речь…");
  try {
    // декодируем запись прямо в браузере: webm/opus -> float32 PCM 16к mono,
    // сервер получает готовый PCM (PyAV на его стороне не нужен)
    const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
    const pcm = await new OfflineAudioContext(1, 16000, 16000)
      .decodeAudioData(await blob.arrayBuffer());
    if (pcm.duration < 0.3) { micState("", ""); setStatus("слишком короткая запись", true); return; }
    const bytes = pcm.getChannelData(0).slice().buffer;
    const r = await fetch("/api/stt", { method: "POST", body: bytes });
    const data = await r.json();
    if (!data.ok) throw new Error(data.msg || "ошибка распознавания");
    if (!data.text) { micState("", ""); setStatus("речь не распознана — попробуй ещё раз", true); return; }
    const at = input.selectionStart ?? input.value.length;
    const pad = input.value && !/\s$/.test(input.value.slice(0, at)) ? " " : "";
    input.value = input.value.slice(0, at) + pad + data.text + input.value.slice(at);
    input.dispatchEvent(new Event("input"));
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
    micState("", "Голосовой ввод (русский) — клик: начать/остановить запись");
    setStatus("🎤 распознано: " + data.text.slice(0, 80));
  } catch (e) {
    micState("", "Голосовой ввод (русский) — клик: начать/остановить запись");
    setStatus("голосовой ввод: " + e.message, true);
  }
}

btnMic.onclick = micToggle;
micState("");

/* ---------- вложения ---------- */
btnAttach.onclick = () => fileInput.click();
fileInput.onchange = async () => {
  const f = fileInput.files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  setStatus("загружаю файл…");
  try {
    const r = await fetch("/api/upload", { method: "POST", body: fd });
    const data = await r.json();
    if (data.path) {
      pendingAttach = data.path;
      attachName.textContent = "📎 " + f.name;
      setStatus("файл готов — отправляй задачу");
    }
  } catch (e) { setStatus("ошибка загрузки: " + e.message, true); }
  fileInput.value = "";
};

/* ---------- новый диалог ---------- */
async function doNew() {
  if (busy) return setStatus("Дождись завершения задачи или нажми «Стоп»", true);
  try {
    const response = await fetch("/api/new", { method: "POST" });
    if (!response.ok) return setStatus(response.status === 409 ? "Агент занят" : "Не удалось открыть новый диалог", true);
  } catch (e) {
    return setStatus("Ошибка связи: " + e.message, true);
  }
  currentSessionId = null;
  clearChat();
  chat.append(hello);
  askBox.classList.add("hidden");
  crumbSession.textContent = "Новый диалог";
  updateCtx(null);
  renderTodos([]);
  finish();
  input.focus();
}

btnSend.onclick = submit;
btnStop.onclick = doStop;
btnCompact.onclick = doCompact;
btnNew.onclick = doNew;
searchBox.oninput = loadSessions;
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && busy) doStop();
  if (uiMode === "agent" && (e.ctrlKey || e.metaKey) && e.code === "KeyN") { e.preventDefault(); doNew(); }
});
input.addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
});
input.addEventListener("input", () => {
  input.style.height = "auto";
  const fs = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  input.style.height = Math.min(input.scrollHeight, 11.25 * fs) + "px";
});

/* ---------- переключатель режимов: 🤖 Агент / 🎨 Генерация ---------- */
const MODE_KEY = "klod_ui_mode";
let uiMode = localStorage.getItem(MODE_KEY) === "gen" ? "gen" : "agent";
const genApi = () => (typeof Gen !== "undefined" ? Gen : null);   // Gen — глобальная переменная из gen.js (не свойство window)

function setUIMode(mode, persist = true) {
  uiMode = mode === "gen" ? "gen" : "agent";
  document.body.classList.toggle("gen-mode", uiMode === "gen");
  document.querySelectorAll("#mode-switch button").forEach(b => {
    b.classList.toggle("on", b.dataset.mode === uiMode);
    b.setAttribute("aria-pressed", String(b.dataset.mode === uiMode));
  });
  updateNavigation();
  setCanvas(false);
  if (persist) localStorage.setItem(MODE_KEY, uiMode);
  if (uiMode === "gen") { const g = genApi(); if (g) g.enter(); }
  else { const g = genApi(); if (g) g.leave(); input.focus(); }
}
document.querySelectorAll("#mode-switch button").forEach(b => { b.onclick = () => setUIMode(b.dataset.mode); });

/* ---------- проверка версии и обновление с GitHub ---------- */
let updateOverlay = null, updatePoll = null, updateLastInfo = null;
function closeUpdate() {
  clearInterval(updatePoll); updatePoll = null;
  if (updateOverlay) { updateOverlay.remove(); updateOverlay = null; }
}
function updateMessage(info, manual) {
  const current = info.current || "?", latest = info.latest || "?";
  for (const id of ["btn-version", "gen-version"]) {
    const b = document.getElementById(id);
    if (b) { b.textContent = "v" + current; b.title = info.available ? `Доступна версия ${latest}. Клик — обновить` : "Проверить обновление Clone Code"; }
  }
  if (!manual && (!info.available || localStorage.getItem("klod_update_skip") === latest)) return;
  closeUpdate();
  const text = document.createElement("p");
  text.className = "update-text";
  text.textContent = info.error ? info.error : (info.available ? `Установлена версия ${current}. На GitHub доступна ${latest}.` :
    (info.newer_local ? `Установлена версия ${current} — она новее релиза GitHub (${latest}). Обновление не требуется.` : `Установлена последняя версия ${current}.`));
  const detail = document.createElement("p");
  detail.className = "update-detail";
  detail.textContent = "Обновление скачается из опубликованного релиза GitHub. Сохраните работу перед перезапуском. Настройки, модели, работы и config.json сохранятся. Перед заменой программа создаст резервную копию своих файлов.";
  const status = document.createElement("div");
  status.className = "update-status";
  const actions = document.createElement("div");
  actions.className = "modal-foot";
  const stay = document.createElement("button");
  stay.className = "ghost-btn"; stay.textContent = "Остаться на этой";
  stay.onclick = () => { if (info.latest) localStorage.setItem("klod_update_skip", info.latest); closeUpdate(); };
  const later = document.createElement("button");
  later.className = "ghost-btn"; later.textContent = "Закрыть"; later.onclick = closeUpdate;
  actions.append(stay, later);
  if (info.available) {
    const go = document.createElement("button");
    go.className = "side-action"; go.textContent = "Обновиться с GitHub";
    go.onclick = async () => {
      go.disabled = true; stay.disabled = true; go.textContent = "Скачиваю…";
      status.textContent = "Скачиваю обновление. Не закрывай Clone Code…";
      try {
        const r = await fetch("/api/update/start", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        const d = await r.json();
        if (!d.ok) throw new Error(d.msg || "не удалось начать");
        updatePoll = setInterval(async () => {
          try {
            const d2 = await (await fetch("/api/update/status")).json();
            const u = d2.update || {};
            if (u.status === "downloading") status.textContent = `Скачиваю обновление… ${u.pct || 0}%`;
            if (u.status === "ready") { clearInterval(updatePoll); status.textContent = "Обновление подготовлено. Clone Code перезапустится через несколько секунд."; }
            if (u.status === "error") {
              clearInterval(updatePoll); status.textContent = "Ошибка: " + (u.error || "не удалось обновиться");
              go.disabled = false; stay.disabled = false; go.textContent = "Попробовать снова";
            }
          } catch (e) {}
        }, 1000);
      } catch (e) { status.textContent = e.message; go.disabled = false; stay.disabled = false; go.textContent = "Попробовать снова"; }
    };
    actions.append(go);
  }
  const link = document.createElement("a");
  link.className = "update-link"; link.href = info.page || "https://github.com/Ymamoto9/clone-code";
  link.target = "_blank"; link.rel = "noreferrer"; link.textContent = "Открыть GitHub ↗";
  const box = document.createElement("section");
  box.className = "modal pm-box update-box"; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", "Обновление Clone Code");
  const title = document.createElement("div"); title.className = "modal-title"; title.textContent = info.available ? "Доступна новая версия" : "Версия Clone Code";
  box.append(title, text);
  if (info.available) box.append(detail);
  box.append(link, status, actions);
  updateOverlay = document.createElement("div");
  updateOverlay.className = "modal-overlay update-overlay";
  updateOverlay.onclick = e => { if (e.target === updateOverlay) closeUpdate(); };
  updateOverlay.append(box); document.body.append(updateOverlay);
}
async function checkUpdates(manual = false) {
  try {
    const d = await (await fetch("/api/update/status" + (manual ? "?refresh=1" : ""))).json();
    updateLastInfo = d; updateMessage(d, manual);
  } catch (e) {
    if (manual) updateMessage({ current: "?", latest: "?", error: "Нет связи с Clone Code: " + e.message, page: "https://github.com/Ymamoto9/clone-code" }, true);
  }
}
document.getElementById("btn-version").onclick = () => checkUpdates(true);
document.getElementById("gen-version").onclick = () => checkUpdates(true);

/* ---------- старт ---------- */
async function init() {
  try {
    const st = await (await fetch("/api/state")).json();
    const short = st.model.replace("Huihui-", "").replace("-abliterated", "").replace("-Q4_K", "");
    modelPill.textContent = short;
    modelPill.title = st.model + " — локально, без цензуры";
    shortModelName = short.split("-")[0];
    customModels = st.custom_models || [];
    if (st.features?.studio && st.features.agent === false) {
      uiMode = "gen";
      if (!st.features.image && genApi()) genApi().S.tab = "edit";
    }
    if (st.features && !st.features.image && !st.features.studio) {
      const ms = document.getElementById("mode-switch");
      if (ms) ms.style.display = "none";
      uiMode = "agent";
    }
    setModeUI(st.model_mode || "auto");
    autonomyMode = st.autonomy || "never";
    renderAutonomy();
    renderTodos(st.todos);
    updateCtx(st.usage);
    if (st.project) {
      crumbSession.textContent = "проект: " + st.project;
    }
    if (st.queued) setStatus("🕐 в очереди задач: " + st.queued);
    if (st.busy && st.activity) {          // задачу запустили до перезагрузки окна — SSE потерян, ждём /api/state
      busy = true;                          // Стоп должен работать и после F5
      btnSend.disabled = true;
      btnStop.classList.remove("hidden");
      statusDot.className = "busy";
      if (st.activity.until) showDeadline(st.activity.until);
      actStart(st.activity.text || "работаю…", "работаю");
      if (st.activity.started) act.t0 = st.activity.started * 1000;
      act.todos = st.todos || [];
      actFromState(st.activity);
      if (st.stopping) { btnStop.disabled = true; btnStop.title = "Останавливаю…"; }
      actPoll = setInterval(actPollState, 1000);
    }
  } catch (e) {}
  loadProjects();
  loadSessions();
  setUIMode(uiMode, false);     // режим «Генерация» запомнен с прошлого раза — студия откроется сама
  input.focus();
  setTimeout(() => checkUpdates(false), 1200);
}
// Дождаться скриптов Студии перед выбором первого инструмента.
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, {once:true});
else init();

/* клик по «● работаю…» в сайдбаре — раскрыть панель «чем занят» (как клик по самой строке) */
statusDot.onclick = () => {
  if (!act) return;
  actToggle(true);
  act.el.scrollIntoView({ block: "nearest" });
};
statusDot.title = "Что делает агент — клик: подробности";

/* Общая навигация */
const navToggle = document.getElementById("nav-toggle");
const previewToggle = document.getElementById("preview-toggle");
const compactWindow = matchMedia("(max-width: 1030px)");
function updateNavigation() {
  const hidden = compactWindow.matches || localStorage.getItem("clone_hide_" + uiMode) === "1";
  document.body.classList.toggle("nav-hidden", hidden);
  navToggle.setAttribute("aria-expanded", String(!hidden));
  navToggle.setAttribute("aria-controls", uiMode === "gen" ? "studio-nav" : "sidebar");
}
function closeDrawer() {
  if (compactWindow.matches) updateNavigation();
}
function setCanvas(full) {
  document.body.classList.toggle("canvas-full", full);
  previewToggle.textContent = full ? "К настройкам" : "Развернуть холст";
  previewToggle.setAttribute("aria-pressed", String(full));
}
previewToggle.onclick = () => setCanvas(!document.body.classList.contains("canvas-full"));
navToggle.onclick = () => {
  setCanvas(false);
  const hidden = document.body.classList.toggle("nav-hidden");
  navToggle.setAttribute("aria-expanded", String(!hidden));
  if (!compactWindow.matches) localStorage.setItem("clone_hide_" + uiMode, hidden ? "1" : "0");
};
compactWindow.addEventListener("change", updateNavigation);
document.addEventListener("click", e => {
  if (e.target.closest("#btn-new, .session-item, #btn-project-new") ||
      (e.target.closest("#main") && !navToggle.contains(e.target))) closeDrawer();
});
document.addEventListener("keydown", e => {
  if (e.ctrlKey && e.code === "KeyB") { e.preventDefault(); navToggle.click(); }
});
updateNavigation();

function lineIcon(path) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("line-icon");
  const stroke = document.createElementNS(ns, "path");
  stroke.setAttribute("d", path);
  svg.append(stroke);
  return svg;
}
document.querySelector('[data-mode="agent"]').prepend(lineIcon("M3 4h18v13H9l-6 4z M8 9h8 M8 12h5"));
document.querySelector('[data-mode="gen"]').prepend(lineIcon("M3 5h18v15H3z M3 17l6-6 6 6 3-3 3 3 M16 9h1"));
btnAttach.replaceChildren(lineIcon("M20 11l-9 9a6 6 0 0 1-8-8l10-10a4 4 0 0 1 6 6l-10 10a2 2 0 0 1-3-3l9-9"));
btnCompact.prepend(lineIcon("M3 5h18 M6 10h12 M9 15h6 M12 19v2"));
for (const el of [modelTag, document.getElementById("autonomy-tag"), document.getElementById("ctx-meter")]) {
  el.tabIndex = 0;
  el.setAttribute("role", "button");
  el.addEventListener("keydown", e => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); el.click(); }
  });
}

/* Стартовые действия заполняют черновик. Отправляет его пользователь. */
const hello = document.createElement("section");
hello.id = "welcome";
hello.innerHTML = `<div class="signal" aria-hidden="true"><img src="/vendor/clone.png" alt=""></div>
  <h1>С чего начнём?</h1>
  <p>Опиши задачу своими словами или выбери пример</p>
  <div class="starters"></div>`;
const signal = hello.querySelector(".signal");
const wave = lineIcon("");
wave.setAttribute("viewBox", "0 0 720 110");
wave.replaceChildren();
for (let i = 0; i < 24; i++) {
  const path = document.createElementNS(wave.namespaceURI, "path");
  path.setAttribute("d", `M0 55 C130 ${135-i*4} 174 ${-85+i*6} 310 55 S505 ${176-i*7} 585 55 S690 ${33+i*3} 720 52`);
  path.setAttribute("stroke", `hsl(${251-i*3} 89% 73% / .48)`);
  wave.append(path);
}
signal.prepend(wave);
for (const [label, hint, path, draft] of [
  ["Написать код", "От идеи до прототипа", "M8 6l-6 6 6 6 M16 6l6 6-6 6 M14 3l-4 18", "Помоги создать прототип приложения. Сначала уточни требования и предложи план. Идея — "],
  ["Разобрать проект", "Структура и запуск", "M3 5h7l2 3h9v12H3z M7 12h10 M7 16h6", "Изучи текущий проект без изменений. Объясни, как он устроен и как его запустить."],
  ["Найти ошибку", "Причина и исправление", "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6 M10 7v4 M10 13v.2", "Помоги найти причину ошибки и предложи исправление. Вот что происходит — "]
]) {
  const button = document.createElement("button");
  button.innerHTML = `<strong>${label}</strong><span>${hint}</span>`;
  button.prepend(lineIcon(path));
  button.onclick = () => {
    input.value += (input.value ? "\n" : "") + draft;
    input.dispatchEvent(new Event("input"));
    input.focus();
  };
  hello.querySelector(".starters").append(button);
}
chat.append(hello);
