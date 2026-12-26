#!/bin/sh
# Started at power-on by rc.local. Runs our dashboard unless it is switched off (dash.disabled) or not wanted (no dash.enabled).
O=/userdata/ours
[ -f $O/dash.enabled ] && [ ! -f $O/dash.disabled ] && sh $O/ourdash.sh
