/* Локальные инструменты холста. В историю попадают только изменённые прямоугольники. */
window.PhotoDesk = (() => {
  const { h, S } = Gen;
  const drafts = new Map();
  const recent = [];
  let active, previewTimer, previewSeq = 0;
  const tools = [
    ["heal", "Восстанавливающая кисть · J", "M4 13l9-9a5 5 0 017 7l-9 9a5 5 0 01-7-7z M8 9l7 7 M10 13l1-1"],
    ["clone", "Штамп · S", "M5 18h14v3H5z M3 15v-1q0-3 6-3L8 6a4 4 0 018 0l-1 5q6 0 6 3v1z"],
    ["brush", "Кисть выделения · B", "M8 14L18 3q4-1 3 3L11 17z M8 14Q3 14 3 21Q11 21 11 17"],
    ["wand", "Выделить соседний цвет · W", "M4 20L16 8l2 2L6 22z M5 3v6 M2 6h6 M18 2v3 M20 15v5 M18 18h4"],
    ["rect", "Прямоугольник · R", "M3 8V4h5 M16 4h5v4 M21 16v4h-5 M8 20H3v-4 M3 11v2 M21 11v2 M11 4h2 M11 20h2"],
    ["erase", "Ластик выделения · E", "M4 13L15 2l7 7-11 11H9z M8 9l7 7 M10 20h11"]
  ];
  const local = () => ["heal", "clone"].includes(S.maskTool);
  const busy = () => ["running", "queued"].includes(S.job?.state);
  const btn = (label, fn, cls = "r-btn") => h("button", { type:"button", class:cls, onclick:fn }, label);
  function rail(select) {
    return h("div", { class:"pd-rail" }, tools.map(([id, title, path]) =>
      h("button", { type:"button", title, "aria-label":title, "data-mask-tool":id, class:S.maskTool === id ? "on" : "",
        onclick:() => select(id), html:'<svg viewBox="0 0 24 24"><path d="' + path + '"/></svg>' })));
  }
  function remember(p) {
    if (!p || recent.some(x => x.path === p.path)) return;
    recent.unshift(p);
    if (recent.length > 16) recent.pop();
  }
  function strip(open, upload) {
    remember(S.photos[0]);
    const input = h("input", { type:"file", hidden:true, multiple:true, accept:"image/png,image/jpeg,image/webp",
      onchange:() => upload(input.files) });
    return h("div", { class:"pd-film" }, input, btn("＋ Открыть", () => input.click()),
      recent.map(p => h("button", { type:"button", title:p.name, class:p.path === S.photos[0]?.path ? "on" : "",
        onclick:() => open(p) }, h("img", { src:p.url, loading:"lazy", alt:p.name }))));
  }
  function region(image, paint, x, y, w, height) {
    const tmp = document.createElement("canvas");
    tmp.width = w; tmp.height = height;
    const c = tmp.getContext("2d");
    c.drawImage(image, x,y,w,height, 0,0,w,height);
    c.drawImage(paint, x,y,w,height, 0,0,w,height);
    return c.getImageData(0,0,w,height);
  }
  // Выбор донора по сходству кольца вокруг дефекта. Градиент освещения
  // компенсируется разницей средних RGB. Штамп переносит пиксели без поправок.
  function dab(doc, pt, radius, offset) {
    const { image, paint, ctx } = doc;
    const w = paint.width, height = paint.height;
    const x = Math.round(pt.x), y = Math.round(pt.y);
    const r = Math.min(radius, Math.floor(Math.min(w,height) / 5));
    if (r < 1) return;
    const reach = 4*r + 3;
    const left = Math.max(0, x-reach), top = Math.max(0, y-reach);
    const width = Math.min(w, x+reach)-left, rows = Math.min(height, y+reach)-top;
    if (width <= 0 || rows <= 0) return;
    const data = region(image,paint,left,top,width,rows).data;
    const pos = (a,b) => 4*((b-top)*width + a-left);
    const shift = [0,0,0];
    let best = Infinity, dx = 0, dy = 0;
    if (!offset) {
      for (let k=0;k<24;k++) {
        const a = Math.round(2.4*r*Math.cos(k*Math.PI/12)), b = Math.round(2.4*r*Math.sin(k*Math.PI/12));
        if (x+a-r<0 || y+b-r<0 || x+a+r>=w || y+b+r>=height) continue;
        const sums = [0,0,0];
        let count = 0, score = 0;
        for (let j=0;j<40;j++) {
          const u = x+Math.round(r*Math.cos(j*Math.PI/20)), v = y+Math.round(r*Math.sin(j*Math.PI/20));
          if (u<0 || v<0 || u>=w || v>=height) continue;
          count++;
          for (let c=0;c<3;c++) {
            const diff = data[pos(u,v)+c]-data[pos(u+a,v+b)+c];
            sums[c] += diff; score += diff*diff;
          }
        }
        if (count && score/count < best) {
          best = score/count; dx = a; dy = b;
          for (let c=0;c<3;c++) shift[c] = sums[c]/count;
        }
      }
      if (!Number.isFinite(best)) return;
    } else { dx = offset.x; dy = offset.y; }
    const l = Math.max(x-r,0,-dx), t = Math.max(y-r,0,-dy);
    const bw = Math.min(x+r+1,w,w-dx)-l, bh = Math.min(y+r+1,height,height-dy)-t;
    if (bw<=0 || bh<=0) return;
    const donor = offset ? region(image,paint,l+dx,t+dy,bw,bh).data : data;
    const out = ctx.getImageData(l,t,bw,bh);
    for (let v=t;v<t+bh;v++) for (let u=l;u<l+bw;u++) {
      const alpha = Math.min(1, (1-Math.hypot(u-x,v-y)/r)*4);
      if (alpha<=0) continue;
      const i = ((v-t)*bw+u-l)*4, from = offset ? i : pos(u+dx,v+dy);
      for (let c=0;c<3;c++) out.data[i+c] = data[pos(u,v)+c]*(1-alpha)+(donor[from+c]+shift[c])*alpha;
      out.data[i+3] = 255;
    }
    doc.capture(l,t,bw,bh);
    ctx.putImageData(out,l,t);
  }
  function attach(p, image, canvas, stage, point, status, update, panning) {
    const paint = h("canvas", { class:"pd-paint" });
    stage.insertBefore(paint, canvas);
    const ctx = paint.getContext("2d", { willReadFrequently:true });
    const doc = active = { path:p.path, paint, ctx, image, status, undo:[], redo:[], dirty:false };
    let anchor, drag, loading = true;
    function ready() {
      if (!image.naturalWidth || paint.dataset.ready) return;
      paint.dataset.ready = "1";
      paint.width = image.naturalWidth; paint.height = image.naturalHeight;
      const saved = drafts.get(p.path);
      if (saved) {
        const previous = new Image();
        previous.onload = () => { ctx.drawImage(previous,0,0); loading = false; doc.dirty = true; update(); };
        previous.src = saved;
      } else loading = false;
    }
    image.addEventListener("load", ready); ready();
    // Снимки истории охватывают только плитки, затронутые мазком.
    doc.capture = (l,t,w,height) => {
      for (let y=t-t%128;y<t+height;y+=128) for (let x=l-l%128;x<l+w;x+=128) {
        const key = y*paint.width+x;
        if (!drag.tiles.has(key)) drag.tiles.set(key, { x,y, data:ctx.getImageData(x,y,128,128) });
      }
    };
    function sync() {
      if (doc.dirty) drafts.set(p.path,paint.toDataURL("image/png"));
      else drafts.delete(p.path);
      update();
    }
    doc.history = (reverse) => {
      const from = reverse ? doc.redo : doc.undo;
      if (!from.length || drag) return false;
      const before = from.pop();
      const tiles = before.tiles.map(({x,y}) => ({ x,y,data:ctx.getImageData(x,y,128,128) }));
      (reverse ? doc.undo : doc.redo).push({ tiles, dirty:doc.dirty });
      for (const tile of before.tiles) ctx.putImageData(tile.data,tile.x,tile.y);
      doc.dirty = before.dirty; sync();
      return true;
    };
    canvas.addEventListener("pointerdown", e => {
      if (!local() || S.panel !== "retouch" || panning() || e.button !== 0 || e.defaultPrevented || loading || busy()) return;
      const pt = point(e);
      if (e.altKey) { anchor = pt; status.textContent = "Образец выбран. Проведи по месту замены."; return; }
      if (S.maskTool === "clone" && !anchor) { status.textContent = "Alt + клик по образцу, затем рисуй по месту замены."; return; }
      const r = Math.max(2, Math.min(180, Math.round(S.maskSize*paint.width/canvas.getBoundingClientRect().width/2)));
      const offset = S.maskTool === "clone" ? { x:Math.round(anchor.x-pt.x), y:Math.round(anchor.y-pt.y) } : null;
      canvas.setPointerCapture(e.pointerId);
      drag = { pt, r, offset, tiles:new Map() };
      dab(doc,pt,r,offset);
    });
    const cursor = h("div", { class:"pd-cursor" });
    stage.append(cursor);
    canvas.addEventListener("pointerleave", () => { cursor.hidden = true; });
    canvas.addEventListener("pointermove", e => {
      cursor.hidden = panning() || !["ai","retouch"].includes(S.panel) || ["rect","wand"].includes(S.maskTool);
      const box = canvas.getBoundingClientRect();
      const diameter = local() ? Math.min(S.maskSize,360*box.width/paint.width) : S.maskSize;
      Object.assign(cursor.style,{ width:diameter+"px", height:diameter+"px",
        left:(e.clientX-box.left)+"px",top:(e.clientY-box.top)+"px" });
      if (!drag) return;
      const b = point(e), a = drag.pt, len = Math.hypot(b.x-a.x,b.y-a.y);
      if (len < drag.r*.28) return;
      const n = Math.min(100, Math.ceil(len/(drag.r*.5)));
      for (let j=1;j<=n;j++) dab(doc, { x:a.x+(b.x-a.x)*j/n, y:a.y+(b.y-a.y)*j/n }, drag.r, drag.offset);
      drag.pt = b;
    });
    canvas.addEventListener("lostpointercapture", () => {
      if (!drag) return;
      const tiles = Array.from(drag.tiles.values());
      drag = null;
      if (!tiles.length) return;
      doc.undo.push({ tiles,dirty:doc.dirty });
      doc.redo.length = 0;
      while (doc.undo.length>1 && (doc.undo.length>40 || doc.undo.reduce((n,x)=>n+x.tiles.length,0)>1536)) doc.undo.shift();
      doc.dirty = true; sync();
      status.textContent = "Правка на отдельном слое · Ctrl+Z отменяет мазок. Сохрани копию для дальнейшей обработки.";
    });
  }
  function wand(image, ctx, pt) {
    const scale = Math.min(1, 1200/Math.max(image.naturalWidth,image.naturalHeight));
    const w = Math.round(image.naturalWidth*scale), height = Math.round(image.naturalHeight*scale);
    const tmp = h("canvas", { width:w, height });
    const c = tmp.getContext("2d");
    c.drawImage(image,0,0,w,height);
    const colors = c.getImageData(0,0,w,height).data, mask = c.createImageData(w,height);
    const seed = Math.min(height-1,Math.floor(pt.y*height/ctx.canvas.height))*w + Math.min(w-1,Math.floor(pt.x*w/ctx.canvas.width));
    const queue = new Int32Array(w*height), seen = new Uint8Array(w*height);
    let read = 0, end = 0;
    function add(i) {
      if (seen[i]) return;
      seen[i] = 1;
      let sum = 0;
      for (let k=0;k<3;k++) sum += (colors[i*4+k]-colors[seed*4+k])**2;
      if (sum<=S.tolerance**2) queue[end++] = i;
    }
    add(seed);
    while (read<end) {
      const i = queue[read++];
      mask.data.set([255,56,56,255],i*4);
      if (i%w) add(i-1);
      if (i%w<w-1) add(i+1);
      if (i>=w) add(i-w);
      if (i<w*(height-1)) add(i+w);
    }
    c.putImageData(mask,0,0); ctx.drawImage(tmp,0,0,ctx.canvas.width,ctx.canvas.height);
  }
  function preview() {
    clearTimeout(previewTimer);
    const seq = ++previewSeq, doc = active;
    if (!doc?.image.isConnected) return;
    doc.paint.parentNode.querySelector(".pd-color")?.remove();
    if (S.panel !== "color" || !Object.values(S.color).some(Boolean)) return;
    previewTimer = setTimeout(async () => {
      try {
        const r = await fetch("/api/gen/color-preview", { method:"POST", headers:{"Content-Type":"application/json"},
          body:JSON.stringify({ path:doc.path,color:S.color }) });
        if (!r.ok) throw Error();
        const blob = await r.blob();
        if (seq!==previewSeq || !doc.image.isConnected) return;
        const url = URL.createObjectURL(blob);
        const pic = h("img",{ class:"pd-color",src:url,onload:()=>URL.revokeObjectURL(url) });
        doc.paint.before(pic);
      } catch { if (doc.image.isConnected) doc.status.textContent = "Не удалось показать цвет. Проверь исходный файл."; }
    },180);
  }
  return { rail, strip, local, remember, attach, wand, preview, busy,
    patch:() => drafts.get(S.photos[0]?.path),
    undo:redo => active?.paint.isConnected && active.history(redo),
    can:redo => active?.paint.isConnected && (redo ? active.redo : active.undo).length };
})();
