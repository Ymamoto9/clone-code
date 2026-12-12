# -*- coding: utf-8 -*-
"""Встроенные авторские промпты по категориям и локальные художественные превью."""
import html


CATEGORIES = [
    ("trends", "🔥 Тренды"), ("cartoons", "🧸 Мультики"), ("anime", "🌸 Аниме"),
    ("solo", "👤 Соло"), ("photo", "📷 Фотография"), ("edit", "🪄 Правка фото"),
    ("video", "🎬 Видео"), ("adult", "🔞 18+"),
]

ITEMS = [
    {"id": "trend-neon", "cat": "trends", "title": "Неон после дождя", "art": "neon", "kind": "t2i", "ratio": "2:3",
     "prompt": "Кинематографичный портрет взрослого человека ночью после дождя, неоновые отражения на мокром асфальте, бирюзовый и оранжевый свет, анаморфотный блик, малая глубина резкости, реалистичная кожа, снято на 35 мм"},
    {"id": "trend-mini", "cat": "trends", "title": "Миниатюрный мир", "art": "nature", "kind": "t2i", "ratio": "3:2",
     "prompt": "Уютная миниатюрная кофейня внутри старинной чашки, крошечные люди за столиками, тёплый свет, объёмная диорама, тильт-шифт, детализированные материалы, мягкие тени"},
    {"id": "trend-editorial", "cat": "trends", "title": "Журнальная обложка", "art": "portrait", "kind": "t2i", "ratio": "2:3",
     "prompt": "Современная fashion-фотография взрослой модели в архитектурном интерьере, строгий силуэт, яркий акцентный цвет одежды, направленный мягкий свет, журнальная композиция с пустым местом сверху, фотореализм"},
    {"id": "cartoon-robot", "cat": "cartoons", "title": "Маленький робот", "art": "cartoon", "kind": "t2i", "ratio": "1:1",
     "prompt": "Добрый маленький робот с красным шарфом в уютной мастерской, выразительные глаза, округлая 3D-мультипликационная стилистика, тёплый кинематографичный свет, детали из дерева и латуни, мягкие тени"},
    {"id": "cartoon-forest", "cat": "cartoons", "title": "Лесные друзья", "art": "nature", "kind": "t2i", "ratio": "3:2",
     "prompt": "Весёлая 3D-мультипликационная сцена: лисёнок и зайка устраивают пикник под большим дубом, выразительная мимика, солнечные лучи сквозь листья, сочные природные цвета, уютная семейная атмосфера"},
    {"id": "cartoon-sheet", "cat": "cartoons", "title": "Персонаж с трёх сторон", "art": "cartoon", "kind": "t2i", "ratio": "3:2",
     "prompt": "Character design turnaround sheet: добрый изобретатель в жёлтом плаще, вид спереди, сбоку и сзади, полный рост, одинаковые пропорции и одежда, чистый светлый фон, 3D cartoon style, ровный мягкий свет"},
    {"id": "anime-sunset", "cat": "anime", "title": "Закат на крыше", "art": "anime", "kind": "t2i", "ratio": "16:9",
     "prompt": "Аниме-иллюстрация: взрослая героиня стоит на крыше школы после выпускного, ветер развивает волосы, город в лучах заката, чистый lineart, мягкая cel-shading заливка, эмоциональный свет, детальный фон"},
    {"id": "anime-rain", "cat": "anime", "title": "Книжный и дождь", "art": "anime", "kind": "t2i", "ratio": "2:3",
     "prompt": "Уютная аниме-сцена: взрослый герой читает в маленькой книжной лавке, за окном вечерний дождь, тёплые лампы и полки книг, аккуратная 2D-иллюстрация, атмосфера тишины, детальные блики на стекле"},
    {"id": "anime-cyber", "cat": "anime", "title": "Киберпанк-воин", "art": "neon", "kind": "t2i", "ratio": "2:3",
     "prompt": "Solo adult anime cyberpunk warrior in a neon-lit Tokyo alley, dynamic camera angle, glowing particles, dramatic rim lighting, crisp lineart, detailed futuristic clothing, cinematic 2D animation frame"},
    {"id": "solo-window", "cat": "solo", "title": "Портрет у окна", "art": "portrait", "kind": "t2i", "ratio": "2:3",
     "prompt": "Естественный портрет взрослой женщины у большого окна, спокойный взгляд, мягкий рассеянный дневной свет, нейтральный интерьер, реалистичная текстура кожи, объектив 85 мм, малая глубина резкости"},
    {"id": "solo-musician", "cat": "solo", "title": "Музыкант в студии", "art": "portrait", "kind": "t2i", "ratio": "3:2",
     "prompt": "Взрослый музыкант с гитарой в небольшой домашней студии, искренняя улыбка, тёплый практический свет, лёгкий сигаретный дым в луче, документальная фотография, естественные цвета, 50 мм"},
    {"id": "solo-travel", "cat": "solo", "title": "Путешественник в горах", "art": "nature", "kind": "t2i", "ratio": "2:3",
     "prompt": "Взрослый путешественник в красной куртке на горной тропе, вид со спины, туман между вершинами, раннее утро, эпичный масштаб природы, реалистичное фото, сдержанная цветокоррекция"},
    {"id": "photo-product", "cat": "photo", "title": "Предметка: парфюм", "art": "portrait", "kind": "t2i", "ratio": "1:1",
     "prompt": "Премиальная предметная фотография прозрачного флакона парфюма на каменном постаменте, жёсткий солнечный луч и длинная тень, минимализм, реалистичные преломления в стекле, бежевая палитра, студийный свет"},
    {"id": "photo-food", "cat": "photo", "title": "Домашний завтрак", "art": "nature", "kind": "t2i", "ratio": "3:2",
     "prompt": "Аппетитный домашний завтрак у окна: тёплый круассан, ягоды и кофе с паром, льняная скатерть, мягкий утренний свет, естественная фуд-фотография, малая глубина резкости"},
    {"id": "photo-arch", "cat": "photo", "title": "Тихая архитектура", "art": "neon", "kind": "t2i", "ratio": "16:9",
     "prompt": "Минималистичный бетонный музей с водным зеркалом, один человек для масштаба, облачное небо, геометричная композиция, архитектурная фотография без искажения вертикалей, спокойные нейтральные цвета"},
    {"id": "edit-retouch", "cat": "edit", "title": "Чистая ретушь", "art": "portrait", "kind": "edit", "ratio": None,
     "prompt": "Деликатная ретушь только отмеченной области: убери мелкие временные несовершенства и блеск, сохрани поры, родинки, естественный тон и освещение. Не разглаживай кожу в пластик и не меняй черты лица."},
    {"id": "edit-remove", "cat": "edit", "title": "Убрать объект", "art": "nature", "kind": "edit", "ratio": None,
     "prompt": "Удали объект внутри маски и восстанови за ним фон по соседним участкам. Продолжи текстуру, перспективу, тени и освещение без повторяющегося узора. Всё вне маски сохрани попиксельно."},
    {"id": "edit-clothes", "cat": "edit", "title": "Изменить одежду", "art": "portrait", "kind": "edit", "ratio": None,
     "prompt": "Измени одежду только внутри выделения на строгий тёмно-синий пиджак из шерсти. Сохрани складки по позе, освещение, руки, лицо, волосы и фон. Реалистичная фактура ткани, аккуратные края."},
    {"id": "video-hair", "cat": "video", "title": "Ветер и дыхание", "art": "portrait", "kind": "video", "ratio": None,
     "prompt": "Камера неподвижна, человек спокойно дышит и естественно моргает, волосы и одежда слегка движутся от слабого ветра, мягкое равномерное движение без резких жестов"},
    {"id": "video-city", "cat": "video", "title": "Медленный наезд", "art": "neon", "kind": "video", "ratio": None,
     "prompt": "Очень медленный кинематографичный наезд камеры на героя, лёгкое движение световых бликов и частиц в воздухе, персонаж почти неподвижен, плавный темп без дрожи камеры"},
    {"id": "adult-boudoir", "cat": "adult", "title": "🔞 Будуарная фотография", "art": "adult", "kind": "t2i", "ratio": "2:3", "adult": True,
     "prompt": "Художественная будуарная фотография взрослой женщины 28 лет в элегантном шёлковом белье, уверенная поза, мягкий свет из окна, закрытый интерьер спальни, естественное тело и кожа, tasteful, photorealistic, adult woman",
     "negative": "minor, young-looking, child, teen, deformed anatomy, extra fingers, plastic skin, text, watermark"},
    {"id": "adult-artnude", "cat": "adult", "title": "🔞 Обнажённая скульптурная форма", "art": "adult", "kind": "t2i", "ratio": "2:3", "adult": True,
     "prompt": "Художественная обнажённая фигура взрослой модели 30 лет, классическая скульптурная поза, драматичный студийный свет, эстетика fine art, натуральная анатомия и кожа, монохромный фон, adult model, photorealistic",
     "negative": "minor, child, teen, young-looking, bad anatomy, extra limbs, deformed hands, text, watermark"},
    {"id": "adult-anime", "cat": "adult", "title": "🔞 Взрослая аниме-героиня", "art": "adult", "kind": "t2i", "ratio": "2:3", "adult": True,
     "prompt": "adult anime woman, 27 years old, elegant revealing evening outfit, confident pose, luxurious night interior, sensual atmosphere, detailed eyes and hair, clean lineart, mature character design",
     "negative": "minor, loli, child, teen, young-looking, bad anatomy, extra fingers, lowres, text, watermark"},
]
for _item in ITEMS:
    _item.setdefault("negative", "lowres, blurry, bad anatomy, extra fingers, text, watermark")
    _item.setdefault("adult", False)


