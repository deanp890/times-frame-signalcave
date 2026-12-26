#!/usr/bin/env python3
"""Signal Cave dashboard for the Divoom Times Frame -- light version for the CHIP.

UNTESTED DRAFT. Needs: python3, python3-pil (Pillow). Fonts in ./fonts (Orbitron-*.ttf, Rajdhani-*.ttf).
Every minute it: gathers data -> draws one 800x1280 JPEG -> serves it on :8099 -> tells the frame
to show it (Device/EnterCustomControlMode). The frame re-fetches the picture from this CHIP.
The animated robot / radio-wave files must already be on the frame at /userdata (pushed once from the PC).
After a power cut the frame comes back on its stock screen; the next minute's send restores this one.
"""
import io, json, os, socket, sys, threading, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont

FRAME = os.environ.get("SC_FRAME_IP", "192.168.0.10")          # the Times Frame (local API on :9000)
SELF_IP = os.environ.get("SC_SELF_IP", "192.168.0.11")        # this computer (what the frame fetches the picture from)
BOT = "http://127.0.0.1:8080"          # the bot dashboard, read locally (no login needed for these)
RELAY_KEY = os.environ.get("SC_RELAY_KEY", "")            # public key of the MeshCore repeater to watch (shown by your mesh analyzer)
ANALYZER = os.environ.get("SC_ANALYZER", "https://analyzer.example.org")      # a MeshCore analyzer site with the same /api/nodes and /api/channels endpoints
CHANNELS = tuple(os.environ.get("SC_CHANNELS", "Public").split(","))
LAT, LON, CITY = os.environ.get("SC_LAT", "40.71"), os.environ.get("SC_LON", "-74.01"), os.environ.get("SC_CITY", "YOUR CITY")
NEWS = {"local": os.environ.get("SC_NEWS_LOCAL", ""), "world": os.environ.get("SC_NEWS_WORLD", "")}     # two RSS feed URLs
RELAY_LABEL, BOT_LABEL = os.environ.get("SC_RELAY_LABEL", "MY RELAY"), os.environ.get("SC_BOT_LABEL", "MY BOT")
INTERVAL = 60
PORT = 8099
import os
FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts") + os.sep
YEL, DIM, WHITE, PANEL, BG = "#f5c400", "#9a9a9a", "#ffffff", "#161616", "#0a0a0a"
GREEN, RED, BLUE, ORANGE, AMBER = "#34c759", "#ff453a", "#4aa8ff", "#ff9f1c", "#ffb020"
try:
    CENTRAL = ZoneInfo(os.environ.get("SC_TZ", "UTC"))
except Exception:                       # no tz database (e.g. embeddable Python on Windows): UTC
    from datetime import timedelta
    CENTRAL = timezone.utc
# ---- password-free layout tweaks: plain numbers only, never code -------------------------------------------
LAYOUT_URL = os.environ.get("SC_LAYOUT_URL", "")        # optional: a tiny JSON file of layout numbers served from your PC while tweaking
LAYOUT_CHECK = 300                                      # look at most every 5 minutes, 2 s timeout
STATE = "/var/lib/signalcave"                           # last good layout is kept here (survives reboots)
LAY = {"mybot_x": 420, "mybot_y": 398, "relay_x": 490, "relay_y": 150, "chat_x": 640, "chat_y": 578, "batt_x": 346, "batt_y": 428}
LIMITS = {"mybot_x": (0, 690), "mybot_y": (0, 1144), "relay_x": (0, 540), "relay_y": (0, 1140),
          "chat_x": (0, 680), "chat_y": (0, 1210), "batt_x": (0, 740), "batt_y": (0, 1150)}
_lay_next = [0.0]


def lay_valid(obj):
    """Only the known names, whole numbers inside the limits. Anything else and the whole file is ignored."""
    if not isinstance(obj, dict) or not obj or len(obj) > len(LIMITS): return None
    out = {}
    for k, v in obj.items():
        if k not in LIMITS or isinstance(v, bool) or not isinstance(v, int): return None
        if not LIMITS[k][0] <= v <= LIMITS[k][1]: return None
        out[k] = v
    return out


def lay_load_saved():
    try:
        with open(os.path.join(STATE, "layout.json")) as fh:
            ok = lay_valid(json.loads(fh.read(4096)))
        if ok: LAY.update(ok); print("layout from saved copy:", ok, flush=True)
    except Exception:
        pass


def lay_refresh():
    if time.time() < _lay_next[0]: return
    _lay_next[0] = time.time() + LAYOUT_CHECK
    try:
        with urllib.request.urlopen(urllib.request.Request(LAYOUT_URL, headers=UA), timeout=2) as r:
            raw = r.read(2049)
        if len(raw) > 2048: raise ValueError("file too big")
        ok = lay_valid(json.loads(raw.decode("utf-8")))
        if not ok: raise ValueError("layout file refused (unknown name or number out of range)")
        if any(LAY[k] != v for k, v in ok.items()):
            LAY.update(ok); print("layout changed:", ok, flush=True)
            try:
                tmp = os.path.join(STATE, "layout.json.new")
                with open(tmp, "w") as fh: json.dump(LAY, fh)
                os.replace(tmp, os.path.join(STATE, "layout.json"))
            except Exception as e:
                print("could not save layout:", e, flush=True)
    except Exception as e:
        if "refused" in str(e) or "too big" in str(e): print("layout:", e, flush=True)   # PC simply off = silent
latest = {"jpg": b""}
cycle = [0]                             # counts updates, so the headlines can rotate
top_prev = []                          # last good "most used commands" list
prev = {}                               # last good figures, kept when a fetch fails


def font(name, size):
    try:
        return ImageFont.truetype(FONTS + name, size)
    except OSError:
        return ImageFont.load_default()


def clean(s):                           # the fonts have no emoji; drop them instead of drawing boxes
    return "".join(ch for ch in s if ord(ch) < 0x2000 or 0x2010 <= ord(ch) <= 0x206F).strip()


UA = {"User-Agent": "signalcave-dashboard/1.0", "Accept": "application/json, text/xml, */*"}


def note(e):                            # failures go to the journal so they can be diagnosed
    import traceback; tb = traceback.extract_tb(e.__traceback__)
    print("fetch problem (line %s): %s: %s" % (tb[-1].lineno if tb else "?", type(e).__name__, e), flush=True)


def fetch(url, timeout=15):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout)


