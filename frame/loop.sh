#!/bin/sh
# Our own small agent on the frame (added 26 Dec 2026). Writes a heartbeat; runs /userdata/ours/cmd.sh once when one is pushed.
D=/userdata/ours
while true; do
  date > $D/heartbeat.txt
  if [ -f $D/cmd.sh ]; then sh $D/cmd.sh > $D/cmd.out 2>&1; mv $D/cmd.sh $D/cmd.done; fi
  sleep 5
done