"""Remove a connected flat background while retaining enclosed highlights."""
from pathlib import Path
from tempfile import TemporaryDirectory


def isolate(store, source):
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageStat

    with Image.open(store.asset(source)) as im:
        if "A" in im.getbands() and im.getchannel("A").getextrema()[0] == 0:
            return source, ""
        rgb = im.convert("RGB")
    w, h = rgb.size
    if w*h > 6500000:
        return source, "Слишком большое изображение для отделения фигуры"
    border = Image.new("RGB", (w, 2))
    border.paste(rgb.crop((0, 0, w, 1)))
    border.paste(rgb.crop((0, h-1, w, h)), (0, 1))
    color = tuple(ImageStat.Stat(border).median)
    dist = ImageChops.difference(rgb, Image.new("RGB", rgb.size, color))
    r, g, b = dist.split()
    far = ImageChops.lighter(r, ImageChops.lighter(g, b))
    mask = far.point(lambda v: 255 if v > 44 else 0)
    outer = ImageOps.expand(mask, border=1, fill=0)
    ImageDraw.floodfill(outer, (0, 0), 128)
    alpha = outer.crop((1, 1, w+1, h+1)).point(lambda v: 0 if v == 128 else 255)
    fraction = alpha.histogram()[255] / (w*h)
    if not .035 < fraction < .94:
        return source, "Не удалось отделить фигуру. Сохранён оригинал, выбери другую версию или импортируй PNG"
    rgb.putalpha(alpha.filter(ImageFilter.GaussianBlur(.65)))
    with TemporaryDirectory() as folder:
        path = Path(folder) / "figure.png"
        rgb.save(path)
        return store.keep(path), ""
