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

# AMD fallback (amdgpu driver, vendor 0x1002): read sysfs directly, no tools
# needed. With several GPUs, report the busiest one's utilization and the
# summed memory, so one line still describes all of them.
amd_util=-1
amd_used_bytes=0
amd_total_bytes=0
for device in /sys/class/drm/card[0-9]*/device; do
  [[ -r $device/vendor && $(<"$device/vendor") == 0x1002 ]] || continue
  [[ -r $device/gpu_busy_percent ]] || continue
  busy=$(<"$device/gpu_busy_percent")
  [[ $busy =~ ^[0-9]+$ ]] || continue
  (( busy > amd_util )) && amd_util=$busy
  used=$(<"$device/mem_info_vram_used") 2>/dev/null || used=0
  total=$(<"$device/mem_info_vram_total") 2>/dev/null || total=0
  [[ $used =~ ^[0-9]+$ ]] && amd_used_bytes=$(( amd_used_bytes + used ))
  [[ $total =~ ^[0-9]+$ ]] && amd_total_bytes=$(( amd_total_bytes + total ))
done
if (( amd_util >= 0 )); then
  printf '%s %s %s\n' "$amd_util" "$(( amd_used_bytes / 1048576 ))" "$(( amd_total_bytes / 1048576 ))"
  exit 0
fi

printf '%s\n' '-1 -1 0'