def get(url, timeout=15):
    with fetch(url, timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def ago(s):
    s = int(s)
    if s < 90: return "just now"
    if s < 3600: return f"{s // 60} min ago"
    if s < 86400: return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


def data():
    global top_prev
    d = {"top": top_prev, "botok": False, "botstate": "NO DATA", "cmds": "--", "cmdusers": "--", "batt": None, "battstate": "", "nodes": "--", "heard": [], "chat": [], "chatnew": False,
         "relstate": "NO DATA", "relcol": RED, "relseen": "--", "rel1h": "--", "rel24": "--", "relrecent": False,
         "rptname": "--", "rptmi": "--", "rptago": "", "local": "", "world": "",
         "fc": [], "temp": "--", "hi": "--", "lo": "--", "wind": "--", "wx": "", "botseen": "--", "botage": None, "relage": None, "lastcmd": "--", "lastago": "", "daily": False}
    now_utc = datetime.now(timezone.utc); cycle[0] += 1
    try:
        b = get(BOT + "/api/banner-status", 8)
        d["botok"] = bool(b.get("bot_running") and b.get("radio_connected")); d["botstate"] = "ONLINE" if d["botok"] else "DOWN"
        if b.get("bot_last_seen"): d["botage"] = max(0, time.time() - float(b["bot_last_seen"])); d["botseen"] = ago(d["botage"])
        d["cmds"] = get(BOT + "/api/dashboard/summary", 20)["bot"]["commands_24h"]
    except Exception as e: note(e)
    try:
        tc = [(x["command"], int(x["count"])) for x in get(BOT + "/api/stats", 20)["top_commands"] if x["command"] not in ("menufallback", "advert")][:4]
        if tc: top_prev = d["top"] = tc
    except Exception as e: note(e)
    try:
        h = json.load(open("/run/bot-stats/health.json"))      # written by the bot thread's health recorder
        if time.time() - os.path.getmtime("/run/bot-stats/health.json") < 300:
            d["batt"] = h.get("batt"); d["battstate"] = {"Charging": "charging", "Discharging": "on battery", "Full": "full"}.get(h.get("state"), "")
            if d["batt"] is not None: batt_last.update(v=d["batt"], st=d["battstate"], ts=time.time())
    except Exception as e: note(e)
    if d["batt"] is None and batt_last["v"] is not None and time.time() - batt_last["ts"] < 6 * 3600:
        d["batt"], d["battstate"], d["batt_old"] = batt_last["v"], batt_last["st"], True        # the reading is late: keep the last known value, marked old
    try:
        p = "/run/bot-stats/count"
        if time.time() - os.path.getmtime(p) < 300: d["cmdusers"] = int(open(p).read())
    except Exception as e: note(e)
    try:                                # per-day totals and the last command, written by the counter service once it is upgraded
        p = "/run/bot-stats/commands"
        if time.time() - os.path.getmtime(p) < 300: d["cmds"] = int(open(p).read()); d["daily"] = True
    except Exception: pass
    try:
        lc = json.load(open("/run/bot-stats/last"))
        if lc.get("cmd"): d["lastcmd"] = clean(str(lc["cmd"]))[:16]; d["lastago"] = ago(max(0, time.time() - float(lc["ts"])))
    except Exception: pass
    try:
        c = get(BOT + "/api/contacts", 30)["tracking_data"]
        now_c = datetime.now(CENTRAL).replace(tzinfo=None)   # last_seen is Central time, no zone marked
        rows = []
        for x in c:
            if x.get("last_seen"):
                rows.append((datetime.fromisoformat(x["last_seen"][:19]), x))
        d["nodes"] = sum(1 for t, _ in rows if (now_c - t).total_seconds() < 86400)
        rows.sort(key=lambda r: r[0], reverse=True)
        d["heard"] = [(x.get("username", "?")[:24], ago((now_c - t).total_seconds())) for t, x in rows[:5]]
        for t, x in rows:
            if x.get("role") == "repeater":
                d["rptname"] = x.get("username", "?")[:22]; d["rptmi"] = round(float(x.get("distance") or 0) * 0.621)
                d["rptago"] = ago((now_c - t).total_seconds()); break
    except Exception as e: note(e)
    try:
        n = get(ANALYZER + "/api/nodes/" + RELAY_KEY)["node"]
        age = (now_utc - datetime.fromisoformat(n["last_heard"].replace("Z", "+00:00"))).total_seconds()
        d["relstate"], d["relcol"] = ("ONLINE", GREEN) if age < 3600 else ("QUIET", AMBER) if age < 21600 else ("NOT HEARD", RED)
        d["relage"] = age; d["relseen"] = ago(age); d["rel1h"] = n.get("relay_count_1h", "--"); d["rel24"] = n.get("relay_count_24h", "--")
        lr = (now_utc - datetime.fromisoformat(n["last_relayed"].replace("Z", "+00:00"))).total_seconds()
        d["relrecent"] = lr < INTERVAL + 60
    except Exception as e: note(e)
    try:
        msgs = []
        for ch in CHANNELS:
            for m in get(ANALYZER + "/api/channels/" + urllib.parse.quote(ch) + "/messages?limit=6")["messages"]:
                t = datetime.fromisoformat(m["timestamp"].replace("Z", "+00:00"))
                msgs.append((t, clean(m["sender"]), clean(m["text"])[:90], ch))
        msgs.sort(key=lambda m: m[0], reverse=True)
        seen, uniq = set(), []
        for m in msgs:
            if (m[1], m[2]) not in seen: seen.add((m[1], m[2])); uniq.append(m)
        msgs = uniq
        d["chat"] = [(s, tx, ch, ago((now_utc - t).total_seconds())) for t, s, tx, ch in msgs[:3]]
        d["chatnew"] = bool(msgs) and (now_utc - msgs[0][0]).total_seconds() < INTERVAL + 60   # a message the last update did not have
    except Exception as e: note(e)
    try:
        w = get("https://api.open-meteo.com/v1/forecast?latitude=" + LAT + "&longitude=" + LON + "&current=temperature_2m,weather_code,wind_speed_10m&daily=temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=auto&forecast_days=4")
        d["temp"] = round(w["current"]["temperature_2m"]); d["wind"] = round(w["current"]["wind_speed_10m"])
        d["hi"] = round(w["daily"]["temperature_2m_max"][0]); d["lo"] = round(w["daily"]["temperature_2m_min"][0])
        dd = w["daily"]
        d["fc"] = [(datetime.fromisoformat(dd["time"][i]).strftime("%a").upper(), round(dd["temperature_2m_max"][i]), round(dd["temperature_2m_min"][i]), dd["weather_code"][i], dd["precipitation_probability_max"][i] or 0) for i in (1, 2, 3)]
        d["wx"] = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 61: "Rain", 63: "Rain", 65: "Heavy rain", 80: "Showers", 95: "Thunderstorms"}.get(w["current"]["weather_code"], "")
    except Exception as e: note(e)
    now_s = time.time()
    for key, fields in (("rel", ("relstate", "relcol", "relseen", "rel1h", "rel24", "relrecent")), ("chat", ("chat", "chatnew")), ("wx", ("temp", "hi", "lo", "wind", "wx", "fc"))):
        good = d["relstate"] != "NO DATA" if key == "rel" else bool(d["chat"]) if key == "chat" else d["temp"] != "--"
        if good: prev[key] = ({f: d[f] for f in fields}, now_s)
        elif key in prev:
            d.update(prev[key][0]); d["stale_" + key] = int((now_s - prev[key][1]) / 60)
            if key == "chat": d["chatnew"] = False
    import re
    news, bycat = [], {}
    for k in ("local", "world"):
        try:
            x = fetch(NEWS[k], 10).read().decode("utf-8")
            items = []                      # the feed is not in date order: take the newest few and rotate through them
            for it in re.findall(r"<item>(.*?)</item>", x, re.S):
                tm = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", it, re.S); pd = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
                try: when = parsedate_to_datetime(pd.group(1).strip()).timestamp()
                except Exception: when = 0
                if tm and clean(tm.group(1)): items.append((when, clean(tm.group(1))))
            items.sort(reverse=True); items = items[:5]; bycat[k] = [(w, t, k) for w, t in items[:3]]
            pick = items[cycle[0] % len(items)] if items else (0, "")
            d[k] = pick[1]; d[k + "_ts"] = pick[0]
        except Exception as e: note(e)
    a_, b_ = bycat.get("local", []), bycat.get("world", [])           # local and world take turns, each newest first: (time, title, "local"|"world")
    d["news"] = [x for pair in zip(a_, b_) for x in pair] + a_[len(b_):] + b_[len(a_):]
    cat = [x for x in news]
    return d


def wrap(draw, text, fnt, width, lines):
    words, out, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=fnt) <= width: cur = t
        else: out.append(cur); cur = w
    out.append(cur)
    if len(out) > lines: out = out[:lines]; out[-1] = out[-1][:-1] + "…"
    return out


def card(dr, y, h, col, label):
    x, w, c = 30, 740, 30
    dr.polygon([(x + c, y), (x + w, y), (x + w, y + h - c), (x + w - c, y + h), (x, y + h), (x, y + c)], fill=PANEL)
    dr.rectangle([x, y + c, x + 6, y + h], fill=col)
    dr.text((x + 34, y + 14), label, font=font("Orbitron-SemiBold.ttf", 20), fill=col)

