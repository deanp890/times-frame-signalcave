"""Turns the dashboard's animated GIFs into raw screen pieces (BGRA, frames end to end) for the frame's own program.
Writes frame-own/anim/<name>.raw and anim/index.txt: name w h frames delay_ms x y"""
import os, sys
from PIL import Image, ImageSequence

A = "assets"
OUT = "frame/anim"
os.makedirs(OUT, exist_ok=True)
RX, RY, RSC = 66, 626, 2.25
POS = {"mybot_head": (int(RX + 8 * RSC), RY), "radar4_idle": (232, 178), "radar4_wave": (232, 178)}
for g in "bcl": POS["mybot_glow_" + g] = (int(RX + 14 * RSC), int(RY + 88 * RSC))
for s in ("online", "delayed", "offline"):
    POS["status_%s_l" % s] = (60, 162); POS["status_%s_r" % s] = (540, 162)
idx = []
for name, (x, y) in POS.items():
    im = Image.open(os.path.join(A, name + ".gif")); w, h = im.size; frames = []; delay = im.info.get("duration", 100)
    for f in ImageSequence.Iterator(im):
        frames.append(f.convert("RGBA").tobytes("raw", "BGRA"))
    open(os.path.join(OUT, name + ".raw"), "wb").write(b"".join(frames))
    idx.append("%s %d %d %d %d %d %d" % (name, w, h, len(frames), delay, x, y))
    print(idx[-1])
open(os.path.join(OUT, "index.txt"), "w", newline="\n").write("\n".join(idx) + "\n")
print("total MB", sum(os.path.getsize(os.path.join(OUT, f)) for f in os.listdir(OUT)) / 1e6)
