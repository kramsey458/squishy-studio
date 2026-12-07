#!/usr/bin/env bash
# The gate of M1 item A: sim_p99 at the pace of play (one frame every 16.67 ms)
# with the keep-warm rule of the game, and the first hit after 5 s of rest.
# Three runs for each valid preset and for T2 and T3, each in a process of
# its own. A run that exists is not run again (delete its file to repeat it).
#
#   source scripts/env.sh && bash scripts/m1_pace_gate.sh [rule] [prefix] [option of m1_measure.py]
#
# With the option --analytic the runs use the solver of the game (analytic
# room, kinematic box).
#
# Then: python scripts/m1_report.py pace --prefix gate
set -u
rule="${1:-warm}"
prefix="${2:-gate}"
option="${3:-}"
status=0
# One flag for the whole series: each run leaves runs/BENCH_ACTIVE fresh for the next one, and the series
# removes it at its end, so that the training gets the GPU back then and not twelve times in between.
trap 'rm -f runs/BENCH_ACTIVE' EXIT
for run in 1 2 3; do
  for preset in jelly gummy; do
    for test in T2 T3; do
      name="${prefix}_${preset}_${test}_r${run}"
      if [ -f "runs/m1/${name}.json" ]; then
        continue
      fi
      python scripts/m1_measure.py pace --preset "$preset" --test "$test" --rules "$rule" \
        --wait-clean 3600 --leave-flag --name "$name" $option || status=$?
      if [ "$status" -ne 0 ]; then
        echo "stopped at ${name} with exit code ${status}"
        exit "$status"
      fi
    done
  done
done
exit 0