def icon(dr, x, y, code):
    """Small weather symbol, ~34 px wide, drawn from shapes (the fonts have no emoji)."""
    grey, sun = "#9aa5b1", "#ffd23f"
    def cloud(cx, cy, col):
        dr.ellipse([cx - 14, cy - 4, cx - 2, cy + 8], fill=col); dr.ellipse([cx - 8, cy - 11, cx + 8, cy + 5], fill=col)
        dr.ellipse([cx + 2, cy - 5, cx + 16, cy + 8], fill=col); dr.rectangle([cx - 8, cy, cx + 10, cy + 8], fill=col)
    cx, cy = x + 17, y + 15
    if code in (0, 1):
        dr.ellipse([cx - 8, cy - 8, cx + 8, cy + 8], fill=sun)
        for a in range(8):
            import math; dx, dy = math.cos(a * math.pi / 4), math.sin(a * math.pi / 4)
            dr.line([cx + dx * 12, cy + dy * 12, cx + dx * 16, cy + dy * 16], fill=sun, width=2)
    elif code == 2:
        dr.ellipse([cx - 14, cy - 14, cx, cy], fill=sun); cloud(cx + 2, cy + 3, grey)
    elif code in (3, 45, 48):
        cloud(cx, cy, grey)
    elif code >= 95:
        cloud(cx, cy - 3, "#6b7280"); dr.polygon([(cx + 1, cy + 4), (cx - 5, cy + 13), (cx, cy + 12), (cx - 3, cy + 20), (cx + 6, cy + 9), (cx + 1, cy + 9)], fill=sun)
    else:
        cloud(cx, cy - 3, grey)
        for k in (-8, 0, 8): dr.line([cx + k, cy + 8, cx + k - 3, cy + 15], fill=BLUE, width=2)

def battery(dr, x, y, pct, charging):
    """Vertical battery left of the robot: filled to its level, % inside, small bolt while charging."""
    pct = max(0, min(100, pct)); col = GREEN if pct >= 30 else AMBER if pct >= 15 else RED
    w, h = 56, 96
    dr.rectangle([x + 18, y, x + w - 18, y + 7], fill="#6b7280")                      # terminal
    dr.rounded_rectangle([x, y + 7, x + w, y + 7 + h], radius=8, outline="#6b7280", width=3, fill="#0f0f0f")
    top = y + 7 + 5 + int((h - 10) * (100 - pct) / 100)
    if pct > 0: dr.rounded_rectangle([x + 5, top, x + w - 5, y + 7 + h - 5], radius=4, fill=col)
    f = font("Rajdhani-SemiBold.ttf", 24 if pct < 100 else 21); t = f"{pct}%"
    dr.text((x + w / 2, y + 7 + h * 0.62), t, font=f, fill=WHITE, anchor="mm", stroke_width=2, stroke_fill="#000000")
    if charging:
        bx, by = x + w / 2, y + 7 + h * 0.27
        dr.polygon([(bx + 3, by - 13), (bx - 8, by + 2), (bx - 1, by + 2), (bx - 4, by + 14), (bx + 8, by - 3), (bx + 1, by - 3)], fill=YEL, outline="#000000")

def render_classic(d):
    im = Image.new("RGB", (800, 1280), BG); dr = ImageDraw.Draw(im)
    orb, orbl = font("Orbitron-SemiBold.ttf", 38), font("Orbitron-Regular.ttf", 48)
    raj, rajs = font("Rajdhani-SemiBold.ttf", 30), font("Rajdhani-SemiBold.ttf", 26)
    for x in range(-200, 800, 58):
        dr.polygon([(x, 0), (x + 28, 0), (x + 108, 108), (x + 80, 108)], fill="#1d1a06")
    dr.rectangle([0, 102, 800, 108], fill=YEL)
    dr.text((36, 22), "SIGNAL CAVE", font=orb, fill=YEL); dr.text((38, 70), "DASHBOARD", font=font("Rajdhani-SemiBold.ttf", 22), fill=DIM)
    now = datetime.now(CENTRAL); hhmm = now.strftime("%H:%M")
    dr.text((764 - dr.textlength(hhmm, font=orbl), 6), hhmm, font=orbl, fill=WHITE)
    dt = now.strftime("%a %d %b"); dr.text((764 - dr.textlength(dt, font=rajs), 68), dt, font=rajs, fill=YEL)
    big = font("Orbitron-SemiBold.ttf", 52)
    card(dr, 124, 220, d["relcol"], RELAY_LABEL + (f"  (old {d['stale_rel']} min)" if d.get("stale_rel") else ""))
    dr.text((64, 170), d["relstate"], font=big, fill=d["relcol"]); dr.text((64, 232), f"heard {d['relseen']}", font=raj, fill=DIM)
    for i, (v, l) in enumerate(((d["rel1h"], "RELAYED / HR"), (d["rel24"], "RELAYED / 24 H"), (d["nodes"], "STATIONS 24 H"))):
        dr.text((64 + i * 170, 268), str(v), font=raj, fill=WHITE); dr.text((64 + i * 170, 298), l, font=font("Rajdhani-SemiBold.ttf", 20), fill=DIM)
    dr.text((64, 322), f"Last repeater: {d['rptname']} · {d['rptmi']} mi · {d['rptago']}", font=rajs, fill=DIM)
    bc = GREEN if d["botok"] else RED
    card(dr, 358, 196, bc, BOT_LABEL)
    dr.text((64, 418), d["botstate"], font=big, fill=bc)
    ct = f"{d['cmds']} commands today"
    if dr.textlength(ct, font=raj) > 270: ct = f"{d['cmds']} cmds today"
    dr.text((64, 480), ct, font=raj, fill=DIM)
    cu = f"{d['cmdusers']} command users"
    if dr.textlength(cu, font=raj) > 270: cu = f"{d['cmdusers']} users"
    dr.text((64, 516), cu, font=raj, fill=DIM)
    if d["batt"] is not None:
        battery(dr, LAY["batt_x"], LAY["batt_y"], int(d["batt"]), d["battstate"] == "charging")
    tc = d["top"]
    if tc:
        dr.text((560, 398), "TOP COMMANDS", font=font("Rajdhani-SemiBold.ttf", 20), fill=DIM)
        mx = max(n for _, n in tc)
        for i, (nm, n) in enumerate(tc):
            yy = 428 + i * 29
            dr.text((560, yy), nm[:10], font=font("Rajdhani-SemiBold.ttf", 23), fill=WHITE)
            bl = max(6, int(60 * n / mx)); dr.rectangle([668, yy + 9, 668 + bl, yy + 19], fill=YEL)
            dr.text((764, yy), str(n), font=font("Rajdhani-SemiBold.ttf", 23), fill=DIM, anchor="ra")
    card(dr, 568, 300, BLUE, "LIVE MESH CHAT" + (f"  (old {d['stale_chat']} min)" if d.get("stale_chat") else ""))
    y = 606
    for i, (s, tx, ch, a) in enumerate(d["chat"]):
        hot = d["chatnew"] and i == 0
        meta, mf = f"{ch} · {a}", font("Rajdhani-SemiBold.ttf", 20); s = s[:22]
        while len(s) > 3 and dr.textlength(s, font=raj) + 12 + dr.textlength(meta, font=mf) > 560: s = s[:-1]   # keeps the line clear of the bubble
        dr.text((64, y), s, font=raj, fill=YEL if hot else BLUE); dr.text((64 + dr.textlength(s, font=raj) + 12, y + 6), meta, font=mf, fill="#6b7280")
        for ln in wrap(dr, tx, rajs, 560, 2):
            y += 28; dr.text((64, y), ln, font=rajs, fill=YEL if hot else WHITE)
        y += 40
    card(dr, 882, 92, ORANGE, "")
    dr.text((64, 900), f"{d['temp']}°", font=big, fill=WHITE)
    dr.text((210, 892), f"H {d['hi']}°", font=raj, fill=ORANGE); dr.text((300, 892), f"L {d['lo']}°", font=raj, fill=BLUE)
    dr.text((210, 930), f"{d['wx']}", font=font("Rajdhani-SemiBold.ttf", 22), fill=DIM)
    small, tiny = font("Rajdhani-SemiBold.ttf", 24), font("Rajdhani-SemiBold.ttf", 19)
    for i, (nm, hi, lo, code, rain) in enumerate(d["fc"]):
        x0 = 392 + i * 126
        dr.line([x0 - 10, 894, x0 - 10, 962], fill="#2a2a2a", width=2)
        dr.text((x0, 890), nm, font=font("Orbitron-SemiBold.ttf", 15), fill=YEL)
        icon(dr, x0, 912, code)
        dr.text((x0 + 40, 906), f"{hi}°", font=small, fill=ORANGE); dr.text((x0 + 40, 930), f"{lo}°", font=small, fill=BLUE)
        dr.text((x0 + 82, 934), f"{rain}%", font=tiny, fill="#6aa9ff")
    card(dr, 988, 252, "#d9382c", "HEADLINES")
    y = 1024
    for tag, col, k in (("LOCAL", "#d9382c", "local"), ("WORLD", "#2f6fd6", "world")):
        dr.rectangle([60, y + 4, 140, y + 30], fill=col); dr.text((68, y + 8), tag, font=font("Orbitron-SemiBold.ttf", 14), fill=WHITE)
        lines = wrap(dr, d[k], rajs, 560 + 0, 2)
        for i, ln in enumerate(lines):
            dr.text((152, y + i * 30), ln, font=rajs, fill=WHITE)
        ts = d.get(k + "_ts") or 0
        if ts and d[k]:
            mins = max(0, int((time.time() - ts) / 60))
            ago = "just now" if mins < 1 else f"{mins} min ago" if mins < 60 else f"{mins // 60} hour{'s' if mins >= 120 else ''} ago" if mins < 1440 else f"{mins // 1440} day{'s' if mins >= 2880 else ''} ago"
            dr.text((152, y + len(lines) * 30 + 2), ago, font=small, fill=YEL)
        y += 100
    dr.text((36, 1250), "UPDATED " + hhmm, font=font("Orbitron-Regular.ttf", 20), fill=DIM)
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=88); return buf.getvalue()


