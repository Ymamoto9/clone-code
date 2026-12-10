# -*- coding: utf-8 -*-
"""Иконка Clone Code: коралловая вспышка-звезда (стиль Claude) на кремовом скруглённом квадрате."""
import math, os
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))   # иконки пишутся рядом со скриптом

S = 512  # рендер в большом размере, потом ужмём в ico
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

CREAM = (240, 238, 230, 255)      # фон как у Claude
CORAL = (215, 119, 87, 255)       # фирменный коралл Claude
CORAL_DARK = (191, 100, 70, 255)

# скруглённый квадрат
d.rounded_rectangle([8, 8, S - 8, S - 8], radius=110, fill=CREAM)

# вспышка: лучи-клинья из центра, длина чередуется (как у Claude — неровная звезда)
cx, cy = S / 2, S / 2
rays = 12
for i in range(rays):
    ang = 2 * math.pi * i / rays - math.pi / 2
    long_ray = (i % 2 == 0)
    r_out = 178 if long_ray else 132
    r_in = 34
    half_w_out = math.radians(4.2)   # ширина луча у внешнего края
    half_w_in = math.radians(9.5)    # шире у центра
    pts = []
    for sign in (-1, 1):
        a_out = ang + sign * half_w_out
        pts.append((cx + r_out * math.cos(a_out), cy + r_out * math.sin(a_out)))
    for sign in (1, -1):
        a_in = ang + sign * half_w_in
        pts.append((cx + r_in * math.cos(a_in), cy + r_in * math.sin(a_in)))
    d.polygon(pts, fill=CORAL)

# лёгкая внутренняя точка-ядро
d.ellipse([cx - 30, cy - 30, cx + 30, cy + 30], fill=CORAL_DARK)

out_png = os.path.join(HERE, "icon.png")
img.save(out_png)

# ICO с несколькими размерами
img.save(os.path.join(HERE, "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("OK", out_png, os.path.getsize(os.path.join(HERE, "icon.ico")))
