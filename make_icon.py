"""Build the Clone Code double C mark and Windows icon at native sizes."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent


def mark():
    size = 1024
    icon = Image.new("RGBA", (size, size))
    pen = ImageDraw.Draw(icon)
    pen.rounded_rectangle((24, 24, 1000, 1000), 242, "#201c49")
    mask = icon.getchannel("A")
    for y in range(size):
        t = y / size
        pen.line((0, y, size, y), fill=(int(134-57*t), int(115-63*t), int(255-53*t)))
    icon.putalpha(mask)
    for x, color in [(397, "#9ef6eb"), (127, "#ffffff")]:
        points = [(x+503, 326), (x+270, 192), (x, 348), (x, 676),
                  (x+270, 832), (x+503, 698), (x+503, 547),
                  (x+270, 681), (x+131, 601), (x+131, 423),
                  (x+270, 343), (x+503, 477)]
        pen.polygon(points, fill=color)
    return icon


if __name__ == "__main__":
    image = mark()
    image.resize((512, 512), Image.Resampling.LANCZOS).save(ROOT / "icon.png")
    image.save(ROOT / "icon.ico", sizes=[(i, i) for i in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)])
    image.resize((192, 192), Image.Resampling.LANCZOS).save(ROOT / "web/vendor/clone.png")
