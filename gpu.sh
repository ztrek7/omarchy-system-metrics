#!/usr/bin/env bash
# NVIDIA or AMD GPU utilization, used MiB and total MiB; one line, or
# "-1 -1 0" when no supported GPU telemetry is available. Never put this work
# in the core sampler.
set -uo pipefail
export LC_ALL=C

read_sysfs() {
  local raw=""
  [[ -r $1 ]] || return 1
  IFS= read -r raw 2>/dev/null <"$1" || [[ -n $raw ]] || return 1
  REPLY=${raw//[[:space:]]/}
}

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
drm_dir=${GPU_DRM_DIR:-/sys/class/drm}
amd_util=-1
amd_used_bytes=0
amd_total_bytes=0
amd_has_used=0
amd_total_complete=1
for card in "$drm_dir"/card[0-9]*; do
  [[ ${card##*/} =~ ^card[0-9]+$ ]] || continue
  device="$card/device"
  read_sysfs "$device/vendor" && [[ ${REPLY,,} == 0x1002 ]] || continue
  read_sysfs "$device/gpu_busy_percent" && [[ $REPLY =~ ^[0-9]+$ ]] || continue
  busy=$(( 10#$REPLY ))
  (( busy > amd_util )) && amd_util=$busy
  if read_sysfs "$device/mem_info_vram_used" && [[ $REPLY =~ ^[0-9]+$ ]]; then
    amd_used_bytes=$(( amd_used_bytes + 10#$REPLY ))
    amd_has_used=1
    if read_sysfs "$device/mem_info_vram_total" && [[ $REPLY =~ ^[0-9]+$ ]]; then
      amd_total_bytes=$(( amd_total_bytes + 10#$REPLY ))
    else
      amd_total_complete=0
    fi
  else
    amd_total_complete=0
  fi
done
if (( amd_util >= 0 )); then
  amd_used_mb=-1
  amd_total_mb=0
  if (( amd_has_used )); then
    amd_used_mb=$(( amd_used_bytes / 1048576 ))
    (( amd_total_complete )) && amd_total_mb=$(( amd_total_bytes / 1048576 ))
  fi
  printf '%s %s %s\n' "$amd_util" "$amd_used_mb" "$amd_total_mb"
  exit 0
fi

printf '%s\n' '-1 -1 0'