def send_classic(d):
    mybot = "/userdata/mybot3_on.gif" if d["botok"] else "/userdata/mybot3_off.png"
    rel = "/userdata/roof_wave.gif" if d["relrecent"] else "/userdata/roof_idle.png"
    chat = "/userdata/chat_new.gif" if d["chatnew"] else "/userdata/chat_idle.gif"
    el = lambda i, x, y, w, h, u: {"ID": i, "Type": "Image", "StartX": x, "StartY": y, "Width": w, "Height": h, "Url": u, "ImgLocalFlag": 1,
                                   "Align": 0, "FontSize": 8, "FontID": 52, "FontColor": "#ffffff", "BgColor": "#161616"}
    body = {"Command": "Device/EnterCustomControlMode", "BackgroudImageLocalFlag": 0,
            "BackgroudImageAddr": f"http://{SELF_IP}:{PORT}/bg.jpg?t={int(time.time())}",
            "DispList": [el(1, LAY["mybot_x"], LAY["mybot_y"], 110, 136, mybot), el(2, LAY["relay_x"], LAY["relay_y"], 260, 140, rel), el(3, LAY["chat_x"], LAY["chat_y"], 120, 70, chat)]}
    req = urllib.request.Request(f"http://{FRAME}:9000/divoom_api", data=json.dumps(body).encode(), method="GET",
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10).read()


# ================================================ Radar Scope look (the chosen one) ====================================
# The moving pieces (radar sweep with the house and repeater, the robot with his power cell) are small GIFs already on the
# frame in /userdata, so the CHIP only draws the still picture, exactly as before.
HEAD_STYLE = "A"                      # headlines panel look: A, B or C
PN = "#0e131d"; OR_ = "Orbitron-SemiBold.ttf"; RJ_ = "Rajdhani-SemiBold.ttf"
RADAR_POS, BADGE_L, BADGE_R = (232, 178), (60, 162), (540, 162)
RX, RY, RSC = 66, 626, 2.25          # the bot: origin and pixels per design unit (the same numbers make_d_assets.py uses for his head and glow)


def look():
    """'radar' (default) or 'classic'. To go back: write the word classic into /var/lib/signalcave/look (or delete the file to return)."""
    try:
        with open(os.path.join(STATE, "look")) as fh: return "classic" if fh.read(20).strip() == "classic" else "radar"
    except Exception:
        return "radar"


def age_text(ts):
    mins = max(0, int((time.time() - ts) / 60))
    return "just now" if mins < 1 else f"{mins} min ago" if mins < 60 else f"{mins // 60} hour{'s' if mins >= 120 else ''} ago" if mins < 1440 else f"{mins // 1440} day{'s' if mins >= 2880 else ''} ago"


def panel_d(dr, y, h, col, label, x=30, w=740, rlabel=None, rcol=None, lx=None):
    c = 30
    dr.polygon([(x + c, y), (x + w, y), (x + w, y + h - c), (x + w - c, y + h), (x, y + h), (x, y + c)], fill=PN)
    dr.rectangle([x, y + c, x + 6, y + h], fill=col)
    if label: dr.text((lx or x + 34, y + 14), label, font=font(OR_, 18), fill=col)
    if rlabel: dr.text((x + w - 34, y + 14), rlabel, font=font(OR_, 18), fill=rcol or col, anchor="ra")


DELAYED_AFTER, OFFLINE_AFTER = 1800, 5400        # seconds unheard: 30 min = DELAYED (yellow), 90 min = OFFLINE (red). Night lulls reach ~72 min.


def statuses(d):
    """('online'|'delayed'|'offline') for the relay (by how long since it was heard) and for the bot (down = offline; else by heartbeat age)."""
    def by_age(a):
        return "offline" if a >= OFFLINE_AFTER else "delayed" if a >= DELAYED_AFTER else "online"
    if d["relstate"] == "NO DATA": rs = "offline"
    else:
        rs = by_age(d["relage"]) if d.get("relage") is not None else "delayed"
        if d.get("stale_rel") and rs == "online": rs = "delayed"            # old data kept after a failed fetch
    if not d["botok"]: bs = "offline"
    else: bs = by_age(d["botage"]) if d.get("botage") is not None else "online"
    return rs, bs


def level_of(d):
    return None if d["batt"] is None else int(max(0, min(100, round(float(d["batt"])))))


batt_last = {"v": None, "st": "", "ts": 0}


def draw_mybot_body(im, lv, chg, old=False):
    """Still part of the bot (body, arms, belly cell with the percentage). Head and hover glow are GIFs on the frame, so the number is never covered."""
    SS = 4; box = (8, 56, 72, 90); w, h = int((box[2] - box[0]) * RSC), int((box[3] - box[1]) * RSC)
    t = Image.new("RGB", (w * SS, h * SS), PN); d = ImageDraw.Draw(t)
    P = lambda x, y: ((x - box[0]) * RSC * SS, (y - box[1]) * RSC * SS)
    def RR(x0, y0, x1, y1, r, fill, outline=None, wd=1):
        d.rounded_rectangle([*P(x0, y0), *P(x1, y1)], radius=r * RSC * SS, fill=fill, outline=outline, width=int(wd * RSC * SS) if outline else 0)
    ORGC, DKO, YELL = "#ff960a", "#c86e00", "#ffc818"
    RR(11, 60, 17, 73, 1.5, YELL, ORGC); RR(63, 60, 69, 73, 1.5, YELL, ORGC)                  # arms
    RR(18, 58, 62, 86, 4, ORGC, DKO, 1)                                                           # body
    wx0, wy0, wx1, wy1 = 23, 62, 57, 82
    RR(wx0, wy0, wx1, wy1, 2.5, "#0a101c", DKO, 1)
    col = GREEN if (lv or 0) >= 30 else AMBER if (lv or 0) >= 15 else RED
    dim = tuple(int(int(col[i:i + 2], 16) * 0.5) for i in (1, 3, 5)); dimc = "#%02x%02x%02x" % dim
    if lv:
        fx = wx0 + 1.2 + (wx1 - wx0 - 2.4) * lv / 100.0
        RR(wx0 + 1.2, wy0 + 1.2, fx, wy1 - 1.2, 1.5, dimc)
    t = t.resize((w, h), Image.LANCZOS); im.paste(t, (int(RX + box[0] * RSC), int(RY + box[1] * RSC))); dr = ImageDraw.Draw(im)
    txt = "--" if lv is None else str(lv); cx, cy = RX + 40 * RSC, RY + 72 * RSC
    f = font(OR_, 30 if len(txt) < 3 else 25); tw = dr.textlength(txt, font=f)
    if chg and not old: cx += 9
    dr.text((cx + 1.5, cy + 1.5), txt, font=f, fill="#000000", anchor="mm"); dr.text((cx, cy), txt, font=f, fill="#8d97ab" if old else WHITE, anchor="mm")
    if old: dr.text((cx, cy + 25), "OLD", font=font(OR_, 11), fill="#8d97ab", anchor="mm")
    if chg and not old:                                                                           # little bolt to the left of the number
        bx, by, s = cx - tw / 2 - 13, cy, 1.15
        dr.polygon([(bx + x * s, by + y * s) for x, y in [(3, -13), (-8, 2), (-1, 2), (-4, 14), (8, -3), (1, -3)]], fill="#fff36a", outline="#000000")


