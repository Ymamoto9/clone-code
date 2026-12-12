/* Clone Code — отзывы, предложения и автоматические отчёты об ошибках. */
const CloneFeedback = (() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const overlay = $("feedback-modal");
  const text = $("feedback-text");
  const submit = $("feedback-submit");
  const status = $("feedback-status");
  const delivery = $("feedback-delivery");
  const toast = $("feedback-toast");
  const labels = {
    idea: "Что бы вы хотели увидеть в приложении?",
    missing: "Чего вам не хватило? В какой ситуации это было нужно?",
    like: "Что понравилось больше всего?",
    dislike: "Что не понравилось или помешало работе?",
    error: "Что вы делали перед ошибкой и что ожидали увидеть?",
  };
  const file = $("feedback-file"), preview = $("feedback-preview"), auto = $("feedback-auto");
  let screenshot = "";
  function clearImage() {
    screenshot = "";
    file.value = "";
    preview.hidden = true;
    preview.querySelector("img").removeAttribute("src");
  }
  $("feedback-remove").onclick = clearImage;
  file.onchange = async () => {
    const input = file.files[0];
    if (!input) return clearImage();
    submit.disabled = true;
    try {
      if (!["image/png","image/jpeg","image/webp"].includes(input.type) || input.size > 20000000) throw Error();
      const image = await createImageBitmap(input);
      const canvas = document.createElement("canvas");
      const scale = Math.min(1, 1920 / Math.max(image.width, image.height));
      canvas.width = Math.max(1, Math.round(image.width * scale));
      canvas.height = Math.max(1, Math.round(image.height * scale));
      canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
      image.close();
      const jpeg = canvas.toDataURL("image/jpeg", .82);
      if (jpeg.length > 2000000) throw Error();
      screenshot = jpeg.split(",")[1];
      preview.querySelector("img").src = jpeg;
      preview.hidden = false;
      status.textContent = "";
    } catch {
      clearImage();
      status.textContent = "Выберите снимок PNG, JPEG или WebP до 20 МБ. Большой снимок можно обрезать.";
    } finally { submit.disabled = false; }
  };
  auto.onchange = async () => {
    auto.disabled = true;
    try { info = await send({allow_auto:auto.checked}); renderDelivery(); }
    catch (e) { auto.checked = !auto.checked; status.textContent = e.message; }
    finally { auto.disabled = false; }
  };
  let kind = "idea";
  let previousFocus = null;
  let info = { configured: false, pending: 0, version: "" };
  let toastTimer = null;
  const seen = new Map();
  let automaticCount = 0;

  function setKind(value) {
    if (!Object.hasOwn(labels, value)) value = "idea";
    kind = value;
    overlay.querySelectorAll("[data-kind]").forEach(button => {
      const active = button.dataset.kind === kind;
      button.classList.toggle("on", active);
      button.setAttribute("aria-pressed", String(active));
    });
    text.placeholder = labels[kind];
    submit.textContent = kind === "error" ? "Отправить отчёт" : "Отправить";
  }

  function open(value = "idea") {
    previousFocus = document.activeElement;
    setKind(value);
    loadStatus();
    status.textContent = "";
    status.className = "feedback-status";
    overlay.classList.remove("hidden");
    renderDelivery();
    setTimeout(() => text.focus(), 0);
  }

  function close() {
    overlay.classList.add("hidden");
    clearImage();
    if (previousFocus && previousFocus.isConnected) previousFocus.focus();
  }

  function renderDelivery() {
    auto.checked = !!info.allow_auto;
    if (info.crypto === false) {
      delivery.textContent = "Отчёты сохранятся на этом ПК. Для отправки установите зависимости через новый установщик Clone Code.";
      return;
    }
    delivery.textContent = "Копия сохранится на этом ПК. Ожидают подтверждения от разработчика: " + (info.pending || 0);
  }

  async function loadStatus() {
    try {
      const response = await fetch("/api/feedback/status");
      const data = await response.json();
      if (data.ok) {
        info = data;
        renderDelivery();
      }
    } catch (_) {}
  }

  async function send(payload) {
    const response = await fetch("/api/feedback", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    let data;
    try { data = await response.json(); } catch (_) { throw new Error(`HTTP ${response.status}`); }
    if (!response.ok || !data.ok) throw new Error(data.msg || `HTTP ${response.status}`);
    if (data.delivery === "pending") info.pending = (info.pending || 0) + 1;
    return data;
  }

  function context(source) {
    const section = document.querySelector("#gen-tabs .gen-tab.on");
    return {
      source: source || "interface",
      mode: document.body.classList.contains("gen-mode") ? "studio" : "agent",
      section: section ? section.textContent.trim() : "",
      page: location.pathname,
      version: info.version || "unknown",
      language: navigator.language,
      viewport: `${innerWidth}x${innerHeight}`,
      userAgent: navigator.userAgent,
    };
  }

  function showToast(message) {
    clearTimeout(toastTimer);
    toast.textContent = message;
    toast.classList.remove("hidden");
    toastTimer = setTimeout(() => toast.classList.add("hidden"), 6500);
  }

  async function reportError(error, source = "interface") {
    const message = error && error.message ? error.message : String(error || "Неизвестная ошибка");
    const stack = error && error.stack ? error.stack : message;
    const fingerprint = message + "\n" + stack.slice(0, 500);
    const last = seen.get(fingerprint) || 0;
    if (Date.now() - last < 60000 || automaticCount >= 5) return;
    seen.set(fingerprint, Date.now());
    automaticCount += 1;
    try {
      const result = await send({ kind: "error", text: message, stack,
        automatic: true, context: context(source) });
      showToast(result.delivery === "sent" ? "Отчёт об ошибке отправлен разработчику." :
        (result.delivery === "pending" ? "Отчёт об ошибке сохранён и будет отправлен при появлении связи." :
          "Отчёт об ошибке сохранён на этом ПК."));
    } catch (_) {
      showToast("Не удалось сохранить автоматический отчёт. Нажмите «Предложить изменение» → «Сообщить об ошибке».");
    }
  }

  submit.onclick = async () => {
    if (!text.value.trim()) {
      status.className = "feedback-status error";
      status.textContent = "Напишите сообщение — хотя бы пару слов.";
      text.focus();
      return;
    }
    submit.disabled = true;
    text.disabled = true;
    status.className = "feedback-status";
    status.textContent = "Сохраняю и отправляю…";
    try {
      const result = await send({ kind, text: text.value, automatic: false, relay:true, screenshot, context: context("feedback-form") });
      text.value = "";
      clearImage();
      status.className = "feedback-status ok";
      status.textContent = result.msg + ` Номер: ${result.id}.`;
      renderDelivery();
    } catch (error) {
      status.className = "feedback-status error";
      status.textContent = "Не отправлено: " + error.message;
    } finally {
      submit.disabled = false;
      text.disabled = false;
      submit.focus();
    }
  };

  overlay.querySelectorAll("[data-kind]").forEach(button => {
    button.onclick = () => { setKind(button.dataset.kind); text.focus(); };
  });
  $("btn-feedback").onclick = () => open("idea");
  $("gen-feedback").onclick = () => open("idea");
  $("feedback-cancel").onclick = close;
  overlay.onclick = event => { if (event.target === overlay) close(); };
  toast.onclick = () => { toast.classList.add("hidden"); open("error"); };
  $("feedback-open-dir").onclick = async () => {
    status.className = "feedback-status";
    status.textContent = "Открываю папку…";
    try {
      const response = await fetch("/api/feedback/open", { method: "POST", body: "{}" });
      const data = await response.json();
      status.className = "feedback-status " + (data.ok ? "ok" : "error");
      status.textContent = data.msg || (data.ok ? "Папка открыта." : "Не удалось открыть папку.");
    } catch (error) {
      status.className = "feedback-status error";
      status.textContent = error.message;
    }
  };
  document.addEventListener("keydown", event => {
    if (overlay.classList.contains("hidden")) return;
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
    if (event.ctrlKey && event.key === "Enter") { event.preventDefault(); submit.click(); }
  }, true);

  window.addEventListener("error", event => {
    if (!event.error && !event.message) return;
    const error = event.error || new Error(event.message);
    const source = event.filename ? "script:" + event.filename.split("/").pop() : "window";
    reportError(error, source);
  });
  window.addEventListener("unhandledrejection", event => {
    const reason = event.reason;
    if (reason && reason.name === "AbortError") return;
    reportError(reason instanceof Error ? reason : new Error(String(reason)), "promise");
  });

  setKind("idea");
  loadStatus();
  return { open, close, reportError, status: loadStatus };
})();
