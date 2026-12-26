#!/bin/sh
# Stop our dashboard and give the screen back to Divoom's program. Also switches off starting at power-on until dash.enabled is put back.
O=/userdata/ours
rm -f $O/dash.enabled; touch $O/dash.disabled
for p in $(pgrep -f ourdash.sh); do [ "$p" != "$$" ] && kill $p; done
for p in $(pgrep -f "lua $O/ourdash.lua"); do kill $p; done
for p in $(pgrep -f "curl -s -m"); do kill $p; done
for p in $(pgrep -f knobreader.lua); do kill $p; done
pgrep divoom_app >/dev/null || { divoom_restart & divoom_app > /dev/console & /usr/share/divoom_app/cgi-bin/run_check.sh & }
echo "stopped by hand $(date)" >> $O/dash.log