TAGC = {"local": "#e0463a", "world": "#3b82f6"}
def ellipsize(dr, text, fnt, maxw):
    if dr.textlength(text, font=fnt) <= maxw: return text
    while len(text) > 3 and dr.textlength(text + "…", font=fnt) > maxw: text = text[:-1]
    return text.rstrip() + "…"


def headlines_panel(dr, d, style):
    """The HEADLINES panel (y 970-1240) in one of three looks. Plain drawing only."""
    news = d.get("news") or [(d.get(k + "_ts") or 0, d[k], k) for k in ("local", "world") if d.get(k)]
    panel_d(dr, 970, 270, "#d9382c", "HEADLINES")
    x0, x1 = 64, 740
    y = 1008                              # newest story large on top, two smaller below: slim colour edge, source label, age at the right, two-line titles
    for n, (ts, title, k) in enumerate(news[:3]):
        big = n == 0; tf, lh = (font(RJ_, 27), 30) if big else (font(RJ_, 22), 23); a = age_text(ts) if ts else ""
        lines = wrap(dr, title, tf, x1 - x0 - 24, 2); h = (21 if big else 18) + len(lines) * lh + 2
        dr.rectangle([x0, y + 1, x0 + (5 if big else 4), y + h], fill=TAGC[k])
        dr.text((x0 + 18, y), k.upper(), font=font(OR_, 15 if big else 13), fill=TAGC[k])
        dr.text((x1, y - 3), a, font=font(RJ_, 22 if big else 20), fill=YEL, anchor="ra")
        for i, ln in enumerate(lines): dr.text((x0 + 18, y + (21 if big else 18) + i * lh), ln, font=tf, fill=WHITE if big else "#d6dbe5")
        y += h + (14 if big else 12)
        if big: dr.line([x0, y - 5, x1, y - 5], fill="#1b2230", width=1)

def sub_title(now):
    """The grey word under SIGNAL CAVE."""
    md = (now.month, now.day)
    return "DASHBOARD"

def render_radar(d):
    im = Image.new("RGB", (800, 1280), BG); dr = ImageDraw.Draw(im)
    for x in range(-200, 800, 58):
        dr.polygon([(x, 0), (x + 28, 0), (x + 108, 108), (x + 80, 108)], fill="#1d1a06")
    dr.rectangle([0, 102, 800, 108], fill=YEL)
    dr.text((36, 22), "SIGNAL CAVE", font=font(OR_, 38), fill=YEL); dr.text((38, 70), sub_title(datetime.now(CENTRAL)), font=font(RJ_, 22), fill=DIM)
    now = datetime.now(CENTRAL); hhmm = now.strftime("%H:%M")
    dr.text((764 - dr.textlength(hhmm, font=font("Orbitron-Regular.ttf", 48)), 6), hhmm, font=font("Orbitron-Regular.ttf", 48), fill=WHITE)
    dt = now.strftime("%a %d %b"); dr.text((764 - dr.textlength(dt, font=font(RJ_, 26)), 68), dt, font=font(RJ_, 26), fill=YEL)
    big, val, sub, tiny = font(OR_, 28), font(RJ_, 30), font(RJ_, 22), font(RJ_, 19)
    rs, bs = statuses(d); sc = {"online": GREEN, "delayed": AMBER, "offline": RED}
    # --- radar panel: relay on the left, the bot on the right, same layout both sides (the status words are glowing GIFs on the frame)
    panel_d(dr, 124, 476, sc[rs], RELAY_LABEL + (f"  (old {d['stale_rel']} min)" if d.get("stale_rel") else ""), rlabel=BOT_LABEL, rcol=sc[bs])
    dr.text((64, 206), f"heard {d['relseen']}", font=sub, fill=DIM)
    dr.text((736, 206), f"heard {d['botseen']}", font=sub, fill=DIM, anchor="ra")
    lastv = d["lastcmd"] if d["lastcmd"] != "--" else "--"
    left = ((d["rel1h"], "RELAYED / HR"), (d["rel24"], "RELAYED / 24 H"), (d["nodes"], "STATIONS 24 H"))
    right = ((d["cmds"], "COMMANDS TODAY" if d.get("daily") else "COMMANDS / 24 H"), (d["cmdusers"], "USERS TODAY" if d.get("daily") else "USERS / 24 H"),
             (lastv, ("LAST · " + d["lastago"]) if d["lastago"] else "LAST COMMAND"))
    for i in range(3):
        y = 252 + i * 64
        dr.text((64, y), str(left[i][0]), font=val, fill=WHITE); dr.text((64, y + 33), left[i][1], font=tiny, fill=DIM)
        v = str(right[i][0]); f = val
        while dr.textlength(v, font=f) > 140 and len(v) > 4: v = v[:-1]
        dr.text((736, y), v, font=f, fill=YEL if i == 2 else WHITE, anchor="ra"); dr.text((736, y + 33), right[i][1], font=tiny, fill=DIM, anchor="ra")
    rp = f"Last repeater: {d['rptname']} · {d['rptmi']} mi · {d['rptago']}"
    dr.text((400, 568), rp, font=sub, fill=DIM, anchor="ma")
    # --- power cell + chat, side by side, same height
    lv = level_of(d); chg = d["battstate"] == "charging"
    panel_d(dr, 614, 236, GREEN if (lv or 0) >= 30 else AMBER if (lv or 0) >= 15 else RED, "", x=30, w=240)
    draw_mybot_body(im, lv, chg, bool(d.get("batt_old")))
    panel_d(dr, 614, 236, BLUE, "LIVE MESH CHAT" + (f"  (old {d['stale_chat']} min)" if d.get("stale_chat") else ""), x=284, w=486)
    y = 658
    for i, (s, tx, ch, a) in enumerate(d["chat"]):
        hot = d["chatnew"] and i == 0; mf = font(RJ_, 19); s = s[:20]
        while len(s) > 3 and dr.textlength(s, font=font(RJ_, 28)) + 10 + dr.textlength(f"{a}", font=mf) > 410: s = s[:-1]
        lines = wrap(dr, tx, font(RJ_, 24), 420, 2)
        if y + 30 + len(lines) * 27 > 846: break
        dr.text((318, y), s, font=font(RJ_, 28), fill=YEL if hot else BLUE); dr.text((318 + dr.textlength(s, font=font(RJ_, 28)) + 10, y + 7), a, font=mf, fill="#6b7280")
        for ln in lines: y += 27; dr.text((318, y + 2), ln, font=font(RJ_, 24), fill=YEL if hot else WHITE)
        y += 42
    # --- weather
    panel_d(dr, 864, 92, ORANGE, "")
    dr.text((64, 880), f"{d['temp']}°", font=font(OR_, 46), fill=WHITE)
    dr.text((196, 874), f"H {d['hi']}°", font=font(RJ_, 28), fill=ORANGE); dr.text((286, 874), f"L {d['lo']}°", font=font(RJ_, 28), fill=BLUE)
    dr.text((196, 912), d["wx"], font=font(RJ_, 22), fill=DIM)
    small = font(RJ_, 24)
    for i, (nm, hi, lo, code, rain) in enumerate(d["fc"]):
        x0 = 392 + i * 126
        dr.line([x0 - 10, 876, x0 - 10, 944], fill="#232a36", width=2)
        dr.text((x0, 872), nm, font=font(OR_, 15), fill=YEL); icon(dr, x0, 894, code)
        dr.text((x0 + 40, 888), f"{hi}°", font=small, fill=ORANGE); dr.text((x0 + 40, 912), f"{lo}°", font=small, fill=BLUE)
        dr.text((x0 + 82, 916), f"{rain}%", font=tiny, fill="#6aa9ff")
    # --- headlines, each with how long ago it was published
    headlines_panel(dr, d, HEAD_STYLE)
    dr.text((36, 1250), "UPDATED " + hhmm, font=font("Orbitron-Regular.ttf", 20), fill=DIM)
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=94, subsampling=0); jpg = buf.getvalue()
    try:                                       # the same picture as raw screen bytes, for the frame's own program (it has no JPEG decoder)
        import gzip
        latest["raw"] = gzip.compress(im.convert("RGBA").tobytes("raw", "BGRA"), 3)
        lv = level_of(d); chg = d["battstate"] == "charging"
        latest["state"] = ("ver=%d\nradar=%s\nglow=%s\nrs=%s\nbs=%s\nbatt=%s\n" % (
            int(time.time()), "wave" if d["relrecent"] else "idle", "c" if chg else "b" if (lv or 100) >= 30 else "l", rs, bs, lv if lv is not None else "")).encode()
    except Exception as e:
        print("raw picture failed:", e, flush=True)
    return jpg


