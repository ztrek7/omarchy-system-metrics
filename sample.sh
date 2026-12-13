#!/usr/bin/env bash
# One metrics sample for the io.github.ztrek7.system-metrics bar widget, printed as a single
# space-separated line. Counters are emitted raw; the widget differences
# consecutive samples into rates and percentages.
#
# Only builtin reads of /proc and /sys. Optional GPU telemetry runs separately.
# Fields: cpuTotal cpuIdle memTotalKb memAvailKb rxBytes txBytes
#         reserved reserved reserved clockSeconds iface
# Preserve the former GPU slots for consumers of the 11-field format.
# iface is "-" when no counters are available; the byte counters then are 0.

set -uo pipefail

iface="${1-}"

# The interface carrying the default route, lowest metric wins. tailscale0
# and a wired link can both hold one, and the lowest metric is the one the
# traffic a user thinks of as "the network" actually leaves by.
if [[ -z $iface ]]; then
  best=""
  while read -r dev dest _ _ _ _ metric mask _; do
    [[ $dest == 00000000 && $mask == 00000000 ]] || continue
    if [[ -z $best || $metric -lt $best ]]; then
      best=$metric
      iface=$dev
    fi
  done </proc/net/route
fi

read -r _ user nice system idle iowait irq softirq steal _ </proc/stat
cpuTotal=$((user + nice + system + idle + iowait + irq + softirq + steal))
cpuIdle=$((idle + iowait))

memTotal=0
memAvail=0
while read -r key value _; do
  case $key in
    MemTotal:) memTotal=$value ;;
    MemAvailable:)
      memAvail=$value
      break
      ;;
  esac
done </proc/meminfo

if [[ -z $iface || $iface == */* || $iface == *[[:space:]]* ]] ||
   ! read -r rx 2>/dev/null <"/sys/class/net/$iface/statistics/rx_bytes" ||
   ! read -r tx 2>/dev/null <"/sys/class/net/$iface/statistics/tx_bytes"; then
  iface=""
  rx=0
  tx=0
fi

printf '%s %s %s %s %s %s -1 -1 0 %s %s\n' \
  "$cpuTotal" "$cpuIdle" "$memTotal" "$memAvail" "$rx" "$tx" \
  "${EPOCHREALTIME/,/.}" "${iface:--}"
