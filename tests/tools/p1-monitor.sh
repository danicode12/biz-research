#!/bin/sh
# Usage: start it with the Bash tool's run_in_background (no `&`): sh tests/tools/p1-monitor.sh research/p1.log
# Logs time, the claude process's RSS (KB) and CPU, the load average and memory pressure every 10 s until it exits.
# The Bash tool runs commands under a shell, so walk up to the nearest claude ancestor.
CPID=$PPID
while [ "${CPID:-1}" -gt 1 ] && [ "$(basename "$(ps -p "$CPID" -o comm=)")" != claude ]; do CPID=$(ps -o ppid= -p "$CPID" | tr -d ' '); done
[ "${CPID:-1}" -gt 1 ] || { echo "no claude ancestor"; exit 1; }
echo "monitoring claude $CPID; stop with: kill $$"
while kill -0 "$CPID" 2>/dev/null; do
  echo "$(date +%H:%M:%S) $(ps -o rss=,pcpu= -p "$CPID") $(sysctl -n vm.loadavg) $(memory_pressure | tail -1)" >> "$1"
  sleep 10
done
