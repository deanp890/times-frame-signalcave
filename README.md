# Signal Cave dashboard for the Divoom Times Frame

![Preview of the dashboard (made-up station names, messages and place names)](docs/preview.png)

<img src="docs/photo.jpg" alt="The dashboard running on a Times Frame (names and messages blurred)" width="320">

A live dashboard (MeshCore relay and bot status, mesh chat, weather, headlines, extra pages on the bottom knob) for the Divoom Times Frame,
drawn by a small computer on your network and shown on the frame by **our own program running on the frame**, instead of Divoom's app.

> Status: a hobby project that works on one frame. Unofficial; not affiliated with Divoom. Use at your own risk, keep a backup of the frame first.
> Our program sits beside Divoom's app (nothing of Divoom's is deleted) and hands the screen back to Divoom's app if it ever fails.

## Parts
- `chip/signalcave.py` - runs on any always-on Linux box (we use a C.H.I.P., Python 3 + Pillow). Gathers the data, draws the 800x1280 picture, serves it on port 8099
  (`/state.txt`, `/bg.raw.gz` for the frame's program, `/bg.jpg`, and `/page/2..5.raw.gz` for the extra pages, drawn only when asked).
- `frame/` - runs on the frame (OpenWrt, Lua 5.1, reached over `adb`): `ourdash.sh` (fetch + take over the screen + safe return), `ourdash.lua` (animations, clock, knobs, brightness, side light, settings menu, pages, voice alerts),
  `knobreader.lua` (reads the two knobs), `boot.sh` (start at power-on, called from `/etc/rc.local`), `ourdash-stop.sh` (give the screen back to Divoom).
- `tools/` - scripts that make the pre-drawn pieces (`make_anim.py`, `make_clock.py`, `make_menu.py`, `make_banners.py`). Run them from the repository root.

## Not included (you supply them)
- Fonts: Orbitron and Rajdhani (SIL Open Font License) into `chip/fonts/`.
- Animation sources (`assets/*.gif`: robot head, glow, radar, status badges) - or draw your own; `tools/make_anim.py` converts them.
- Voice clips (optional): WAV files `voice-offline.wav`, `voice-return.wav`, `voice-bot-offline.wav`, `voice-bot-return.wav` in `/userdata/ours/sounds/` on the frame.
- Divoom's own software and any backup of the frame. Never publish a dump of your frame.

## Configure (environment variables for `signalcave.py`)
`SC_FRAME_IP`, `SC_SELF_IP`, `SC_RELAY_KEY` (public key of the repeater), `SC_ANALYZER` (a MeshCore analyzer site), `SC_CHANNELS`, `SC_LAT`, `SC_LON`, `SC_CITY`, `SC_TZ`,
`SC_NEWS_LOCAL`, `SC_NEWS_WORLD` (RSS URLs), `SC_RELAY_LABEL`, `SC_BOT_LABEL`.
Optional local files from your own bot/counter service in `/run/bot-stats/` (`count`, `commands`, `last`, `health.json`, `health.csv`); without them those numbers show `--`.
On the frame, put the address of the computer running `signalcave.py` in `/userdata/ours/chip.txt`.


## Setup guide (advanced: needs USB `adb` access to the frame and some Linux comfort)
1. **Back up the frame first.** Our program never deletes Divoom's files, but you should have your own backup before changing `/etc/rc.local`.
2. **The always-on box** (any small Linux computer on the same network as the frame):
   - `sudo apt install python3 python3-pil`, put Orbitron and Rajdhani `.ttf` files in `chip/fonts/`.
   - Set the environment variables listed below, then run `python3 chip/signalcave.py` (or make it a systemd service). Test with `python3 chip/signalcave.py --selftest`, which draws one picture and prints the CPU cost. Check `http://<box>:8099/state.txt` in a browser.
3. **Make the pre-drawn pieces** (on any computer with Python and Pillow), from the repository root: put your animation GIFs in `assets/`, then run `python tools/make_anim.py`, `make_clock.py`, `make_menu.py`, `make_banners.py`. They write raw image files to `frame/anim/`.
4. **Install on the frame** (`adb` over USB): `adb push frame/. /userdata/ours/` (create the folder first, including the `anim` folder from step 3), `adb push` your voice clips into `/userdata/ours/sounds/` if you want them, and put the box's address in `/userdata/ours/chip.txt`. The frame only gives a limited shell, so see `frame/loop.sh` for the small agent we use to run commands (start it from `/etc/rc.local`).
5. **Start at power-on:** add `/bin/sh /userdata/ours/boot.sh >/dev/null 2>&1 &` to `/etc/rc.local`, and create the file `/userdata/ours/dash.enabled`. To start it now: `sh /userdata/ours/ourdash.sh`.
6. **Go back to Divoom's screen any time:** `sh /userdata/ours/ourdash-stop.sh`. Our program also hands the screen back by itself if it fails three times in a row.

Knobs: top knob = brightness, press = settings menu (turn to move, press to select, turn to change, press to go back). Bottom knob = pages 2-5, press to return to the dashboard.
## Safety notes
- Quiet hours: voice alerts stay silent 22:00-07:00 and one clip plays at a time. Speaker volume is capped (menu 100% = 60% of the hardware range) because full volume together with the full-brightness side light made our frame brown out on USB power.
- Tested on one Times Frame with one firmware; paths and the Divoom start-up files differ between versions.

## Licence
MIT, see LICENSE.