def listing(cat="", query="", adult=False):
    q = str(query or "").strip().lower()
    items = [x for x in ITEMS if adult or not x["adult"]]
    if cat and cat != "all":
        items = [x for x in items if x["cat"] == cat]
    if q:
        items = [x for x in items if q in (x["title"] + " " + x["prompt"]).lower()]
    cats = [{"id": c, "title": t, "count": sum(1 for x in ITEMS if x["cat"] == c and (adult or not x["adult"]))}
            for c, t in CATEGORIES if adult or c != "adult"]
    return {"ok": True, "items": items, "categories": cats, "total": len(items),
            "preview_note": "Локальные художественные превью показывают стиль карточки. Реальные работы с исходными промптами доступны в Civitai 18+."}


def preview(item_id):
    item = next((x for x in ITEMS if x["id"] == item_id), None)
    if not item:
        return None
    palettes = {"neon": ("#11162d", "#e44e8a", "#55ddee"), "cartoon": ("#ffcf70", "#e87258", "#754c78"),
                "anime": ("#6966b3", "#f4a5bd", "#ffe6c7"), "nature": ("#163c3b", "#63a886", "#f5d98b"),
                "portrait": ("#342c3f", "#c68b84", "#f2d4bd"), "adult": ("#1b111d", "#873b61", "#e0ad98")}
    bg, accent, light = palettes.get(item["art"], palettes["portrait"])
    title = html.escape(item["title"])
    shapes = {
        "neon": '<path d="M0 390L800 270V500H0Z" fill="#0a0c18"/><circle cx="590" cy="190" r="95" fill="%s" opacity=".8"/><path d="M80 80L270 410M690 50L490 420" stroke="%s" stroke-width="14" opacity=".55"/>' % (accent, light),
        "cartoon": '<circle cx="400" cy="235" r="135" fill="%s"/><rect x="280" y="160" width="240" height="190" rx="85" fill="%s"/><circle cx="350" cy="235" r="22" fill="#222"/><circle cx="450" cy="235" r="22" fill="#222"/><path d="M350 290Q400 330 450 290" fill="none" stroke="#222" stroke-width="12" stroke-linecap="round"/>' % (light, accent),
        "anime": '<circle cx="610" cy="125" r="75" fill="%s"/><path d="M0 380Q180 250 350 365T800 320V500H0Z" fill="%s"/><path d="M310 390Q280 180 400 130Q520 180 490 390" fill="%s" opacity=".8"/>' % (light, accent, bg),
        "nature": '<circle cx="620" cy="115" r="70" fill="%s"/><path d="M0 390L220 170L390 390L560 210L800 410V500H0Z" fill="%s"/><path d="M0 430Q400 340 800 440V500H0Z" fill="%s"/>' % (light, accent, bg),
        "portrait": '<ellipse cx="400" cy="245" rx="125" ry="160" fill="%s"/><path d="M275 245Q250 60 400 65Q550 60 525 245L490 180Q400 110 310 180Z" fill="%s"/><path d="M180 500Q210 355 400 355Q590 355 620 500" fill="%s"/>' % (light, bg, accent),
        "adult": '<circle cx="400" cy="225" r="145" fill="none" stroke="%s" stroke-width="3" opacity=".6"/><path d="M260 390Q400 170 540 390" fill="none" stroke="%s" stroke-width="22" stroke-linecap="round" opacity=".65"/><text x="400" y="270" text-anchor="middle" fill="%s" font-size="100" font-family="sans-serif">18+</text>' % (accent, light, light),
    }[item["art"]]
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500" viewBox="0 0 800 500">'
            '<defs><linearGradient id="g" x2="1" y2="1"><stop stop-color="%s"/><stop offset="1" stop-color="#101014"/></linearGradient></defs>'
            '<rect width="800" height="500" fill="url(#g)"/>%s<rect y="425" width="800" height="75" fill="#08080c" opacity=".75"/>'
            '<text x="32" y="474" fill="white" font-size="30" font-family="Segoe UI,Arial,sans-serif">%s</text></svg>'
            % (bg, shapes, title)).encode("utf-8")


def handle_post(h, path, body):
    from . import gensolutions
    if path == "/api/gen/x/ready/export":
        return h._json(gensolutions.package(body))
    if path == "/api/gen/x/ready/import":
        gensolutions.check(isinstance(body, dict))
        clean = gensolutions.package(body.get("parameters"))
        gensolutions.check(clean == body)
        return h._json(clean)


def handle_get(h, path, parsed):
    import urllib.parse
    sub = path[len("/api/gen/x/"):]
    if not sub.startswith("ready/"):
        return None
    act = sub[len("ready/"):]
    if act == "solutions":
        from . import gensolutions
        return h._json(gensolutions.catalog())
    q = urllib.parse.parse_qs(parsed.query)
    one = lambda key, default="": (q.get(key) or [default])[0]
    if act == "list":
        return h._json(listing(one("cat"), one("q"), one("adult") in ("1", "true")))
    if act == "preview":
        data = preview(one("id"))
        return h._send(200, data, "image/svg+xml; charset=utf-8") if data else h._send(404, b"not found")
    return None
