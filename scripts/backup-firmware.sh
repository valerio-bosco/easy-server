#!/usr/bin/env bash
# Backup delle partizioni firmware del telefono (serve "Debug con root" attivo).
# Uso: nix-shell --run scripts/backup-firmware.sh
set -euo pipefail

# persist* = calibrazione Wi-Fi/sensori (insostituibile)
# modem*, fsg, fsc = IMEI e configurazione radio (insostituibili)
# modem, dsp, bluetooth = firmware da cui estrarremo i file per Nura
PARTS=(persist persistbak modemst1 modemst2 fsg fsc modem dsp bluetooth boot dtbo vbmeta)

out="backups/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$out"

adb root >/dev/null
adb wait-for-device
[ "$(adb shell id -u)" = "0" ] || { echo "adb non è root: attiva 'Debug con root'"; exit 1; }

adb shell getprop ro.lineage.version > "$out/lineage-version.txt"
adb shell ls -l /dev/block/by-name/ > "$out/partitions.txt"

for p in "${PARTS[@]}"; do
  if adb shell "[ -e /dev/block/by-name/$p ]"; then
    echo "-> $p"
    adb exec-out "dd if=/dev/block/by-name/$p bs=1M 2>/dev/null" > "$out/$p.img"
  else
    echo "   $p non esiste, salto"
  fi
done

(cd "$out" && sha256sum ./*.img > SHA256SUMS)
echo "Backup in $out"
