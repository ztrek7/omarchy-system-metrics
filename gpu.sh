#!/usr/bin/env bash
# NVIDIA utilization, used MiB and total MiB; one line, or "-1 -1 0"
# when the query isn't available. Never put this work in the core sampler.
set -uo pipefail
export LC_ALL=C

if command -v nvidia-smi >/dev/null 2>&1 &&
   sample=$(timeout --kill-after=1s 2s nvidia-smi \
       --query-gpu=utilization.gpu,memory.used,memory.total \
       --format=csv,noheader,nounits 2>/dev/null); then
  # Keep the first GPU, matching the original read behavior.
  IFS=',' read -r util used total <<<"${sample%%$'\n'*}"
  util=${util//[[:space:]]/}
  used=${used//[[:space:]]/}
  total=${total//[[:space:]]/}
  if [[ $util =~ ^[0-9]+$ ]]; then
    [[ $used =~ ^[0-9]+$ ]] || used=-1
    [[ $total =~ ^[0-9]+$ ]] || total=0
    printf '%s %s %s\n' "$util" "$used" "$total"
    exit 0
  fi
fi
printf '%s\n' '-1 -1 0'
