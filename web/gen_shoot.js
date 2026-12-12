/* Локальная съёмка. Изменения подтверждает сервер, оригиналы в браузер не передаются. */
window.GenShoot = (() => {
  "use strict";
  const { h, api, S } = Gen;
  const marks = { keep: "В отборе", alt: "Запас", check: "Проверить", skip: "Пропустить" };
  const labels = { all: "Все", ...marks, error: "Ошибки" };
  const fields = { exposure: "Экспозиция", contrast: "Контраст", warmth: "Температура",
    saturation: "Насыщенность", highlights: "Света", shadows: "Тени", sharpen: "Резкость" };
  let project, projects, folder = "", output = "", index = 0, filter = "all", error = "", timer, busy = false;
  let grid = false, zoom = 1, copied, pan = [0, 0], request = 0;
  let local = false, radius = 15, light = 25, clipping = false;
  let inspecting = false, pinned = null, point = [50000, 50000];
  const active = () => S.tab === "shoot" && document.body.classList.contains("gen-mode");
  const current = () => project?.items[index];
  const ready = () => project?.state === "ready";
  const failed = it => it.error || it.export_error;
  const visible = () => project.items.map((it, i) => i).filter(i => {
    const it = project.items[i];
    return filter === "all" || (filter === "error" ? failed(it) : it.mark === filter);
  });
  const button = (text, fn, on = false, disabled = false) => h("button", {
    class: "sh-btn" + (on ? " on" : ""), type: "button", disabled: busy || disabled, onclick: fn }, text);
  const row = (...kids) => h("div", { class: "sh-row" }, ...kids);
  const note = text => h("div", { class: "sh-note" }, text);
  const section = (title, ...kids) => h("section", { class: "sh-block" }, h("strong", null, title), ...kids);
  const endpoint = "x/shoot/";
  function refresh() {
    if (!active()) return;
    Gen.renderForm();
    Gen.renderResult();
  }
  function leave() { clearTimeout(timer); }
  function schedule() {
    leave();
    if (active() && project?.state === "running" && !busy) {
      timer = setTimeout(() => { if (active()) fetchProject(project.id, true); }, 750);
    }
  }
  async function recent() {
    try {
      const data = await api(endpoint + "list");
      projects = data.projects;
      const last = projects.find(p => p.state === "running") || projects.find(p => p.id === localStorage.getItem("klod-shoot"));
      if (!project && last && !busy && active()) return fetchProject(last.id);
    } catch (e) { error = e.message; projects = []; }
    refresh();
  }
  function accept(data, reset) {
    if (reset) {
      inspecting = false; pinned = null; point = [50000, 50000];
      index = 0; filter = "all"; grid = false; zoom = 1; pan = [0, 0]; local = false;
      folder = data.folder;
      output = "";
    }
    project = data;
    localStorage.setItem("klod-shoot", data.id);
    const summary = { id: data.id, folder: data.folder, count: data.items.length, state: data.state };
    projects = [summary, ...(projects || []).filter(p => p.id !== data.id)];
    const list = visible();
    if (!list.includes(index)) {
      const previous = index;
      index = list.find(i => i > index) ?? list[0] ?? 0;
      if (inspecting && pinned === index) pinned = previous;
    }
    if (ready() && current()?.error && filter === "all" && reset) index = list.find(i => !data.items[i].error) ?? 0;
  }
  async function fetchProject(id, polling = false) {
    const seq = ++request;
    try {
      const data = await api(endpoint + "view?id=" + encodeURIComponent(id));
      if (seq !== request) return;
      accept(data, !polling);
      error = "";
    } catch (e) { if (seq === request) error = e.message; }
    refresh();
  }
  async function send(act, values = {}) {
    if (busy) return;
    ++request; leave(); busy = true; error = "";
    const body = document.getElementById("gen-body");
    body.inert = true;
    body.setAttribute("aria-busy", "true");
    try {
      const data = await api(endpoint + act, { id: project?.id, revision: project?.revision, ...values });
      accept(data, act === "scan");
    } catch (e) { error = e.message; }
    finally {
      body.inert = false;
      body.removeAttribute("aria-busy");
      busy = false;
      refresh();
    }
  }
  function edit(mode, args = {}) { return send("edit", { index, mode, ...args }); }
  function mark(value) { return edit("mark", { mark: value }); }
  function color(values, scope = "one") { return edit("color", { color: values, scope }); }
  function select(i) {
    if (busy || i == null) return;
    if (inspecting && i === pinned) pinned = index;
    index = i; grid = false; refresh();
  }
  function step(dir) {
    const list = visible();
    select(list[list.indexOf(index) + dir]);
  }
  async function pick(target) {
    if (busy) return;
    busy = true;
    try {
      const d = await api("x/batch/pickfolder", { start: target === "in" ? folder : output });
      if (d.folder) {
        if (target === "in") folder = d.folder;
        else output = d.folder;
      }
    } catch (e) { error = e.message; }
    finally { busy = false; refresh(); }
  }
  function pathField(target) {
    const src = target === "in";
    return h("div", { class: "sh-path" }, h("input", { value: src ? folder : output, disabled: busy,
      placeholder: src ? "Путь к папке с фото" : "Папка работ студии", "aria-label": src ? "Исходная папка" : "Папка экспорта",
      oninput: e => { if (src) folder = e.target.value; else output = e.target.value; } }),
      button("Обзор…", () => pick(target)));
  }
  function controls(it) {
    const box = section("Коррекция кадра", h("canvas", { id: "sh-hist", width: 256, height: 62, title: "RGB · от теней к светам" }),
      button("Показать провалы и пересветы", () => { clipping = !clipping; refresh(); }, clipping), row(
      button("По сцене", () => edit("suggest")), button("Сброс", () => color({})),
      button("↶", () => edit("undo"), false, !project.undo), button("↷", () => edit("redo"), false, !project.redo)));
    for (const [k, label] of Object.entries(fields)) {
      const value = h("output", null, it.color[k] || 0);
      box.append(h("label", { class: "sh-slider" }, label,
        h("input", { type: "range", min: k === "sharpen" ? 0 : -100, max: 100, value: it.color[k] || 0,
          oninput: e => { value.value = e.target.value; },
          onchange: e => color({ ...it.color, [k]: Number(e.target.value) }) }), value));
    }
    box.id = "sh-color";
    const spotButton = button("Локальный свет · " + (it.spots?.length || 0), () => { grid = false; local = !local; refresh(); }, local);
    box.append(row(...[["skin", "Мягкая ретушь"], ["bw", "Ч/Б"]].map(([key, title]) =>
      button(title, () => color({ ...it.color, [key]: !it.color[key] }), it.color[key]))),
      spotButton,
      row(button("Копировать", () => { copied = { ...it.color }; refresh(); }),
        button("Вставить", () => color(copied), false, !copied)),
      row(button("На серию", () => color(it.color, "group")), button("На весь отбор", () => color(it.color, "selected"))),
      button("Автокоррекция отбора по сценам", () => edit("suggest", { scope: "selected" })),
      note("Групповые действия заменяют правки. Отмена — Ctrl+Z."));
    if (local) {
      const tools = section("Мягкая круглая маска", note("Задай радиус и свет, затем нажми на фото. Маски остаются только на этом кадре."));
      for (const [label, min, max, initial, set] of [
        ["Радиус, %", 1, 50, radius, v => { radius = v; }],
        ["Свет, %", -100, 100, light, v => { light = v; }]]) {
        const out = h("output", null, initial);
        tools.append(h("label", { class: "sh-slider" }, label, h("input", { type: "range", min, max, value: initial,
          oninput: e => { out.value = e.target.value; set(Number(e.target.value)); } }), out));
      }
      tools.append(button("Убрать маски", () => edit("spots", { spots: [] }), false, !it.spots?.length));
      spotButton.after(tools);
    }
    return box;
  }
  function form(f) {
    schedule();
    if (!projects) { projects = []; recent(); }
    const p = project, it = current();
    if (error || p?.message) {
      f.append(h("div", { class: "form-error" }, error || p.message));
      f.scrollTop = 0;
    }
    const list = h("select", { class: "sh-select", "aria-label": "Сохранённые съёмки",
      onchange: e => { if (e.target.value) fetchProject(e.target.value); } },
      h("option", { value: "" }, "Открыть съёмку…"),
      projects.map(x => h("option", { value: x.id, selected: p?.id === x.id }, x.count + " · " + x.folder + " · " + x.id.slice(0, 4))));
    const start = () => send("scan", { folder });
    if (p?.state !== "running") f.append(section("Папка с фотографиями", pathField("in"),
      button(p ? "Новый разбор папки" : "Разобрать съёмку", start, true), projects.length ? list : null,
      !p ? note("JPEG, PNG и WebP на одном уровне. Оригиналы останутся на месте.") : null));
    if (!p) return;
    if (!ready()) {
      f.append(section(p.phase === "scan" ? "Анализ снимков" : "Экспорт копий", note(p.folder),
        h("progress", { value: p.done, max: p.total }), note(p.done + " из " + p.total),
        p.state === "running" ? button("Пауза после кадра", () => send("pause")) : button("Продолжить", () => send("resume"), true)));
      return;
    }
    const kept = p.items.filter(x => x.mark === "keep").length;
    const errors = p.items.filter(failed).length;
    const count = p.items.filter(x => x.mark && x.mark !== x.suggestion).length;
    f.append(section("Отбор · " + kept + " из " + p.items.length, note("Изменено решений — " + count + " · " + p.seconds + " с за проход"),
      errors ? row(button("Ошибки · " + errors, () => { filter = "error"; index = visible()[0]; refresh(); }),
        p.items.some(x => x.error) ? button("Повторить анализ", () => send("retry", { phase: "scan" })) : null,
        p.items.some(x => x.export_error) && p.exported === p.revision ? button("Досохранить", () => send("retry", { phase: "export" })) : null) : null,
      note("Отбор ориентировочный. Проверь лица, сценический свет и намеренное размытие.")));
    if (it?.color && visible().length) {
      if (inspecting && !grid) f.append(section("Проверка резкости",
        note("Показаны исходники без коррекции. Метки и клавиши 1–4 относятся к текущему кадру."),
        button("К коррекции", () => { inspecting = false; pinned = null; refresh(); })));
      else f.append(controls(it));
    }
    const run = sample => send("export", { folder: output.trim(), sample });
    const exportBox = section("Экспорт · JPEG 95%", pathField("out"),
      note("Каждый запуск создаёт новую папку. Копии сохраняются в полном размере вместе с отчётом CSV."),
      row(button("Проба до 3", () => run(true), false, !kept), button("Экспортировать " + kept, () => run(false), true, !kept)),
      p.output ? note("Копий в последнем экспорте — " + p.items.filter(x => x.copy).length + " · " + p.output) : null,
      p.report ? button("Открыть папку · " + p.report, () => send("open")) : null,
      p.output && p.exported !== p.revision ? note("После экспорта были изменения.") : null);
    exportBox.id = "sh-export";
    f.append(exportBox);
  }
  function url(type, i) {
    return "/api/gen/x/shoot/" + type + "?id=" + project.id + "&index=" + i +
      (type === "preview" ? "&v=" + project.revision : "");
  }
  function compare(on) {
    document.getElementById("sh-stage")?.classList.toggle("before", on);
  }
  function histogram(img) {
    const chart = document.getElementById("sh-hist");
    if (!chart || !img.isConnected) return;
    const canvas = h("canvas", { width: img.naturalWidth, height: img.naturalHeight });
    const ctx = canvas.getContext("2d");
    ctx.drawImage(img, 0, 0);
    const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height);
    const d = pixels.data, bins = [new Uint32Array(256), new Uint32Array(256), new Uint32Array(256)];
    for (let i = 0; i < d.length; i += 4) {
      bins[0][d[i]]++; bins[1][d[i + 1]]++; bins[2][d[i + 2]]++;
      if (!clipping) continue;
      const l = .299 * d[i] + .587 * d[i + 1] + .114 * d[i + 2];
      if (l <= 5 || l >= 250) {
        d[i] = l >= 250 ? 255 : 20; d[i + 1] = 45; d[i + 2] = l <= 5 ? 255 : 40;
      }
    }
    const c = chart.getContext("2d");
    const peak = Math.sqrt(Math.max(1, ...bins[0], ...bins[1], ...bins[2]));
    c.clearRect(0, 0, 256, 62);
    c.globalCompositeOperation = "lighter";
    bins.forEach((bin, channel) => {
      c.fillStyle = ["#eb3939", "#36bc51", "#3452eb"][channel];
      bin.forEach((n, x) => c.fillRect(x, 62, 1, -62 * Math.sqrt(n) / peak));
    });
    if (clipping) {
      ctx.putImageData(pixels, 0, 0);
      img.after(canvas);
    }
  }
  function stage(it) {
    const frame = h("div", { id: "sh-stage", class: "sh-stage" });
    if (it.error) { frame.append(note(it.error)); return frame; }
    const layer = h("div", { class: "sh-layer" });
    const transform = () => { layer.style.transform = "translate(" + pan[0] + "px," + pan[1] + "px) scale(" + zoom + ")"; };
    for (const type of ["original", "preview"]) {
      layer.append(h("img", { draggable: "false", src: url(type, index), alt: it.name,
        onload: type === "preview" ? e => histogram(e.target) : null,
        onerror: () => { frame.textContent = "Не удалось открыть оригинал. Проверь папку и повтори разбор."; } }));
    }
    frame.append(layer);
    transform();
    let drag;
    if (local) frame.style.cursor = "crosshair";
    frame.onpointerdown = e => {
      if (local && !e.shiftKey) {
        const image = layer.firstChild, rect = layer.getBoundingClientRect();
        if (!image.naturalWidth) return;
        const scale = Math.min(rect.width / image.naturalWidth, rect.height / image.naturalHeight);
        const x = .5 + (e.clientX - rect.left - rect.width / 2) / (image.naturalWidth * scale);
        const y = .5 + (e.clientY - rect.top - rect.height / 2) / (image.naturalHeight * scale);
        if (x >= 0 && x <= 1 && y >= 0 && y <= 1) edit("spots", { spots: [...(it.spots || []), { x, y, radius, light }] });
        return;
      }
      drag = [e.clientX - pan[0], e.clientY - pan[1]]; frame.setPointerCapture(e.pointerId);
    };
    frame.onpointermove = e => {
      if (!drag || zoom === 1) return;
      pan = [e.clientX - drag[0], e.clientY - drag[1]];
      transform();
    };
    frame.onlostpointercapture = () => { drag = null; };
    frame.ondblclick = () => { if (!local) { zoom = zoom === 1 ? 2 : 1; pan = [0, 0]; refresh(); } };
    return frame;
  }
  function neighbor() {
    const items = project.items;
    const others = items.map((_, i) => i).filter(i => i !== index && !items[i].error);
    const rank = i => (items[i].group === current().group ? 0 : 2) +
      ((items[i].duplicate ?? i) === (current().duplicate ?? index) ? 1 : 0);
    return others.sort((a, b) => rank(a) - rank(b) || Math.abs(a - index) - Math.abs(b - index))[0];
  }
  function inspection() {
    const box = h("div", { class: "sh-inspection" });
    const panes = [];
    function update() {
      for (const { i, dot, tile, status } of panes) {
        dot.style.left = point[0] / 1000 + "%";
        dot.style.top = point[1] / 1000 + "%";
        const src = url("focus", i) + "&x=" + point[0] + "&y=" + point[1];
        if (tile.getAttribute("src") === src) continue;
        status.textContent = "Загружаю фрагмент…";
        tile.hidden = true;
        tile.src = src;
      }
    }
    for (const i of pinned == null ? [index] : [index, pinned]) {
      const item = project.items[i];
      const dot = h("span", { class: "sh-point" });
      const status = note("");
      const tile = h("img", { alt: "Фрагмент 1:1", draggable: "false",
        onload: () => { status.textContent = ""; tile.hidden = false; },
        onerror: () => { status.textContent = "Фрагмент недоступен. Проверь оригинал и повтори разбор."; } });
      const overview = h("img", { src: url("original", i), alt: item.name, draggable: "false",
        onclick: e => {
          const b = overview.getBoundingClientRect();
          point = [Math.round(100000 * (e.clientX - b.left) / b.width),
                   Math.round(100000 * (e.clientY - b.top) / b.height)];
          update();
        } });
      panes.push({ i, dot, tile, status });
      box.append(h("div", { class: "sh-panel" },
        row(h("strong", { class: "sh-name", title: item.name }, item.name),
          note("Серия " + item.group + " · " + marks[item.mark]),
          i === index ? note("Текущий") : button("Сделать текущим", () => {
            if (!visible().includes(i)) filter = "all";
            select(i);
          })),
        h("div", { class: "sh-map" }, overview, dot),
        h("div", { class: "sh-tile" }, tile, status)));
    }
    update();
    return box;
  }
  function result(r) {
    r.replaceChildren();
    const p = project;
    if (!p || !ready()) {
      r.append(h("div", { class: "sh-empty" }, h("b", null, !p ? "От папки до готового отбора" :
        (p.state === "paused" ? "На паузе" : p.phase === "scan" ? "Ищу похожие кадры" : "Сохраняю копии")),
        note(!p ? "Выбери папку слева. Студия сгруппирует похожие снимки и покажет, какие кадры стоит проверить." :
          p.done + " / " + p.total + " · " + p.current)));
      return;
    }
    const list = visible(), it = current();
    if (it?.error || !list.length) inspecting = false;
    if (!inspecting || pinned === index || !p.items[pinned] || p.items[pinned].error) pinned = null;
    const filters = row(button(grid ? "Кадр" : "▦ Сетка", () => { grid = !grid; refresh(); }, grid));
    for (const [key, title] of Object.entries(labels)) {
      const n = p.items.filter(x => key === "all" || (key === "error" ? failed(x) : x.mark === key)).length;
      if (key === "error" && !n) continue;
      filters.append(button(title + " " + n, () => { filter = key; index = visible()[0] ?? 0; refresh(); }, filter === key));
    }
    r.append(filters);
    if (!list.length) { r.append(note("В этой группе нет кадров. Выбери другой фильтр.")); return; }
    if (!grid) {
      const hold = button("Удерживай для сравнения", () => {});
      hold.onpointerdown = e => { hold.setPointerCapture(e.pointerId); compare(true); };
      hold.onlostpointercapture = () => compare(false);
      const candidate = it.error ? null : neighbor();
      const tools = row(button("‹", () => step(-1)), h("strong", { class: "sh-name", title: it.name }, it.name),
        note((list.indexOf(index) + 1) + " / " + list.length), button("›", () => step(1)));
      if (!inspecting) tools.append(hold, ...[1, 2, 4].map(z => button(z === 1 ? "Вписать" : z + "×",
        () => { zoom = z; pan = [0, 0]; refresh(); }, zoom === z)));
      if (!it.error) tools.append(button(inspecting ? "Закрыть 1:1" : "Резкость 1:1", () => {
        inspecting = !inspecting; pinned = null; refresh();
      }, inspecting), button(pinned == null ? "Два кадра" : "Один кадр", () => {
        inspecting = true; pinned = pinned == null ? candidate : null; refresh();
      }, pinned != null, candidate == null));
      r.append(tools);
      if (inspecting) {
        r.append(note("Нажми на миниатюру над фрагментом, чтобы выбрать точку 1:1." +
          (pinned == null ? "" : " Лента меняет текущий кадр. Второй закреплён.")), inspection());
      } else r.append(stage(it));
      if (!it.error) {
        r.append(note("Серия " + it.group + " · " + it.reason + (it.size ? " · " + it.size.join(" × ") : "") + " · Детали " + it.detail.toFixed(1) +
          " · Пересвет " + (it.highlights * 100).toFixed(1) + "%"),
          row(...Object.entries(marks).map(([m, label], n) => button((n + 1) + " " + label, () => mark(m), it.mark === m)),
            note(inspecting ? "← → кадры · Esc — закрыть" : "← → кадры · пробел — до")));
      }
      if (it.export_error) r.append(note(it.export_error));
    }
    const strip = h("div", { class: grid ? "sh-grid" : "sh-strip" });
    for (const i of list) {
      const item = p.items[i];
      strip.append(h("button", { class: "sh-item " + item.mark + (index === i ? " current" : ""), title: item.name, onclick: () => select(i) },
        item.error ? "⚠" : h("img", { loading: "lazy", src: url("thumb", i), alt: item.name }),
        h("small", null, failed(item) ? "Ошибка" : item.group + " · " + marks[item.mark])));
    }
    r.append(strip);
    if (!grid) strip.querySelector(".current")?.scrollIntoView({ block: "nearest", inline: "center" });
  }
  document.addEventListener("keydown", e => {
    if (!active() || !ready() || busy || e.target.matches("input,textarea,select") || !visible().length) return;
    if ((e.ctrlKey || e.metaKey) && ["KeyZ", "KeyY"].includes(e.code)) {
      e.preventDefault();
      const mode = e.shiftKey || e.code === "KeyY" ? "redo" : "undo";
      if (project[mode]) edit(mode);
    } else if (!e.ctrlKey && !e.metaKey && !e.altKey) {
      if (e.code === "Escape" && inspecting) { inspecting = false; pinned = null; refresh(); }
      if (e.code === "Space" && !inspecting) { e.preventDefault(); compare(true); }
      if (e.code === "ArrowRight" || e.code === "ArrowLeft") { e.preventDefault(); step(e.code === "ArrowRight" ? 1 : -1); }
      if (/^Digit[1-4]$/.test(e.code) && !current().error) mark(Object.keys(marks)[Number(e.code.slice(-1)) - 1]);
    }
  });
  document.addEventListener("keyup", e => { if (e.code === "Space") compare(false); });
  window.addEventListener("blur", () => compare(false));
  function scaleTiles() {
    document.documentElement.style.setProperty("--sh-tile-size", 768 / window.devicePixelRatio + "px");
  }
  window.addEventListener("resize", scaleTiles);
  scaleTiles();
  function lessonState() {
    return { ready: ready() && !busy, grid, zoom, clipping, local, spots: current()?.spots?.length,
      kept: project?.items.some(it => it.mark === "keep"), copied: !!copied,
      exported: !!project?.report && project.exported === project.revision };
  }
  return { form, result, leave, lessonState };
})();
