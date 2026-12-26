"""Plain-words banners our program draws over the picture: CHIP offline. BGRA raw, 800 wide."""
from PIL import Image, ImageDraw, ImageFont
F = "chip/fonts/Orbitron-SemiBold.ttf"
OUT = "frame/anim"
def banner(name, text, col, bg="#2a0b0b", h=64):
    im = Image.new("RGB", (800, h), bg); d = ImageDraw.Draw(im); f = ImageFont.truetype(F, 26)
    d.rectangle([0, 0, 799, 3], fill=col); w = d.textlength(text, font=f); d.text((400 - w / 2, h / 2 - 12), text, font=f, fill=col)
    open(OUT + "\\" + name + ".raw", "wb").write(im.convert("RGBA").tobytes("raw", "BGRA")); im.save(OUT + "\\" + name + ".png")
banner("chipoff", "CHIP OFFLINE - NO NEW DATA", "#ff5a4d")
print("ok")
