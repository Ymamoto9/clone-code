// Тематические детали. Значения хранятся отдельно от авторского текста.
const GenTopics = (() => {
  const field = (id, label, pairs) => ({ id, label, choices: pairs.split("|").map(p => p.split("=")) });
  const group = (title, ...fields) => ({ title, fields });
  const person = group("Персонаж",
    field("who","Кто","Женщина=adult woman|Мужчина=adult man|Пара=adult couple|Группа=group of adults"),
    field("age","Возраст","25–35=around 30 years old|40–50=middle-aged|60–70=in their sixties|75+=elderly"),
    field("origin","Происхождение","Восточная Азия=East Asian|Южная Азия=South Asian|Центральная Азия=Central Asian|Юго-Восточная Азия=Southeast Asian|Европа=European|Африка=African|Ближний Восток=Middle Eastern|Латинская Америка=Latin American|Смешанное=mixed ancestry"),
    field("skin","Тон кожи","Очень светлый=very fair skin|Светлый=fair skin|Оливковый=olive skin|Золотистый=golden skin|Смуглый=tan skin|Тёмный=dark brown skin|Глубокий тёмный=deep dark skin"),
    field("build","Телосложение","Худощавое=slender build|Среднее=average build|Спортивное=athletic build|Мускулистое=muscular build|Полное=plus size"));
  const face = group("Лицо и волосы",
    field("face","Форма лица","Овальное=oval face|Круглое=round face|Угловатое=angular face|Высокие скулы=high cheekbones"),
    field("eyes","Глаза","Карие=brown eyes|Голубые=blue eyes|Зелёные=green eyes|Серые=gray eyes|Янтарные=amber eyes"),
    field("hair","Причёска","Короткая=short hair|Каре=bob haircut|Длинные=long flowing hair|Кудри=curly hair|Коса=braided hair|Пучок=hair bun|Хвост=ponytail|Без волос=bald"),
    field("color","Цвет волос","Чёрный=black hair|Каштановый=chestnut hair|Русый=dark blond hair|Блонд=blonde hair|Рыжий=red hair|Седой=silver hair|Розовый=pink hair|Синий=blue hair"),
    field("detail","Детали","Веснушки=freckles|Ямочки=dimples|Борода=beard|Щетина=stubble|Яркий макияж=bold makeup|Естественная кожа=natural skin texture"));
  const clothes = group("Одежда и аксессуары",
    field("outfit","Наряд","Костюм=tailored suit|Платье=evening dress|Футболка и джинсы=T-shirt and jeans|Пальто=long coat|Куртка=biker jacket|Худи=hoodie|Спортивная форма=tracksuit|Кимоно=kimono|Доспехи=fantasy armor|Рубашка=button-up shirt"),
    field("fabric","Материал","Лён=linen clothing|Бархат=velvet clothing|Шёлк=silk clothing|Кожа=leather clothing|Деним=denim clothing|Трикотаж=knitwear"),
    field("dye","Цвет одежды","Белый=white outfit|Чёрный=black outfit|Красный=red outfit|Синий=blue outfit|Изумрудный=emerald outfit|Песочный=beige outfit|Розовый=pink outfit"),
    field("fit","Крой","Свободный=loose fit|Приталенный=fitted cut|Оверсайз=oversized clothes|Асимметрия=asymmetric cut"),
    field("accessory","Аксессуар","Очки=eyeglasses|Шляпа=wide brim hat|Серьги=earrings|Шарф=scarf|Часы=wristwatch|Наушники=headphones|Сумка=shoulder bag"));
  const pose = group("Поза и эмоции",
    field("pose","Поза","Стоя=standing|Сидя=sitting|В шаге=walking|Бег=running|Танец=dancing|Лёжа=reclining|У стены=leaning against a wall|Прыжок=jumping"),
    field("hands","Руки","В карманах=hands in pockets|Скрещены=arms crossed|На поясе=hands on hips|Вверх=arms raised|У лица=hand near cheek"),
    field("look","Взгляд","В камеру=looking at viewer|Вдаль=looking into distance|Вниз=looking down|Через плечо=looking over shoulder|Глаза закрыты=eyes closed"),
    field("mood","Эмоция","Улыбка=smiling|Смех=laughing|Спокойствие=calm expression|Грусть=sad expression|Удивление=surprised|Решимость=determined expression|Задумчивость=pensive"));
  const camera = group("Композиция",
    field("shot","План","Макро=macro shot|Крупный=close-up|Средний=medium shot|В полный рост=full body|Общий=wide shot"),
    field("angle","Ракурс","На уровне глаз=eye level|Сверху=high angle|Снизу=low angle|С высоты птичьего полёта=aerial view|Профиль=side view|Три четверти=three-quarter view|Со спины=rear view"),
    field("frame","Расположение","В центре=centered composition|Слева=subject on left third|Справа=subject on right third|Диагональ=diagonal composition|Симметрия=symmetrical composition"),
    field("lens","Оптика","24 мм=24mm wide angle|35 мм=35mm lens|50 мм=50mm lens|85 мм=85mm portrait lens|200 мм=200mm telephoto"),
    field("focus","Резкость","Всё в фокусе=deep focus|Боке=soft background bokeh|Движение=motion blur|Мягкий фокус=soft focus"));
  const setting = group("Место и свет",
    field("place","Фон","Студия=studio backdrop|Улица=city street|Крыша=rooftop|Кафе=cafe interior|Комната=cozy room|Лес=forest|Горы=mountains|Берег=seashore|Поле=meadow|Пустыня=desert|Под водой=underwater|Космос=outer space"),
    field("time","Время","Рассвет=dawn|День=daytime|Закат=sunset|Сумерки=blue hour|Ночь=night"),
    field("weather","Погода","Ясно=clear sky|Дождь=rain|Снег=snowfall|Туман=mist|Гроза=thunderstorm|Ветер=windy"),
    field("light","Свет","Мягкий=soft diffused light|Контровой=rim lighting|Боковой=side lighting|Неон=neon lighting|Жёсткий=hard shadows|Свечи=candlelight|Из окна=window light|Объёмный=volumetric light"));
  const palette = field("palette","Палитра","Тёплая=warm palette|Холодная=cool tones|Пастель=pastel colors|Монохром=monochrome|Два цвета=duotone|Контрастная=high contrast|Приглушённая=muted colors|Кислотная=acid colors");
  const style = group("Стиль и цвет",
    field("style","Техника","Фотография=photograph|Кинематограф=cinematic film still|Плёнка=analog film photo|Акварель=watercolor painting|Масло=oil painting|Графика=ink drawing|3D=3D render|Иллюстрация=digital illustration"), palette);
  const animal = group("Животное",
    {id:"breed",label:"Порода или точный вид",prefix:"breed or species"},
    field("species","Вид","Кошка=cat|Собака=dog|Лошадь=horse|Лиса=fox|Волк=wolf|Медведь=bear|Тигр=tiger|Лев=lion|Олень=deer|Кролик=rabbit|Сова=owl|Орёл=eagle|Попугай=parrot|Дельфин=dolphin|Рыба=fish|Ящерица=lizard|Бабочка=butterfly"),
    field("number","Количество","Одно=single animal|Два=two animals|Семья=animal family|Стая=group of animals"),
    field("life","Возраст","Детёныш=baby animal|Молодое=young animal|Взрослое=adult animal|Пожилое=old animal"),
    field("coat","Покров","Пушистый=fluffy fur|Гладкий=short glossy fur|Длинная шерсть=long fur|Перья=detailed feathers|Чешуя=iridescent scales"),
    field("mark","Окрас","Рыжий=ginger coloring|Белый=white coloring|Чёрный=black coloring|Серый=gray coloring|Полосатый=striped markings|Пятнистый=spotted markings|Трёхцветный=tricolor markings"));
  const behavior = group("Поведение",
    field("action","Действие","Сидит=sitting|Спит=sleeping|Бежит=running|Прыгает=leaping|Играет=playing|Летит=flying|Плывёт=swimming|Крадётся=stalking|Ест=eating"),
    field("temper","Характер","Любопытный=curious expression|Спокойный=relaxed|Настороженный=alert|Игривый=playful|Грозный=fierce"),
    field("tail","Хвост","Вверх=raised tail|Пушистый=bushy tail|Закручен=curled tail|Раскрыт=spread tail feathers"),
    field("pet","Детали","Ошейник=collar|Бант=bow tie|Игрушка=with a toy|Мокрая шерсть=wet fur|Следы=paw prints"));
  const anime = group("Рисовка",
    field("genre","Жанр","Повседневность=slice of life|Фэнтези=fantasy|Киберпанк=cyberpunk|Романтика=romance|Мистика=supernatural|Космоопера=space opera|Приключение=adventure"),
    field("line","Контур","Тонкий=fine lineart|Выразительный=bold outlines|Живой=sketchy linework|Тушь=manga ink lines"),
    field("shade","Покраска","Сел-шейдинг=cel shading|Мягкая=soft shading|Ретро 90-х=1990s anime style|Манга=manga screentones|Живописная=painterly anime"),
    field("effect","Эффект","Лепестки=falling petals|Искры=glowing sparks|Линии скорости=speed lines|Блики=lens flare|Магия=magical aura"), palette);
  const design = group("Макет и надписи",
    field("layout","Макет","По центру=centered layout|Сетка=modular grid|Диагональ=diagonal layout|Асимметрия=asymmetric layout|Много воздуха=generous negative space"),
    field("art","Графика","Коллаж=paper collage|Вектор=flat vector graphics|Гравюра=engraving|Фото=editorial photography|Минимализм=minimalist design|Поп-арт=pop art|Ретро=vintage print|Баухаус=Bauhaus geometry"),
    field("font","Шрифт","Гротеск=bold sans-serif typography|С засечками=serif typography|Рукописный=hand lettering|Узкий=condensed type|Трафарет=stencil typography"),
    field("position","Заголовок","Сверху=headline at top|В центре=headline in center|Снизу=headline at bottom|Слева=left aligned headline"),
    {id:"title",label:"Текст заголовка",prefix:"headline"},
    {id:"sub",label:"Вторая строка",prefix:"subtitle"});
  const print = group("Цвет и печать", palette,
    field("texture","Фактура","Гладкая=smooth finish|Зерно=print grain|Бумага=textured paper|Растр=halftone dots|Потёртости=distressed ink"),
    field("border","Поля","В край=full bleed|Рамка=thin border|Широкие=wide margins|Двойная рамка=double border"));
  const characters = [person, face, clothes, pose, camera, setting];
  const topics = {
    people:["Люди","adult portrait",[...characters,style]],
    animals:["Животные","animal portrait",[animal,behavior,camera,setting,style]],
    anime:["Аниме","anime illustration, original character",[anime,...characters]],
    hentai:["Хентай 18+","2D erotic anime illustration, fictional adults over 25 only",[
      group("Атмосфера",field("tone","Настроение","Романтика=romantic mood|Нежность=tender mood|Драма=dramatic tension|Флирт=flirtatious expression"),
        field("scene","Сцена","Свидание=evening date|Объятие=embracing couple|Поцелуй=kissing couple|Будуар=boudoir illustration")),anime,...characters]],
    poster:["Постеры","art poster",[group("Тема постера",
      field("type","Назначение","Кино=movie poster|Музыка=music poster|Игра=game poster|Путешествие=travel poster|Интерьер=decorative wall art|Спорт=sports poster"),
      field("hero","Главный образ","Силуэт=silhouette|Портрет=hero portrait|Пейзаж=panoramic landscape|Архитектура=architectural landmark|Абстракция=abstract shapes|Предмет=single iconic object")),design,print,setting]],
    placard:["Плакаты","graphic communication poster",[group("Задача плаката",
      field("purpose","Назначение","Событие=event announcement|Реклама=product advertisement|Социальный=public awareness campaign|Обучение=educational chart|Навигация=wayfinding sign"),
      field("message","Акцент","Лозунг=oversized slogan|Дата=prominent date|Пиктограмма=central pictogram|Схема=step-by-step diagram|Товар=product hero shot"),
      {id:"cta",label:"Призыв к действию",prefix:"call to action"}),design,print]],
    landscape:["Пейзажи","landscape",[group("Природа",
      field("season","Сезон","Весна=spring|Лето=summer|Осень=autumn|Зима=winter"),
      field("water","Вода","Река=winding river|Озеро=still lake|Водопад=waterfall|Волны=ocean waves"),
      field("foreground","Передний план","Камни=rocks in foreground|Цветы=wildflowers in foreground|Тропа=leading path|Дерево=tree framing the view")),setting,camera,style]]
  };

  function allowed(id, adult) {
    return typeof id === "string" && Object.hasOwn(topics,id) && (id !== "hentai" || adult);
  }
  function compile(S, family) {
    const draft = S.topics[S.tab];
    const text = S.prompt.trim();
    if (!draft || !allowed(draft.id,S.adult) || S.refine || S.localHeal) return {prompt:text};
    const {id, values} = draft;
    const [,base,groups] = topics[id];
    const parts = [base];
    for (const {fields} of groups) for (const {id:key,prefix} of fields) {
      const value = values[key]?.trim();
      if (value) parts.push(prefix && key !== "breed" ? prefix + ' "' + value + '"' : value);
    }
    const edit = S.tab === "edit";
    const tags = family === "sdxl";
    const details = parts.join(", ");
    const suffix = edit && !tags ? "Transform the source image to match this description: " + details : details;
    const prompt = [text,suffix].filter(Boolean).join(tags ? ", " : "\n");
    const maskRequired = edit && clothes.fields.some(f => values[f.id]);
    return {prompt, topic:{id,values:{...values},text}, maskRequired};
  }

  // Старый шаблон или вручную изменённый промпт сохраняем целиком.
  function restore(S, sp, family) {
    const t = sp.topic;
    delete S.topics[S.tab];
    S.prompt = sp.prompt ?? "";
    if (!t || !allowed(t.id,S.adult) || typeof t.text !== "string") return;
    const values = {};
    for (const f of topics[t.id][2].flatMap(g => g.fields)) {
      const value = t.values?.[f.id];
      if (typeof value === "string" && (f.prefix ? value.length <= 120 : f.choices.some(c => c[1] === value)))
        values[f.id] = value;
    }
    const candidate = {id:t.id,values};
    const check = {...S, topics:{[S.tab]:candidate}, prompt:t.text, localHeal:false, refine:null};
    if (compile(check,family).prompt !== sp.prompt) return;
    S.topics[S.tab] = candidate;
    S.prompt = t.text;
  }

  function panel(S,h,area,family,openLab) {
    if (S.refine) return null;
    const mode = S.tab;
    const root = h("div",{class:"topic-panel"});
    const drafts = new Map();
    const originalPlaceholder = area.placeholder;
    const tabs = h("div",{class:"topic-tabs",role:"group","aria-label":"Тема изображения"});
    const body = h("div");
    if (openLab) root.append(h("button",{type:"button",class:"chip",onclick:openLab},"Конструктор · без ручного промпта"));
    root.append(tabs,body);
    let update;
    function draw() {
      const draft = S.topics[mode];
      const id = draft?.id || "";
      area.placeholder = id ? "Дополнительные детали своими словами (необязательно)" : originalPlaceholder;
      tabs.replaceChildren();
      body.replaceChildren();
      for (const key of ["", ...Object.keys(topics)]) {
        if (key && !allowed(key,S.adult)) continue;
        tabs.append(h("button",{type:"button","data-topic":key,"aria-pressed":String(key===id),onclick:()=>{
          if (key===id) return;
          if (draft) drafts.set(id,draft);
          if (key) S.topics[mode] = drafts.get(key) || {id:key,values:{}};
          else delete S.topics[mode];
          draw();
          tabs.querySelector('[aria-pressed=true]').focus({preventScroll:true});
        }},key ? topics[key][0] : "Без темы"));
      }
      update = null;
      if (!draft) return;
      const {values} = draft;
      const counters = [];
      const preview = h("div",{class:"topic-preview"});
      const count = h("span");
      const warning = h("div",{class:"topic-warn"});
      const reset = h("button",{type:"button",onclick:()=>{ draft.values={}; draw(); }},"Сбросить детали");
      body.append(h("div",{class:"topic-row"},count,reset));
      for (const [i,{title,fields}] of topics[id][2].entries()) {
        const counter = h("small");
        counters.push(()=> {
          const n = fields.filter(f=>values[f.id]?.trim()).length;
          counter.textContent = n ? " · " + n : "";
        });
        const grid = h("div",{class:"topic-grid"});
        for (const f of fields) {
          const input = f.prefix ? h("input",{maxlength:120,placeholder:"Свой текст"}) :
            h("select",null,h("option",{value:""},"Авто"),f.choices.map(([label,value])=>h("option",{value},label)));
          input.value = values[f.id] || "";
          input.dataset.detail = f.id;
          input.addEventListener(f.prefix ? "input" : "change",()=>{
            if (input.value) values[f.id]=input.value;
            else delete values[f.id];
            update();
          });
          grid.append(h("label",null,f.label,input));
        }
        body.append(h("details",{open:i===0},h("summary",null,title,counter),grid));
      }
      const help = id==="poster" || id==="placard" ? "Модель может исказить надписи. Для точных букв проверь результат." :
        "Поза и сходство ориентировочные. «Авто» оставляет выбор модели.";
      body.append(warning,h("div",{class:"note"},help, family==="sdxl" ? " SDXL лучше понимает английские слова. Детали добавляются на английском." : ""),
        h("details",null,h("summary",null,"Запрос перед запуском"),preview));
      update = () => {
        counters.forEach(fn=>fn());
        const n = Object.values(values).filter(v=>v.trim()).length;
        count.textContent = "Выбрано деталей · " + n;
        reset.disabled = !Object.keys(values).length;
        const spec = compile(S,family);
        warning.textContent = spec.maskRequired ? "Для одежды и аксессуаров выдели область на фото." : "";
        preview.textContent = spec.prompt;
      };
      update();
    }
    area.addEventListener("input",()=>update?.());
    draw();
    return root;
  }
  return {panel, compile, restore};
})();
