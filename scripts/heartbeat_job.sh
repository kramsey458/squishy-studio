#!/usr/bin/env bash
# A job that does nothing but prove it stays alive. Used for the ten-minute
# detached-job proof of the build specification (section 3).
#
#   bash scripts/heartbeat_job.sh [seconds, default 600]
set -u
TOTAL="${1:-600}"
START=$(date +%s)
echo "heartbeat job: $TOTAL s, pid $$, uptime $(cut -d' ' -f1 /proc/uptime) s"
while true; do
  NOW=$(date +%s)
  ELAPSED=$((NOW - START))
  echo "t=${ELAPSED}s utc=$(date -u +%H:%M:%S) uptime=$(cut -d' ' -f1 /proc/uptime)"
  if [ "$ELAPSED" -ge "$TOTAL" ]; then
    break
  fi
  sleep 10
done
echo "heartbeat job complete after ${ELAPSED}s"
