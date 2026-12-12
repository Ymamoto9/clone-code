/* Локальные инструменты холста. В историю попадают только изменённые прямоугольники. */
window.PhotoDesk = (() => {
  const { h, S } = Gen;
  const drafts = new Map();
  const recent = [];
  const examples = [
    ["Улыбка и авиаторы","Lower the raised hand completely away from the mouth, put that hand into his trouser pocket. Give the same boy a wide cheerful smile showing natural white teeth and a complete pair of dark aviator sunglasses over both eyes with thin silver frames. Preserve his age, hair, shirt and face shape.","Выдели оба глаза, рот и всю руку от плеча до кармана с запасом.",true],
    ["Очки вверх ногами","Add a pair of round dark blue mirrored sunglasses with thin gold rims covering both eyes of the upside-down boy. Keep the face upside down and his original expression.","Выдели оба глаза вместе с висками на перевёрнутом портрете.",true],
    ["Верхом на страусе","A funny realistic photograph of the same boy riding a real ostrich through the colorful ball pit. The boy is sitting upright astride the feathered back, his near leg bent over the black feathers, his outstretched hand on its long neck. The ostrich body fills the lower center and its long neck and small head rise to the right of the boy. Keep his exact face, age, dark clothing, background and indoor lighting. Show the entire head of the bird.","Подойдёт сидячая поза в бассейне с шарами. Изменится весь кадр.",false],
    ["Слонёнок слева","Add a small realistic baby elephant standing on the floor on the far left of the photo, fully visible in the empty space against the red wall. It faces right toward the boys, raising its trunk playfully. Match the flash lighting and floor shadows. Keep both boys exactly as they are, preserve their faces, clothing, positions, age and framing.","Нужно свободное место слева. Изменится весь кадр.",false],
  ];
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
    const c = tmp.getContext("2d",{willReadFrequently:true});
    c.drawImage(image, x,y,w,height, 0,0,w,height);
    c.drawImage(paint, x,y,w,height, 0,0,w,height);
    return c.getImageData(0,0,w,height);
  }
  // Одна текстура для всего выделения. Сравниваем только внешнюю границу,
  // ни один пиксель внутри дефекта не может попасть в образец.
  function heal(doc, stencil, bounds) {
    const { image, paint, ctx } = doc;
    const [x,y,w,h] = bounds;
    if (w*h > 4000000) return false;
    const mask = stencil.getImageData(x,y,w,h).data;
    const edge = [];
    for (let j=1;j<h-1;j++) for (let i=1;i<w-1;i++) {
      const n = (j*w+i)*4+3;
      if (!mask[n] && (mask[n-4] || mask[n+4] || mask[n-w*4] || mask[n+w*4])) edge.push(n-3);
    }
    if (!edge.length) return false;
    // Один проход чтения холста для всей окрестности небольшого дефекта.
    const nearby = w*h<=600000 ? region(image,paint,x-w,y-h,3*w,3*h).data : null;
    const sampleAt = (dx,dy) => {
      if (!nearby) return region(image,paint,x+dx,y+dy,w,h).data;
      const pixels=new Uint8ClampedArray(4*w*h);
      for (let row=0;row<h;row++) {
        const start=((h+dy+row)*3*w+w+dx)*4;
        pixels.set(nearby.subarray(start,start+4*w),row*4*w);
      }
      return pixels;
    };
    const base=sampleAt(0,0);
    let best = Infinity, donor, correction;
    const step = Math.max(1,Math.ceil(edge.length/300));
    for (const [dx,dy] of [[0,-h],[0,h],[-w,0],[w,0],[-w,-h],[w,-h],[-w,h],[w,h]]) {
      if (x+dx<0 || y+dy<0 || x+dx+w>paint.width || y+dy+h>paint.height) continue;
      const sample=sampleAt(dx,dy);
      const delta = [0,0,0];
      let score=0, count=0;
      for (let k=0;k<edge.length;k+=step) {
        count++;
        for (let c=0;c<3;c++) {
          const n=edge[k]+c, diff=base[n]-sample[n];
          delta[c]+=diff; score+=diff*diff;
        }
      }
      if (score<best) { best=score; donor=sample; correction=delta.map(v=>v/count); }
    }
    if (!donor) return false;
    const out=ctx.getImageData(x,y,w,h);
    for (let i=0;i<mask.length;i+=4) {
      const a=mask[i+3]/255;
      if (!a) continue;
      for (let c=0;c<3;c++) out.data[i+c]=base[i+c]*(1-a)+(donor[i+c]+correction[c])*a;
      out.data[i+3]=255;
    }
    doc.capture(x,y,w,h);
    ctx.putImageData(out,x,y);
    return true;
  }
  function dab(doc, pt, radius, offset) {
    const { image, paint, ctx } = doc;
    const w=paint.width, height=paint.height, r=radius;
    const x=Math.round(pt.x), y=Math.round(pt.y);
    const {x:dx,y:dy}=offset;
    const l = Math.max(x-r,0,-dx), t = Math.max(y-r,0,-dy);
    const bw = Math.min(x+r+1,w,w-dx)-l, bh = Math.min(y+r+1,height,height-dy)-t;
    if (bw<=0 || bh<=0) return;
    const donor = region(image,paint,l+dx,t+dy,bw,bh).data;
    const base = region(image,paint,l,t,bw,bh).data;
    const out = ctx.getImageData(l,t,bw,bh);
    for (let v=t;v<t+bh;v++) for (let u=l;u<l+bw;u++) {
      const alpha = Math.min(1, (1-Math.hypot(u-x,v-y)/r)*4);
      if (alpha<=0) continue;
      const i = ((v-t)*bw+u-l)*4;
      for (let c=0;c<3;c++) out.data[i+c] = base[i+c]*(1-alpha)+donor[i+c]*alpha;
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
    const cover = h("canvas", {class:"pd-stencil"});
    canvas.before(cover);
    const stencil = cover.getContext("2d", {willReadFrequently:true});
    const pending = [], future = [];
    doc.pending = pending;
    doc.future = future;
    let anchor, drag, loading = true;
    function trace(a,b,r) {
      stencil.lineWidth=2*r; stencil.lineCap="round"; stencil.strokeStyle="#ff426a";
      stencil.beginPath(); stencil.moveTo(a.x,a.y); stencil.lineTo(b.x+.001,b.y); stencil.stroke();
    }
    function redraw() {
      stencil.clearRect(0,0,cover.width,cover.height);
      for (const {points,r} of pending) points.forEach((b,i)=>trace(points[i-1]||b,b,r));
      status.textContent = pending.length ? "Выделено мазков: "+pending.length+" · Enter — применить · Esc — сбросить" : "Выдели дефект кистью J";
      update();
    }
    doc.apply = cancel => {
      if (drag || busy() || !pending.length) return;
      if (!cancel) {
        let l=paint.width,t=paint.height,right=0,bottom=0;
        for (const {points,r} of pending) for (const pt of points) {
          l=Math.min(l,pt.x-r-3); t=Math.min(t,pt.y-r-3);
          right=Math.max(right,pt.x+r+3); bottom=Math.max(bottom,pt.y+r+3);
        }
        l=Math.max(0,Math.floor(l)); t=Math.max(0,Math.floor(t));
        const w=Math.min(paint.width,Math.ceil(right))-l, height=Math.min(paint.height,Math.ceil(bottom))-t;
        drag={tiles:new Map()};
        if (!heal(doc,stencil,[l,t,w,height])) {
          drag=null;
          status.textContent="Не нашёл целый образец. Выдели меньший участок или используй штамп.";
          return;
        }
      }
      pending.length=future.length=0; redraw();
      if (!cancel) commit();
    };
    function ready() {
      if (!image.naturalWidth || paint.dataset.ready) return;
      paint.dataset.ready = "1";
      paint.width = image.naturalWidth; paint.height = image.naturalHeight;
      cover.width=paint.width; cover.height=paint.height;
      const saved = drafts.get(p.path);
      if (saved) {
        for (const {x,y,data} of saved.values()) ctx.putImageData(data,x,y);
        doc.dirty=true;
        update();
      }
      loading=false;
    }
    image.addEventListener("load", ready); ready();
    // Снимки истории охватывают только плитки, затронутые мазком.
    doc.capture = (l,t,w,height) => {
      for (let y=t-t%128;y<t+height;y+=128) for (let x=l-l%128;x<l+w;x+=128) {
        const key = y*paint.width+x;
        if (!drag.tiles.has(key)) drag.tiles.set(key, { x,y, data:ctx.getImageData(x,y,128,128) });
      }
    };
    // В черновике храним только заполненные плитки. Кодируем PNG один раз при сохранении.
    function sync(tiles) {
      if (doc.dirty) {
        const saved=drafts.get(p.path) || new Map();
        for (const {x,y} of tiles) {
          const data=ctx.getImageData(x,y,128,128);
          const key=y*paint.width+x;
          let i=3;
          while (i<data.data.length && !data.data[i]) i+=4;
          if (i<data.data.length) saved.set(key,{x,y,data});
          else saved.delete(key);
        }
        drafts.set(p.path,saved);
      } else drafts.delete(p.path);
      update();
    }
    doc.history = (reverse) => {
      if (!drag && (pending.length || future.length)) {
        const source = reverse ? future : pending;
        if (!source.length) return false;
        (reverse ? pending : future).push(source.pop()); redraw(); return true;
      }
      const from = reverse ? doc.redo : doc.undo;
      if (!from.length || drag) return false;
      const before = from.pop();
      const tiles = before.tiles.map(({x,y}) => ({ x,y,data:ctx.getImageData(x,y,128,128) }));
      (reverse ? doc.undo : doc.redo).push({ tiles, dirty:doc.dirty });
      for (const tile of before.tiles) ctx.putImageData(tile.data,tile.x,tile.y);
      doc.dirty = before.dirty; sync(tiles);
      return true;
    };
    canvas.addEventListener("pointerdown", e => {
      if (drag || !local() || S.panel !== "retouch" || panning() || e.button !== 0 || e.defaultPrevented || loading || busy()) return;
      const pt = point(e);
      if (e.altKey && S.maskTool==='clone') { anchor = pt; status.textContent = "Образец выбран. Проведи по месту замены."; return; }
      if (S.maskTool === "clone" && !anchor) { status.textContent = "Alt + клик по образцу, затем рисуй по месту замены."; return; }
      const r = Math.max(2, Math.min(180, Math.round(S.maskSize*paint.width/canvas.getBoundingClientRect().width/2)));
      const offset = S.maskTool === "clone" ? { x:Math.round(anchor.x-pt.x), y:Math.round(anchor.y-pt.y) } : null;
      canvas.setPointerCapture(e.pointerId);
      drag = { pt, r, offset, tiles:new Map() };
      if (!offset) { drag.points=[pt]; trace(pt,pt,r); }
      else { future.length=0; dab(doc,pt,r,offset); }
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
      if (drag.points) { drag.points.push(b); trace(a,b,drag.r); drag.pt=b; return; }
      if (len < drag.r*.28) return;
      const n = Math.min(100, Math.ceil(len/(drag.r*.5)));
      for (let j=1;j<=n;j++) dab(doc, { x:a.x+(b.x-a.x)*j/n, y:a.y+(b.y-a.y)*j/n }, drag.r, drag.offset);
      drag.pt = b;
    });
    canvas.addEventListener("pointercancel", () => {
      if (drag?.points) { drag=null; redraw(); }
    });
    canvas.addEventListener("lostpointercapture", () => {
      if (!drag) return;
      if (drag.points) {
        pending.push(drag); future.length=0; drag=null; redraw();
      } else commit();
    });
    function commit() {
      const tiles = Array.from(drag.tiles.values());
      drag = null;
      if (!tiles.length) return;
      doc.undo.push({ tiles,dirty:doc.dirty });
      doc.redo.length = 0;
      while (doc.undo.length>1 && (doc.undo.length>40 || doc.undo.reduce((n,x)=>n+x.tiles.length,0)>1536)) doc.undo.shift();
      doc.dirty = true; sync(tiles);
      status.textContent = "Правка на отдельном слое · Ctrl+Z отменяет мазок. Сохрани копию для дальнейшей обработки.";
    }
  }
  function peekButton() {
    const peek=btn("Удерживай · весь слой ИИ",()=>{},"chip");
    function reveal(on) {
      const layer=document.querySelector(".pd-full-layer");
      if (!layer?.naturalWidth) return;
      layer.hidden=!on;
      layer.parentElement.classList.toggle("pd-peeking",on);
    }
    peek.onpointerdown=e=>{ peek.setPointerCapture(e.pointerId); reveal(true); };
    peek.onlostpointercapture=peek.onblur=()=>reveal(false);
    peek.onkeydown=e=>{ if (e.code==="Space") { e.preventDefault(); e.stopPropagation(); reveal(true); } };
    peek.onkeyup=()=>reveal(false);
    return peek;
  }
  function poseHint(area) {
    const choices=h("div",{class:"chips"});
    const box=h("div",{class:"pd-pose"},h("div",{class:"note"},
      "Куда переместить руку? Укажи конечную позу, чтобы модель сохранила предплечье и кисть."),choices);
    function check() {
      const text=area.value;
      box.hidden=!/рук[уаиеой]/i.test(text) || !/уб[еи]р|опуст|отвед|перемест/i.test(text) ||
        /карман|вдоль тела|на бедр|на пояс|на колен|за спин|за голов/i.test(text);
    }
    for (const [label,phrase] of [["В карман","Опусти поднятую руку от лица и положи кисть этой руки в карман брюк"],
      ["Вдоль тела","Опусти руку вдоль тела, сохрани естественный изгиб локтя и видимую кисть"],
      ["На колено","Положи руку на колено, сохрани естественную форму предплечья и кисти"]]) {
      choices.append(btn(label,()=>{
        const original=area.value.trim();
        const fromFace=/уб[еи]р[иь](?:те)?\s+(?:у (?:него|неё|нее)\s+)?рук[уи]\s+(?:у|от)\s+(?:рта|лица)/i;
        area.value=fromFace.test(original) ? original.replace(fromFace,phrase) :
          original.replace(/[.\s]+$/,"")+". "+phrase+".";
        area.dispatchEvent(new Event("input",{bubbles:true}));
        area.focus();
      },"chip"));
    }
    area.addEventListener("input",check); check();
    return box;
  }
  function maskWarning(prompt) {
    const canvas = document.querySelector(".edit-mask-canvas");
    if (!canvas || canvas.dataset.loading) return "";
    const hand = /рук[уаиеой]|\bhand\b/i.test(prompt);
    const glasses = /(?:^|[^а-яё])очк[иао]|авиатор|sunglasses|aviator/i.test(prompt);
    const smile = /улыб|smil/i.test(prompt);
    if (!glasses && !(hand && smile)) return "";
    // Учитываем раздельные мазки. Не читаем многомегапиксельный холст целиком.
    const small = h("canvas",{width:256,height:256});
    const c = small.getContext("2d");
    c.drawImage(canvas,0,0,256,256);
    const data = c.getImageData(0,0,256,256).data;
    let l=256,t=256,r=-1,b=-1,count=0;
    for (let i=3;i<data.length;i+=4) if (data[i]) {
      const x=(i>>2)%256, y=i>>10;
      l=Math.min(l,x); r=Math.max(r,x); t=Math.min(t,y); b=Math.max(b,y); count++;
    }
    if (r-l>=12 && (!hand || b-t>=36) && (!smile || b-t>=16) && count>180) return "";
    return "Выделено около "+(100*count/65536).toFixed(1)+"% кадра. Всё за границей выделения будет отсечено. " +
      (glasses ? "Проверь, что в маске оба глаза и дужки. " : "") +
      (hand ? "Выдели руку целиком и место, куда её переместить. Например, укажи в запросе «положи руку в карман». " : "") +
      (smile ? "Для улыбки нужен рот и область вокруг него. " : "");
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
  return { rail, strip, local, remember, attach, wand, preview, busy, examples, maskWarning, poseHint, peekButton,
    pending:() => active?.paint.isConnected && active.pending.length,
    apply:cancel => active?.paint.isConnected && active.apply(cancel),
    hasPatch:() => drafts.has(S.photos[0]?.path),
    patch:() => active?.paint.isConnected && active.path===S.photos[0]?.path && active.dirty ?
      active.paint.toDataURL("image/png") : null,
    undo:redo => active?.paint.isConnected && active.history(redo),
    can:redo => active?.paint.isConnected && (active.pending.length || active.future.length ? (redo ? active.future : active.pending) : (redo ? active.redo : active.undo)).length };
})();
