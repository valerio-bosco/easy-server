#!/bin/sh
# Installa /tmp/ginkgo.dtb, rigenera boot.img, lo scrive su "boot" e riavvia
set -e
cp /tmp/ginkgo.dtb /boot/dtbs/qcom/sm6125-xiaomi-ginkgo.dtb
mkinitfs >/dev/null 2>&1
cmp /tmp/ginkgo.dtb /boot/sm6125-xiaomi-ginkgo.dtb
S=$(stat -c %s /boot/boot.img)
dd if=/boot/boot.img of=/dev/disk/by-partlabel/boot bs=1M conv=fsync 2>/dev/null
cmp -n $S /boot/boot.img /dev/disk/by-partlabel/boot && echo VERIFIED
(sleep 1; reboot) >/dev/null 2>&1 &
