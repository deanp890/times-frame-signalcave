"""The small settings menu our program draws on the frame (opened by pressing the top knob). Pre-made panels (one per highlighted row,
plus two 'are you sure' versions) and white digits for the values; the program draws the bars itself. Writes anim/menu_<n>.raw, anim/menu_digits.raw, anim/menu.txt
and a preview PNG of each panel."""
import importlib.util, os, sys
from PIL import Image, ImageDraw, ImageFont
sys.argv = ["x"]
spec = importlib.util.spec_from_file_location("sc", "chip/signalcave.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
OUT = "frame/anim"; FD = "chip/fonts"
OR = lambda s: ImageFont.truetype(os.path.join(FD, "Orbitron-SemiBold.ttf"), s)
RJ = lambda s: ImageFont.truetype(os.path.join(FD, "Rajdhani-SemiBold.ttf"), s)
W, H, X0, Y0 = 640, 460, 80, 540
PANEL, YEL, DIM, WHITE, RED, ROWSEL, TRACK = "#0e131d", "#ffc400", "#8d97ab", "#ffffff", "#ff5a4d", "#1a2231", "#232a36"
ROW0, ROWH, ROWSTEP = 66, 52, 58
LABELS = ["SCREEN BRIGHTNESS", "SIDE LIGHT", "SOUND VOLUME", "RESTART DASHBOARD", "RESTART FRAME", "CLOSE"]
TRACK_X, TRACK_W, TRACK_H = 330, 200, 14
DIG_W, DIG_H = 18, 28

EDITBG = "#3a3006"
def panel(sel, mode="browse"):
    im = Image.new("RGB", (W, H), PANEL); d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W - 1, H - 1], outline=YEL, width=3)
    d.text((26, 14), "SETTINGS", font=OR(26), fill=YEL)
    for i, lab in enumerate(LABELS):
        y = ROW0 + i * ROWSTEP; on = (i == sel); ed = on and mode == "edit"
        if on:
            d.rectangle([14, y, W - 15, y + ROWH], fill=EDITBG if ed else ROWSEL); d.rectangle([14, y, 20, y + ROWH], fill=YEL)
            if ed: d.rectangle([14, y, W - 15, y + ROWH], outline=YEL, width=3)
        col = YEL if on else WHITE
        if i >= 3:
            if on and mode == "confirm": d.text((34, y + 11), "SURE? PRESS TOP KNOB AGAIN", font=RJ(27), fill=RED)
            else:
                d.text((34, y + 11), lab, font=RJ(27), fill=col)
                if on and i < 5: d.text((W - 34, y + 15), "PRESS TO RESTART", font=RJ(18), fill=DIM, anchor="ra")
                if on and i == 5: d.text((W - 34, y + 15), "PRESS TO CLOSE", font=RJ(18), fill=DIM, anchor="ra")
        else:
            d.text((34, y + 11), lab if not ed else lab + "  -  CHANGING", font=RJ(27), fill=WHITE if ed else col)
            d.rectangle([TRACK_X, y + 19, TRACK_X + TRACK_W, y + 19 + TRACK_H], fill=TRACK)
            if ed:
                d.polygon([(TRACK_X - 16, y + 26), (TRACK_X - 6, y + 18), (TRACK_X - 6, y + 34)], fill=YEL); d.polygon([(TRACK_X + TRACK_W + 16, y + 26), (TRACK_X + TRACK_W + 6, y + 18), (TRACK_X + TRACK_W + 6, y + 34)], fill=YEL)
    hint = {"browse": "TURN TOP KNOB TO MOVE   -   PRESS TO SELECT", "edit": "TURN TOP KNOB TO CHANGE   -   PRESS TO GO BACK", "confirm": "PRESS TOP KNOB TO CONFIRM   -   TURN TO CANCEL"}[mode]
    d.text((26, H - 34), hint, font=RJ(17), fill=DIM)
    return im

variants = [(i, "browse") for i in range(6)] + [(i, "edit") for i in range(3)] + [(3, "confirm"), (4, "confirm")]
for n, (s, c) in enumerate(variants):
    im = panel(s, c); open(os.path.join(OUT, "menu_%d.raw" % n), "wb").write(im.convert("RGBA").tobytes("raw", "BGRA"))
    im.save(os.path.join(OUT, "menu_preview_%d.png" % n))# digits on the panel colour
dg = []
for bg in (PANEL, ROWSEL, EDITBG):                      # two sets: normal rows, and the highlighted row
    for ch in "0123456789":
        im = Image.new("RGB", (DIG_W, DIG_H), bg); d = ImageDraw.Draw(im)
        bb = d.textbbox((0, 0), ch, font=OR(24)); d.text(((DIG_W - (bb[2] - bb[0])) / 2 - bb[0], (DIG_H - (bb[3] - bb[1])) / 2 - bb[1]), ch, font=OR(24), fill=WHITE)
        dg.append(im.convert("RGBA").tobytes("raw", "BGRA"))
    pct = Image.new("RGB", (DIG_W, DIG_H), bg); ImageDraw.Draw(pct).text((0, 3), "%", font=OR(20), fill=DIM); dg.append(pct.convert("RGBA").tobytes("raw", "BGRA"))
open(os.path.join(OUT, "menu_digits.raw"), "wb").write(b"".join(dg))
open(os.path.join(OUT, "menu.txt"), "w", newline="\n").write("%d %d %d %d %d\n%d %d %d %d %d %d %d\n" % (W, H, X0, Y0, len(variants), ROW0, ROWSTEP, TRACK_X, TRACK_W, TRACK_H, DIG_W, DIG_H))
print("ok", len(variants), "panels")