def command_radar(d, bg_url=None, bg_local=0):
    lv = level_of(d); chg = d["battstate"] == "charging"
    glow = "/userdata/mybot_glow_" + ("c" if chg else "b" if (lv or 100) >= 30 else "l") + ".gif"
    radar = "/userdata/radar4_wave.gif" if d["relrecent"] else "/userdata/radar4_idle.gif"
    el = lambda i, x, y, w, h, u: {"ID": i, "Type": "Image", "StartX": x, "StartY": y, "Width": w, "Height": h, "Url": u, "ImgLocalFlag": 1,
                                   "Align": 0, "FontSize": 8, "FontID": 52, "FontColor": "#ffffff", "BgColor": PN}
    rs, bs = statuses(d)
    return {"Command": "Device/EnterCustomControlMode", "BackgroudImageLocalFlag": bg_local,
            "BackgroudImageAddr": bg_url or f"http://{SELF_IP}:{PORT}/bg.jpg?t={int(time.time())}",
            "DispList": [el(1, int(RX + 8 * RSC), RY, 144, 130, "/userdata/mybot_head.gif"), el(5, int(RX + 14 * RSC), int(RY + 88 * RSC), 117, 24, glow), el(6, RADAR_POS[0], RADAR_POS[1], 336, 336, radar),
                         el(3, BADGE_L[0], BADGE_L[1], 200, 44, f"/userdata/status_{rs}_l.gif"), el(4, BADGE_R[0], BADGE_R[1], 200, 44, f"/userdata/status_{bs}_r.gif")]}


def send_radar(d):
    req = urllib.request.Request(f"http://{FRAME}:9000/divoom_api", data=json.dumps(command_radar(d)).encode(), method="GET",
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10).read()


# ---- offline chime. The frame's local API ignores a buzzer command, but it plays its own alarm sound when an alarm falls due
# (about 20 s, then it stops by itself). So: borrow one of the frame's ten unused alarm slots for the next minute, and put the slot back
# exactly as it was on the next cycle. Offline = loud-ish (slot 1), back online = quieter (slot 2). Silent 22:00-07:00 Central.
CHIME_ON = False; QUIET = (22, 7)
RING_SECONDS = 12                        # how long the alarm sound plays before the CHIP switches it off
WARMUP = 4                               # cycles after a start before anything may sound (a restart is not an outage)
SLOTS = {"offline": (2127961, 50), "back": (2127963, 20)}            # alarm id, alarm volume
chime_s = {"cycles": 0, "bad": {"relay": 0, "bot": 0}, "alerted": {"relay": False, "bot": False}}
PENDING = os.path.join(STATE, "alarm_pending")


def alarm_slot(aid, vol, when=None):
    """Set slot aid to ring at epoch `when` (one shot), or put it back to its original disabled state when `when` is None."""
    on = when is not None
    item = {"AlarmId": aid, "AlarmName": "Time", "SoundType": 0, "RecordFileId": "", "Volume": vol if on else 50, "SoundSystem": 8, "RepeatArray": [0] * 7,
            "ImageFileId": "group1/M00/13/EC/eEwpPWMYQb2EU4MSAAAAAE2J-fk6187259", "AlarmTime": when if on else 1709769600,
            "EnableFlag": 1 if on else 0, "UpdateTime": int(time.time()) if on else 1709714106, "LcdImageArray": ["", "", "", "", ""]}
    body = json.dumps({"Command": "Device/SetAlarm", "AlarmList": [item]}).encode()
    urllib.request.urlopen(urllib.request.Request(f"http://{FRAME}:9000/divoom_api", data=body, method="GET", headers={"Content-Type": "application/json"}), timeout=8).read()


def alarm_clear_pending():
    """Put back any slot we borrowed. Runs at the start of every cycle and after a restart; does nothing (and writes nothing to the frame) when idle."""
    if not os.path.exists(PENDING): return
    try:
        info = json.load(open(PENDING)); ids = info.get("ids", []); at = info.get("at", 0)
    except Exception:
        ids = [a for a, _ in SLOTS.values()]; at = 0
    if time.time() < at + RING_SECONDS: return                  # still ringing its few seconds: the timer below stops it
    for a, v in SLOTS.values():
        if a in ids: alarm_slot(a, v, None)
    os.remove(PENDING); print("chime: alarm slots put back", flush=True)


