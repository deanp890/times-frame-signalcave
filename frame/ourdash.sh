#!/bin/sh
# Our dashboard on the frame. Fetches the picture from the CHIP, takes over the screen from Divoom's program once a picture is ready,
# and gives the screen back to Divoom's program if ours stops working. Stop and give back at any time:  sh /userdata/ours/ourdash-stop.sh
# Usage: ourdash.sh [seconds]   - with a number, hands the screen back to Divoom's program after that many seconds (for tests)
O=/userdata/ours; CHIP=http://$(cat $O/chip.txt 2>/dev/null || echo 192.168.0.11):8099
echo $$ > /tmp/ourdash.pid
LIMIT=$1

restore() {          # Divoom's program back on the screen
  for p in $(pgrep -f knobreader.lua); do kill $p; done
  pgrep -f "lua $O/ourdash.lua" | while read p; do kill $p; done
  pgrep divoom_app >/dev/null || { divoom_restart & divoom_app > /dev/console & /usr/share/divoom_app/cgi-bin/run_check.sh & }
  echo "restored $(date)" >> $O/dash.log
}

rm -f /tmp/bgver /tmp/chipok /tmp/dash.alive
# --- fetcher: state every 8 s, the picture whenever the CHIP has made a new one
( while true; do
    if curl -s -m 8 -o /tmp/state.new $CHIP/state.txt && grep -q '^ver=' /tmp/state.new; then
      date +%s > /tmp/chipok
      V=$(sed -n 's/^ver=//p' /tmp/state.new)
      if [ "$V" != "$(cat /tmp/bgver 2>/dev/null)" ]; then
        if curl -s -m 30 -o /tmp/bg.gz $CHIP/bg.raw.gz && zcat /tmp/bg.gz > /tmp/bg.raw.new && [ "$(wc -c < /tmp/bg.raw.new)" = 4096000 ]; then
          mv /tmp/bg.raw.new /tmp/bg.raw; cp /tmp/state.new /tmp/state.live; echo $V > /tmp/bgver
        fi
      fi
    else echo x >> /tmp/fetchfail
    fi
    sleep 8
  done ) &
FETCH=$!

# --- wait for the first picture (Divoom's program keeps the screen until then)
n=0; while [ ! -f /tmp/bgver ]; do sleep 2; n=$((n+1)); [ $n -gt 300 ] && { echo "no picture from the CHIP in 10 min, staying with Divoom $(date)" >> $O/dash.log; kill $FETCH; exit 1; }; done

# --- Divoom's program must have finished loading first (killing it mid-load leaves its loading picture on top)
n=0; while true; do
  UP=$(cut -d. -f1 /proc/uptime)
  if [ "$UP" -ge 20 ] && grep -q 'divoom_main_loop--9606' /userdata/debug.txt 2>/dev/null; then break; fi
  sleep 1; n=$((n+1)); [ $n -gt 900 ] && { echo "Divoom did not finish loading, staying with it $(date)" >> $O/dash.log; kill $FETCH; exit 1; }
done
sleep 2

# --- take over the screen
for p in $(pgrep -f run_check.sh); do kill $p; done
for p in $(pgrep divoom_restart); do kill $p; done
for p in $(pgrep -x divoom_app); do kill $p; done
sleep 1; echo "took over $(date) - $(cut -d. -f1 /proc/uptime) s after power-on" >> $O/dash.log

# --- watchdog: if our drawing program stops answering for 90 s, give the screen back
( PREV=x; A=0; while true; do
    sleep 15
    CUR=$(cat /tmp/dash.alive 2>/dev/null)
    if [ "$CUR" != "$PREV" ]; then A=0; PREV=$CUR; else A=$((A+15)); fi
    if [ $A -ge 90 ]; then echo "drawing program silent $(date)" >> $O/dash.log; touch $O/dash.disabled; kill $FETCH; restore; kill $(cat /tmp/ourdash.pid); exit; fi
  done ) &
WATCH=$!
if [ -n "$LIMIT" ]; then ( sleep $LIMIT; echo "test time over $(date)" >> $O/dash.log; kill $FETCH $WATCH; restore; kill $(cat /tmp/ourdash.pid) ) & fi

fails=0
: > /tmp/knobs
: > /tmp/knobs.log
for n in 1 2 3; do lua $O/knobreader.lua $n >> $O/dash.log 2>&1 & done
while true; do
  T0=$(date +%s)
  lua $O/ourdash.lua >> $O/dash.log 2>&1
  RC=$?
  if [ $RC -eq 143 ]; then echo "drawing program restarted by hand $(date)" >> $O/dash.log; continue; fi      # stopped on purpose (killed): not a failure
  [ $(( $(date +%s) - T0 )) -gt 120 ] && fails=0          # it ran fine for a while: earlier stops do not count
  if [ -f /tmp/restart_ok ]; then rm -f /tmp/restart_ok; echo "restarted from the menu $(date)" >> $O/dash.log; continue; fi
  fails=$((fails+1)); echo "drawing program stopped ($fails) $(date)" >> $O/dash.log
  if [ $fails -ge 3 ]; then touch $O/dash.disabled; kill $FETCH $WATCH; restore; exit 1; fi
  sleep 3
done
