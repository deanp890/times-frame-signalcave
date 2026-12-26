"""Pre-made clock digits so the frame can draw the time itself (never a minute behind). Same font, size, colours and striped
header background as the CHIP's picture. Writes anim/clock_<slot>.raw (10 digits each) and anim/clock_c.raw (the colon), anim/clock.txt."""
import importlib.util, os, sys
from PIL import Image, ImageDraw
sys.argv = ["x"]
spec = importlib.util.spec_from_file_location("sc", "chip/signalcave.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
OUT = "frame/anim"
F = m.font("Orbitron-Regular.ttf", 48); H = 66

def base():
    im = Image.new("RGB", (800, 110), m.BG); dr = ImageDraw.Draw(im)
    for x in range(-200, 800, 58):
        dr.polygon([(x, 0), (x + 28, 0), (x + 108, 108), (x + 80, 108)], fill="#1d1a06")
    return im

d0 = ImageDraw.Draw(base())
x0 = 764 - d0.textlength("00:00", font=F)
# slot x positions (digit, digit, colon, digit, digit)
xs = []; acc = x0
for ch in "00:00":
    xs.append(acc); acc += d0.textlength(ch, font=F)
xs.append(acc)                                   # right edge
print("x0", x0, "edges", xs)

def sprite(ch, i):
    left = int(xs[i]) - (3 if i == 0 else 0); right = int(xs[i + 1]) + (6 if i == 4 else 0)
    im = base(); dr = ImageDraw.Draw(im)
    bb = dr.textbbox((xs[i], 6), ch, font=F); cell = (xs[i] + xs[i + 1]) / 2; dx = cell - (bb[0] + bb[2]) / 2 if ch != ":" else 0   # centre the ink in its cell ("1" is narrow)
    dr.text((xs[i] + dx, 6), ch, font=F, fill=m.WHITE)
    return im.crop((left, 0, right, H)), left

index = []
for slot, i in ((0, 0), (1, 1), (3, 3), (4, 4)):
    blobs = []
    for dgt in "0123456789":
        sp, left = sprite(dgt, i); blobs.append(sp.convert("RGBA").tobytes("raw", "BGRA")); w = sp.size[0]
    open(os.path.join(OUT, "clock_%d.raw" % slot), "wb").write(b"".join(blobs)); index.append("S %d %d %d %d" % (slot, left, w, H))
sp, left = sprite(":", 2)
open(os.path.join(OUT, "clock_c.raw"), "wb").write(sp.convert("RGBA").tobytes("raw", "BGRA")); index.append("C %d %d %d" % (left, sp.size[0], H))
open(os.path.join(OUT, "clock.txt"), "w", newline="\n").write("\n".join(index) + "\n"); print("\n".join(index))
# preview of "23:29"
pv = base(); prev = ImageDraw.Draw(pv); prev.text((xs[0], 6), "23:29", font=F, fill=m.WHITE); pv.crop((560, 0, 800, 70)).save(os.path.join(OUT, "clock_preview.png"))
