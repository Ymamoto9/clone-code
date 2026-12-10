# -*- coding: utf-8 -*-
"""Иконка Clone Code Telegram: одна жирная синяя клякса на кремовом квадрате."""
import math, os, random
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))   # иконки пишутся рядом со скриптом

S = 512
random.seed(3)

CREAM = (240, 238, 230, 255)
TG_BLUE = (42, 171, 238, 255)        # #2AABEE
TG_BLUE_DARK = (34, 158, 217, 255)   # #229ED9

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([8, 8, S - 8, S - 8], radius=110, fill=CREAM)

cx, cy = S * 0.5, S * 0.5
base = 168
harm = [(2, 0.22, 1.1), (3, 0.16, 2.6), (5, 0.07, 0.7)]
N = 240
pts = []
for i in range(N):
    th = 2 * math.pi * i / N
    r = base * (1 + sum(a * math.sin(k * th + p) for k, a, p in harm))
    pts.append((cx + r * math.cos(th), cy + r * math.sin(th)))

mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).polygon(pts, fill=255)
mask = mask.filter(ImageFilter.GaussianBlur(1.5))

grad = Image.new("RGBA", (S, S), (0, 0, 0, 0))
gd = ImageDraw.Draw(grad)
for y in range(S):
    t = min(max((y - (cy - base)) / (2 * base), 0), 1)
    c = tuple(int(TG_BLUE[i] + (TG_BLUE_DARK[i] - TG_BLUE[i]) * t) for i in range(3)) + (255,)
    gd.line([(0, y), (S, y)], fill=c)
img.paste(grad, (0, 0), mask)

hl = Image.new("L", (S, S), 0)
ImageDraw.Draw(hl).ellipse([cx - 110, cy - 120, cx + 20, cy - 30], fill=90)
hl = hl.filter(ImageFilter.GaussianBlur(22))
img.paste(Image.new("RGBA", (S, S), (255, 255, 255, 255)), (0, 0),
          Image.composite(hl, Image.new("L", (S, S), 0), mask))

img.save(os.path.join(HERE, "icon_tg.png"))
img.save(os.path.join(HERE, "icon_tg.ico"), sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
print("OK", os.path.getsize(os.path.join(HERE, "icon_tg.ico")))
