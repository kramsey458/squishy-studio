#!/usr/bin/env bash
# Foreground command of a detached job. scripts/run_detached.ps1 starts one
# wsl.exe process per job and that process runs this file. Do not call it with
# nohup or "&": WSL may stop a distribution that has no attached wsl.exe.
#
#   bash scripts/job_entry.sh <job name>
#
# The job's command is runs/jobs/<name>/command.sh. Output goes to
# runs/jobs/<name>/log.txt. A heartbeat file is touched every 15 s and the
# exit code is written at the end.
set -u

NAME="${1:?job name}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/env.sh
source "$HERE/env.sh"
cd "$SQUISHY_ROOT" || exit 97

JOB="runs/jobs/$NAME"
if [ ! -f "$JOB/command.sh" ]; then
  echo "no command file for job $NAME" >&2
  exit 98
fi

rm -f "$JOB/exit_code" "$JOB/finished"
date -u +%Y-%m-%dT%H:%M:%SZ > "$JOB/started"

(
  while true; do
    date -u +%Y-%m-%dT%H:%M:%SZ > "$JOB/heartbeat"
    sleep 15
  done
) &
HEARTBEAT_PID=$!

{
  echo "=== job $NAME started $(cat "$JOB/started") ==="
  bash "$JOB/command.sh"
  CODE=$?
  echo "=== job $NAME exit $CODE at $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
  echo "$CODE" > "$JOB/exit_code"
} >> "$JOB/log.txt" 2>&1

kill "$HEARTBEAT_PID" 2>/dev/null
date -u +%Y-%m-%dT%H:%M:%SZ > "$JOB/finished"
exit "$(cat "$JOB/exit_code" 2>/dev/null || echo 99)"