def ring(kind):
    """Ring only when the last 3 cycles all reached the frame cleanly. The alarm is set as late as the frame allows (its alarms have
    one-minute granularity, so about 8 s before the minute), which keeps the time the CHIP could be cut off while it rings to ~15 s."""
    if chime_s.get("clean", 0) < 3: print("chime: connection not clean, holding", flush=True); return False
    aid, vol = SLOTS[kind]; when = (int(time.time()) // 60 + 1) * 60                   # next whole minute
    if when - time.time() < 15: when += 60                                             # too close to set safely
    def go():
        time.sleep(max(0, when - 8 - time.time()))
        try:
            socket.create_connection((FRAME, 9000), timeout=3).close()                 # last check: frame reachable right now
            with open(PENDING, "w") as fh: json.dump({"ids": [aid], "at": when}, fh)    # written first, so a crash still gets cleaned up
            alarm_slot(aid, vol, when)
        except Exception as e:
            print("chime: not set:", e, flush=True)
            try: alarm_clear_pending_force()
            except Exception: pass
            return
        time.sleep(max(1, when + RING_SECONDS - time.time() + 0.5))                      # silence it a few seconds after it starts
        for _ in range(4):
            try: alarm_clear_pending(); break
            except Exception as e: print("chime: stop failed, retrying:", e, flush=True); time.sleep(3)
        time.sleep(1.5)
        try: send(chime_s["last_d"])                    # an alarm closes the custom screen: put the dashboard straight back
        except Exception as e: print("chime: could not redraw:", e, flush=True)
    threading.Thread(target=go, daemon=True).start()
    return True


def alarm_clear_pending_force():
    if os.path.exists(PENDING):
        for a, v in SLOTS.values(): alarm_slot(a, v, None)
        os.remove(PENDING)

def chime_check(d):
    chime_s["last_d"] = d
    try: alarm_clear_pending()                       # last cycle's borrowed slot goes back first
    except Exception as e: print("chime: could not put the slot back, will retry:", e, flush=True); return
    if not CHIME_ON: return
    st = chime_s; st["cycles"] += 1
    nowc = datetime.now(CENTRAL); quiet = nowc.hour >= QUIET[0] or nowc.hour < QUIET[1]
    rs, bs = statuses(d)
    real = {"relay": d["relstate"] != "NO DATA" and not d.get("stale_rel") and rs == "offline",          # a failed fetch is not an outage
            "bot": bs == "offline"}
    up = {"relay": rs == "online", "bot": bs == "online"}
    for k in ("relay", "bot"):
        st["bad"][k] = st["bad"][k] + 1 if real[k] else 0
        if st["cycles"] <= WARMUP: continue
        if st["bad"][k] >= 2 and not st["alerted"][k]:               # offline for two checks in a row, first time in this outage
            if quiet or ring("offline"): st["alerted"][k] = True; print("chime: offline", k, flush=True)
            else: st["alerted"][k] = False
        elif up[k] and st["alerted"][k]:
            st["alerted"][k] = False
            if not quiet: ring("back"); print("chime: back", k, flush=True)

def render(d): return render_classic(d) if look() == "classic" else render_radar(d)
def send(d): return send_classic(d) if look() == "classic" else send_radar(d)


# ---- extra pages for the frame's bottom knob. Drawn only when the frame asks for one (and kept for 45 s), so they cost the CHIP almost nothing.
HIST = os.path.join(STATE, "hist.csv"); pcache = {}; STARTED = time.time(); plock = threading.Lock()


def hist_add(d):
    """One line a cycle: time, relayed in the last hour, commands today. The pages turn these into 24-hour charts."""
    try:
        r1 = d.get("rel1h"); c = d.get("cmds")
        with open(HIST, "a") as f: f.write("%d,%s,%s\n" % (time.time(), r1 if isinstance(r1, int) else "", c if isinstance(c, int) else ""))
        if cycle[0] % 120 == 0:
            rows = open(HIST).read().splitlines()[-3000:]
            open(HIST, "w").write("\n".join(rows) + "\n")
    except Exception as e: note(e)


def hist_rows():
    out = []
    try:
        for l in open(HIST):
            p = l.strip().split(",")
            if len(p) == 3: out.append((int(p[0]), int(p[1]) if p[1] else None, int(p[2]) if p[2] else None))
    except Exception: pass
    return out


def hourly(rows, idx, diff=False):
    """24 values, oldest first, one per hour (None where nothing was recorded)."""
    now = time.time(); out = []
    for h in range(24, 0, -1):
        sl = [r for r in rows if now - h * 3600 <= r[0] < now - (h - 1) * 3600 and r[idx] is not None]
        if not sl: out.append(None)
        elif diff: out.append(max(0, sl[-1][idx] - sl[0][idx]) if sl[-1][idx] >= sl[0][idx] else sl[-1][idx])
        else: out.append(sl[-1][idx])
    return out


def health_rows():
    rows = []
    try:
        for l in open("/run/bot-stats/health.csv"):
            p = l.rstrip("\n").split(",")
            if len(p) >= 12 and p[0].isdigit(): rows.append(p)
    except Exception: pass
    return rows                          # t, batt, batt_mv, batt_ma, usb_mv, usb_ma, cpu_c, pmic_c, busy, mem_mb, wifi, ok


def pg_base(title, sub, dot):
    im = Image.new("RGB", (800, 1280), BG); dr = ImageDraw.Draw(im)
    for x in range(-200, 800, 58): dr.polygon([(x, 0), (x + 28, 0), (x + 108, 108), (x + 80, 108)], fill="#1d1a06")
    dr.rectangle([0, 102, 800, 108], fill=YEL); dr.text((36, 22), title, font=font(OR_, 34), fill=YEL); dr.text((38, 70), sub, font=font(RJ_, 22), fill=DIM)
    for i in range(5):                                                  # where we are among the pages (the frame draws the clock itself)
        x = 400 - 52 + i * 26; dr.ellipse([x - 7, 1244, x + 7, 1258], fill=(YEL if i == dot else "#2a3140"))
    return im, dr


def pg_panel(dr, x, y, w, h, col, label=None):
    dr.rectangle([x, y, x + w, y + h], fill=PN); dr.rectangle([x, y, x + 6, y + h], fill=col)
    if label: dr.text((x + 30, y + 16), label, font=font(RJ_, 22), fill=col)


def pg_bars(dr, x, y, w, h, vals, col, mx=None):
    real = [v for v in vals if v is not None]; mx = mx or max(real + [1]); bw = w / len(vals)
    for i, v in enumerate(vals):
        if v is None: dr.rectangle([x + i * bw + 2, y + h - 2, x + (i + 1) * bw - 2, y + h], fill="#232a36"); continue
        bh = max(2, int(h * v / mx)); dr.rectangle([x + i * bw + 2, y + h - bh, x + (i + 1) * bw - 2, y + h], fill=col)


def pg_line(dr, x, y, w, h, vals, col, lo, hi):
    for gy in (0.25, 0.5, 0.75): dr.line([x, y + h * gy, x + w, y + h * gy], fill="#1c2433")
    pts = [(x + i * w / max(1, len(vals) - 1), y + h - h * (min(max(v, lo), hi) - lo) / (hi - lo)) for i, v in enumerate(vals) if v is not None]
    if len(pts) > 1: dr.line(pts, fill=col, width=3)


def iso_ago(s):
    try: return ago((datetime.now(timezone.utc) - datetime.fromisoformat(str(s).replace("Z", "+00:00"))).total_seconds())
    except Exception: return ""


def page_relay(d):
    im, dr = pg_base(RELAY_LABEL, "RELAY DETAIL - LAST 24 HOURS", 1)
    rows = hist_rows(); hv = hourly(rows, 1)
    pg_panel(dr, 30, 130, 740, 250, GREEN, "RELAYED PER HOUR"); pg_bars(dr, 60, 190, 680, 150, hv, GREEN)
    got = sum(1 for v in hv if v is not None)
    dr.text((60, 346), "24 h ago" if got >= 23 else "history building: %d of 24 hours so far" % got, font=font("Rajdhani-Medium.ttf", 18), fill=DIM); dr.text((740, 346), "now", font=font("Rajdhani-Medium.ttf", 18), fill=DIM, anchor="ra")
    obs, snr = {}, []
    try:
        n = get(ANALYZER + "/api/nodes/" + RELAY_KEY, 15)
        for a in n.get("recentAdverts", []):
            best = None
            for o in (a.get("observations") or [a]):
                nm = clean(str(o.get("observer_name") or a.get("observer_name") or "?"))[:24] or "?"; ts = o.get("timestamp") or a.get("timestamp") or ""
                try: sv = float(o.get("snr")); best = sv if best is None else max(best, sv)
                except (TypeError, ValueError): sv = None
                cur = obs.get(nm)
                if cur is None or ts > cur[0]: obs[nm] = (ts, sv if sv is not None else (cur[1] if cur else None), cur[2] if cur else 0)
                obs[nm] = (obs[nm][0], obs[nm][1], obs[nm][2] + 1)
            if best is not None: snr.append((a.get("timestamp") or "", best))
    except Exception as e: note(e)
    snr.sort(); sv = [s for _, s in snr]
    pg_panel(dr, 30, 400, 740, 250, YEL, "SIGNAL OF RECENT ADVERTS (SNR, dB)")
    if sv: pg_line(dr, 60, 460, 680, 150, sv, YEL, min(sv + [-15]) - 1, max(sv + [10]) + 1); dr.text((60, 618), "latest %.1f dB  -  best %.1f dB  -  heard by %d stations" % (sv[-1], max(sv), len(obs)), font=font("Rajdhani-Medium.ttf", 20), fill=WHITE)
    else: dr.text((60, 500), "no data right now", font=font(RJ_, 28), fill=DIM)
    pg_panel(dr, 30, 670, 740, 540, BLUE, "WHO HEARS " + RELAY_LABEL)
    for i, (nm, (ts, s, cnt)) in enumerate(sorted(obs.items(), key=lambda kv: kv[1][0], reverse=True)[:6]):
        y = 740 + i * 74; dr.text((60, y), nm, font=font(RJ_, 30), fill=WHITE)
        dr.text((60, y + 34), ("SNR %.1f dB  -  " % s if s is not None else "") + "heard it %s  -  %d recent" % (iso_ago(ts), cnt), font=font("Rajdhani-Medium.ttf", 20), fill=DIM); dr.line([60, y + 66, 740, y + 66], fill="#1c2433")
    return im


def page_ask(d):
    im, dr = pg_base(BOT_LABEL, "ROBOT AND CHIP HEALTH", 2)
    pg_panel(dr, 30, 130, 740, 330, ORANGE)
    dr.text((60, 148), "COMMANDS TODAY", font=font(RJ_, 22), fill=ORANGE); dr.text((60, 178), str(d.get("cmds", "--")), font=font(OR_, 64), fill=WHITE)
    dr.text((330, 148), "USERS TODAY", font=font(RJ_, 22), fill=ORANGE); dr.text((330, 178), str(d.get("cmdusers", "--")), font=font(OR_, 64), fill=WHITE)
    dr.text((60, 280), "LAST COMMAND", font=font(RJ_, 22), fill=DIM); dr.text((60, 310), "%s  -  %s" % (d.get("lastcmd", "--"), d.get("lastago", "")), font=font(RJ_, 34), fill=YEL)
    pg_bars(dr, 60, 380, 680, 60, hourly(hist_rows(), 2, diff=True), ORANGE, None)
    hr = health_rows(); now = time.time(); b24 = [int(r[1]) for r in hr if r[1].lstrip("-").isdigit() and now - int(r[0]) < 86400]
    pg_panel(dr, 30, 480, 740, 330, YEL, "ROBOT BATTERY - 24 HOURS")
    if b24: pg_line(dr, 60, 545, 680, 200, b24, YEL, 0, 100)
    lv = d.get("batt"); dr.text((60, 760), "now %s%% - %s" % (lv, d.get("battstate", "")) if lv is not None else "no battery reading", font=font("Rajdhani-Medium.ttf", 20), fill=WHITE)
    pg_panel(dr, 30, 830, 740, 380, BLUE, "CHIP HEALTH")
    last = hr[-1] if hr else None
    try: up = int(float(open("/proc/uptime").read().split()[0]))
    except OSError: up = 0
    items = [("Busy", ("%s %%" % last[8]) if last and last[8] else "--"), ("Memory free", ("%s MB" % last[9]) if last and last[9] else "--"), ("CPU temperature", ("%s C" % last[6]) if last and last[6] else "--"),
             ("Wi-Fi signal", ("%s dBm" % last[10]) if last and last[10] else "--"), ("Uptime", "%d d %d h" % (up // 86400, up % 86400 // 3600)), ("Dashboard running for", "%d h %d min" % ((time.time() - STARTED) // 3600, (time.time() - STARTED) % 3600 // 60))]
    for i, (k, v) in enumerate(items):
        y = 880 + i * 54; dr.text((60, y), k, font=font(RJ_, 28), fill=DIM); dr.text((740, y), v, font=font(RJ_, 28), fill=WHITE, anchor="ra")
    return im


def page_chat(d):
    im, dr = pg_base("LIVE MESH CHAT", "THE LAST MESSAGES HEARD", 3)
    now_utc = datetime.now(timezone.utc); msgs = []
    try:
        for ch in CHANNELS:
            for m_ in get(ANALYZER + "/api/channels/" + urllib.parse.quote(ch) + "/messages?limit=10")["messages"]:
                t = datetime.fromisoformat(m_["timestamp"].replace("Z", "+00:00")); msgs.append((t, clean(m_["sender"]), clean(m_["text"]), ch))
    except Exception as e: note(e)
    msgs.sort(key=lambda x: x[0], reverse=True); seen, uniq = set(), []
    for m_ in msgs:
        if (m_[1], m_[2]) not in seen: seen.add((m_[1], m_[2])); uniq.append(m_)
    pg_panel(dr, 30, 130, 740, 1090, BLUE)
    tf, nf = font(RJ_, 28), font(RJ_, 32)
    for i, (t, s, tx, ch) in enumerate(uniq[:7]):
        y = 156 + i * 148; dr.text((60, y), s[:22], font=nf, fill=BLUE); dr.text((60 + dr.textlength(s[:22], font=nf) + 16, y + 6), ago((now_utc - t).total_seconds()), font=font("Rajdhani-Medium.ttf", 20), fill=DIM)
        for j, ln in enumerate(wrap(dr, tx, tf, 680, 2)): dr.text((60, y + 44 + j * 34), ln, font=tf, fill=WHITE)
    if not uniq: dr.text((60, 160), "no messages right now", font=nf, fill=DIM)
    return im


def page_wx(d):
    im, dr = pg_base("WEATHER AND NEWS", CITY, 4)
    pg_panel(dr, 30, 130, 740, 330, ORANGE)
    try:
        w = get("https://api.open-meteo.com/v1/forecast?latitude=" + LAT + "&longitude=" + LON + "&current=temperature_2m,weather_code,wind_speed_10m&daily=temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=auto&forecast_days=6")
        dd = w["daily"]; txt = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 61: "Rain", 63: "Rain", 65: "Heavy rain", 80: "Showers", 95: "Thunderstorms"}.get(w["current"]["weather_code"], "")
        dr.text((60, 150), "%d" % round(w["current"]["temperature_2m"]), font=font(OR_, 110), fill=WHITE); dr.text((270, 160), txt, font=font(RJ_, 40), fill=WHITE)
        dr.text((270, 215), "H %d   L %d   rain %d%%   wind %d mph" % (round(dd["temperature_2m_max"][0]), round(dd["temperature_2m_min"][0]), dd["precipitation_probability_max"][0] or 0, round(w["current"]["wind_speed_10m"])), font=font(RJ_, 26), fill=ORANGE)
        for i in range(1, 6):
            x = 60 + (i - 1) * 140; dr.text((x, 300), datetime.fromisoformat(dd["time"][i]).strftime("%a").upper(), font=font(RJ_, 24), fill=DIM); icon(dr, x, 328, dd["weather_code"][i])
            dr.text((x, 372), "%d" % round(dd["temperature_2m_max"][i]), font=font(RJ_, 32), fill=ORANGE); dr.text((x + 56, 372), "%d" % round(dd["temperature_2m_min"][i]), font=font(RJ_, 32), fill=BLUE)
    except Exception as e: note(e); dr.text((60, 160), "weather not available right now", font=font(RJ_, 32), fill=DIM)
    pg_panel(dr, 30, 480, 740, 740, RED, "HEADLINES"); hf = font(RJ_, 30)
    for i, (when, title, cat) in enumerate((d.get("news") or [])[:5]):
        y = 540 + i * 134
        for j, ln in enumerate(wrap(dr, title, hf, 680, 2)): dr.text((60, y + j * 34), ln, font=hf, fill=WHITE)
        dr.text((60, y + 72), ("LOCAL" if cat == "local" else "WORLD") + "  -  " + (ago(time.time() - when) if when else ""), font=font("Rajdhani-Medium.ttf", 20), fill=YEL); dr.line([60, y + 110, 740, y + 110], fill="#1c2433")
    return im


PAGES = {2: page_relay, 3: page_ask, 4: page_chat, 5: page_wx}


def page_gz(n):
    import gzip
    with plock:
        c = pcache.get(n)
        if c and time.time() - c[0] < 45: return c[1]
        t0 = time.process_time()
        im = PAGES[n](latest.get("d") or data())
        gz = gzip.compress(im.convert("RGBA").tobytes("raw", "BGRA"), 3); pcache[n] = (time.time(), gz)
        print("page %d drawn: cpu %.2fs, %d bytes" % (n, time.process_time() - t0, len(gz)), flush=True)
        return gz


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        p = self.path.split("?")[0]
        if p.startswith("/page/") and p.endswith(".raw.gz") and p[6:-7].isdigit() and int(p[6:-7]) in PAGES:
            try: body, ct = page_gz(int(p[6:-7])), "application/gzip"
            except Exception as e: note(e); self.send_response(500); self.end_headers(); return
        elif p == "/state.txt" and latest.get("state"): body, ct = latest["state"], "text/plain"
        elif p == "/bg.raw.gz" and latest.get("raw"): body, ct = latest["raw"], "application/gzip"
        else:
            print("frame fetched the picture:", self.client_address[0], flush=True); body, ct = latest["jpg"], "image/jpeg"
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass


if __name__ == "__main__":
    if "--selftest" in sys.argv:            # one draw, no sending: prints the time and CPU it costs
        t, c0 = time.time(), time.process_time(); d = data(); t1 = time.time(); j = render(d)
        import tempfile; fd, tp = tempfile.mkstemp(suffix=".jpg", prefix="signalcave-test-"); os.write(fd, j); os.close(fd)
        print("data %.1fs, draw %.2fs, cpu %.2fs total, %d bytes" % (t1 - t, time.time() - t1, time.process_time() - c0, len(j))); print("test picture:", tp); sys.exit(0)
    threading.Thread(target=lambda: HTTPServer(("0.0.0.0", PORT), H).serve_forever(), daemon=True).start()
    lay_load_saved()
    while True:
        try:
            lay_refresh(); d = data(); latest["jpg"] = render(d); latest["d"] = d; hist_add(d); send(d); chime_s["clean"] = chime_s.get("clean", 0) + 1
        except Exception as e:
            chime_s["clean"] = 0; print("cycle failed:", e, flush=True)
        try: chime_check(d)
        except Exception as e: print("chime failed:", e, flush=True)
        time.sleep(INTERVAL)

