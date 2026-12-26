#!/bin/sh
# Usage: play.sh NAME  - plays /userdata/ours/sounds/NAME.wav, never longer than 9 seconds.
exec aplay -q -d 9 /userdata/ours/sounds/$1.wav
