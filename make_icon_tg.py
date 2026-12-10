# -*- coding: utf-8 -*-
"""Иконка Clone Code Telegram = та же вспышка, что у Clone Code, только в цветах Telegram."""
import math, os
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))   # иконки пишутся рядом со скриптом

S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

CREAM = (240, 238, 230, 255)
TG_BLUE = (42, 171, 238, 255)        # #2AABEE — синий Telegram
TG_BLUE_DARK = (34, 158, 217, 255)   # #229ED9

d.rounded_rectangle([8, 8, S - 8, S - 8], radius=110, fill=CREAM)

cx, cy = S / 2, S / 2
rays = 12
for i in range(rays):
    ang = 2 * math.pi * i / rays - math.pi / 2
    long_ray = (i % 2 == 0)
    r_out = 178 if long_ray else 132
    r_in = 34
    half_w_out = math.radians(4.2)
    half_w_in = math.radians(9.5)
    pts = []
    for sign in (-1, 1):
        a_out = ang + sign * half_w_out
        pts.append((cx + r_out * math.cos(a_out), cy + r_out * math.sin(a_out)))
    for sign in (1, -1):
        a_in = ang + sign * half_w_in
        pts.append((cx + r_in * math.cos(a_in), cy + r_in * math.sin(a_in)))
    d.polygon(pts, fill=TG_BLUE)

d.ellipse([cx - 30, cy - 30, cx + 30, cy + 30], fill=TG_BLUE_DARK)

img.save(os.path.join(HERE, "icon_tg.png"))
img.save(os.path.join(HERE, "icon_tg.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("OK", os.path.getsize(os.path.join(HERE, "icon_tg.ico")))
