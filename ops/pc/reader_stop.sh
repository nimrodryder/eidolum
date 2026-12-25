#!/bin/bash
# Stop the YouTube reader on the collection PC and keep it off.
#
#   bash ops/pc/reader_stop.sh
#
# The two off switches stop only the reader's keepers (they will not start it
# again). The reader itself keeps running until it is told to stop, so this
# also sends it the normal stop signal by its process id (it finishes the
# video it is on) and waits until it is gone. Nothing is deleted.
OPS="$HOME/eidolum-ops"
reader_pids() {  # the reader itself (python), never a shell that only names it
  for p in $(pgrep -f cc_recover_classifier_errors.py); do
    case "$(ps -o comm= -p "$p" 2>/dev/null)" in python*) echo "$p" ;; esac
  done
}
touch "$OPS/recovery.disabled" "$OPS/recovery_watchdog.stop"
echo "off switches set: the keepers stop within about 90 seconds and will not start the reader"
pids="$(reader_pids | tr '\n' ' ')"
if [ -z "$pids" ]; then
  echo "no reader process is running"
  exit 0
fi
echo "stop signal to the reader, process id: $pids"
kill -TERM $pids 2>/dev/null
waited=0
while [ -n "$(reader_pids)" ] && [ "$waited" -lt "${READER_STOP_WAIT_S:-180}" ]; do
  sleep 3; waited=$((waited + 3))
done
left="$(reader_pids | tr '\n' ' ')"
if [ -z "$left" ]; then
  echo "the reader is gone (after $waited s)"
else
  echo "STILL RUNNING after $waited s, process id: $left (it is finishing a video; check again)"
  exit 1
fi
