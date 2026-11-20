# easy-server — handoff for Claude

Redmi Note 8 (`ginkgo`, SM6125) running **Nura** (postmarketOS renamed in Sept 2026, domains
`nura.eco`, `gitlab.nura.eco`) as a home server. Companion project: `~/Projects/attaccateARR`
(the *arr/NAS stack deployed on this phone — read its CLAUDE.md too).
Human-facing notes (Italian, chronological): `README.md`. This file is the operational summary.

## Working with this user
- Chat in **Italian**, short and plain; explain jargon in one line; no toy examples/analogies.
- **Conventional Commits in English** (`type(scope): description`), end with the Co-Authored-By line.
- Step by step; give a recommendation, ask only for real decisions.
- Never print secrets (passwords, PSKs, API keys) in output. Read them from files inside commands.
- Destructive/irreversible actions (wiping, `rm -rf` of configs, flashing) → ask first. The harness
  classifier also blocks: passwordless sudo, `rm -rf` of service configs.
- User's `!` shell has **no TTY**: anything needing a password/passphrase must be run by the user in
  a normal terminal.
- Ideas the user parked: Tailscale GUI on the NixOS/Hyprland PC; domotica / Telegram bot / website.

## Access
| Path | Address | Notes |
|------|---------|-------|
| Wi-Fi (normal) | `192.168.1.17` | fixed MAC `02:15:ed:af:df:01` → stable DHCP lease |
| Tailscale | `100.67.184.42` / `easy-server` | MagicDNS name works from tailnet devices |
| USB (cable to PC) | `172.16.42.1` (PC side `172.16.42.2`) | always available while cabled |

- Claude: `EASY_HOST=192.168.1.17 scripts/ssh '<cmd>'` (project key `work/ssh/id_ed25519`, no
  passphrase; known_hosts in `work/ssh/known_hosts`). Default host is the USB IP.
- sudo: `echo easy-temp | sudo -S ...` — user chose to keep password `easy-temp` until the end
  (he changes it himself later). SSH is key-only (`server/etc/sshd-easy.conf`).
- User: `ssh easy@easy-server` with his own key (has a passphrase).
- Copy files: `scp -i work/ssh/id_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=work/ssh/known_hosts ...`
- Phone `/tmp` is a tmpfs: wiped on reboot. No `curl` on the phone (use Python urllib).

## Repo layout
| Path | Content |
|------|---------|
| `scripts/pmb` | pmbootstrap 3.12 inside a privileged Alpine-edge Docker container (`docker/Dockerfile`); host sudo needs a TTY, so this avoids it |
| `scripts/ssh` | SSH helper (see Access) |
| `scripts/backup-firmware.sh` | dumps persist/modemst/fsg/fsc/modem/dsp/bluetooth/boot/dtbo/vbmeta |
| `scripts/make-board2.py` | builds ath10k `board-2.bin` from a `bdwlan.*` file |
| `scripts/flash-dtb-on-phone.sh` | on the phone: install `/tmp/ginkgo.dtb`, mkinitfs, dd boot.img to `boot`, reboot |
| `dashboard/` | framebuffer dashboard (Python+Pillow), OpenRC service, installer, previews |
| `server/etc/` | sshd, nftables (tailscale, adguard) snippets |
| `patches/kernel/` | 7-patch kernel series (see below) |
| `patches/pmaports/` | 3 pmaports commits (device fix, kernel pkg, firmware pkg recipe w/o blobs) |
| `backups/` (gitignored) | `20261119-124057/`: original partitions (IMEI, calibration!) — keep private |
| `work/` (gitignored) | pmbootstrap workdir + config, kernel git tree, firmware, keys, fonts, debug, previews |

Inside `work/`:
- `work/config/pmbootstrap_v3.cfg`: device xiaomi-ginkgo, channel edge, UI console, **OpenRC**
  (systemd-edge was broken), user `easy`, hostname `easy-server`, ssh_key_glob `/project/work/ssh/*.pub`.
- `work/pmbootstrap/cache_git/pmaports`: branch **`easy-server`** (3 local commits). Kernel pkg
  `device/testing/linux-nura-qcom-sm61x5` **pkgrel=14**; `firmware-xiaomi-ginkgo` **pkgrel=1**
  (local blobs: modem.mbn, wlanmdsp.mbn, bdwlan.tar, board-2.bin — never commit blobs).
- `work/kernel/linux`: kernel source (v7.2.3-r0 tarball) as git; branch **`clean`** = current series,
  `experiments` = all failed WiFi attempts (keep for reference), `master` = base.
- `work/firmware/raw` (bdwlan.*, modem.*), `work/firmware/out` (modem.mbn, board-2.bin), `work/firmware/lf` (linux-firmware fw5 variants).
- `work/vendor/WCNSS_qcom_cfg.ini`: Android WiFi config (from vendor partition, mmcblk0p85, intact).

## Build & flash workflows
**Kernel change** (≈2 min with ccache):
1. edit + commit in `work/kernel/linux` (branch `clean`)
2. `git format-patch -7 -o <pmaports>/device/testing/linux-nura-qcom-sm61x5` (delete old patches first),
   update `source=` list, bump `pkgrel`, `scripts/pmb checksum linux-nura-qcom-sm61x5`
3. `scripts/pmb build --arch aarch64 linux-nura-qcom-sm61x5`
4. scp `work/pmbootstrap/packages/edge/aarch64/linux-nura-qcom-sm61x5-7.2.3-rN.apk` → phone `/tmp`,
   `apk add --allow-untrusted --no-network /tmp/k.apk` (regenerates `/boot/boot.img`)
5. `dd if=/boot/boot.img of=/dev/disk/by-partlabel/boot bs=1M conv=fsync`, `cmp`, reboot
6. copy the patches to `patches/kernel/`, commit both repos.
**DTB-only change**: compile with `cpp` + `dtc` (nix-shell -p gcc dtc) from
`arch/arm64/boot/dts/qcom`, scp to `/tmp/ginkgo.dtb` + `scripts/flash-dtb-on-phone.sh`, run it.
**Full reinstall** (wipes rootfs; needs user to put phone in fastboot = power + vol-down):
`scripts/pmb -y install --password easy-temp`, then
`fastboot -S 256M flash userdata <work>/chroot_native/home/pmos/rootfs/xiaomi-ginkgo.img`
(plain flash_rootfs hit "download size more than max"), flash `boot`, `fastboot reboot`.
`fastboot boot` does NOT work on ginkgo. `dtbo` must stay **erased** (done once). After a
reinstall: re-add Tailscale/AdGuard/Docker/etc. (attaccateARR `deploy.sh setup` covers its part).

## Kernel patch series (`patches/kernel/`, branch `clean`)
1. `0001` SM6125 DT: rmtfs, smp2p-mpss, MPSS PAS remoteproc (`qcom,sm6125-mpss-pas` + sm6115 fallback, binding updated), `wifi@c800000`; ginkgo enables them.
2. `0002` pd-mapper: SM6125 = SM6115 domains.
3. `0003` ath10k: skip quiet-mode WMI on WCN3990 (HL3.x fw crashes: `err_qdi.c:1033 ... PC=0xb0006504`).
4. `0004` DT: rmtfs `alloc-ranges` below 4 GiB (Hexagon is 32-bit), drop `qcom,msa-fixed-perm`, WCN3990 supplies always-on (L8 640 mV, L9 I/O, L16, L17, L23).
5. `0005` ath10k: detect regulatory-offload firmware (`WMI_REG_CHAN_LIST_CC_EVENTID` 0x3a001) → `ar->wmi.reg_offload`.
6. `0006` ath10k: create the **BSS peer before STA vdev start** (the real association fix: HL3.x fw returns vdev-start status -1 otherwise; monitor vdevs were fine).
7. `0007` **LOCAL only**: `local-mac-address` for this phone.
0001–0006 are upstreamable (not sent yet). pmaports `0001` (512-byte sectors; pkg had 4096 = UFS) too.
Firmware: modem `WLAN.HL.3.0.2-00656`; BDF = `bdwlan.b0e` (bdwlan.bin looked like a placeholder, offset 36 = 0);
board name `bus=snoc,qmi-board-id=ff,qmi-chip-id=120,variant=xiaomi_ginkgo`. Downstream refs that helped:
`LineageOS/android_kernel_xiaomi_sm6125` branch `lineage-23.0` (fw-api `wmi_unified.h`, qcacld `wma_dev_if.c`).

## What runs on the phone (OpenRC, all start at boot)
networkmanager (Wi-Fi `TIM-80970900`, saved), nftables, sshd, rmtfs, tqftpserv, chronyd,
tailscale, adguardhome, samba, docker (+12 containers of attaccateARR), easy-dashboard.
- Firewall snippets in `/etc/nftables.d/`: `60_tailscale` (accept all on tailscale0), `61_adguard`
  (80/3000 on wlan), `62_arr` (from attaccateARR). Default input policy drop.
- **Tailscale `accept-dns=false`** on the phone; `/etc/resolv.conf` → symlink to
  `/run/NetworkManager/resolv.conf` (router 192.168.1.1). **`swclock`** replaces `hwclock` in boot
  runlevel (RTC unusable; clock used to restart at 1970 → TLS fails → Tailscale can't log in → deadlock).
- AdGuard Home: UI `:80`, DNS `:53`, config `/var/lib/adguardhome/AdGuardHome.yaml`
  (querylog 90d, stats 1d). It is the **only** Tailscale nameserver (`100.67.184.42`) → when the
  phone is off, tailnet devices may lose DNS. Fallback `1.1.1.1` in the Tailscale admin console:
  suggested, **user must do it** (no admin access for Claude) — check if done.
- elogind: `HandlePowerKey=ignore`, `HandlePowerKeyLongPress=ignore` (`/etc/elogind/logind.conf.d/50-easy-dashboard.conf`).
- Dashboard: `/usr/local/lib/easy-dashboard/easy_dashboard.py`, service `easy-dashboard`, draws to
  `/dev/fb0` every 5 s. Preview on PC: `python3 dashboard/easy_dashboard.py --fake --page 0 --png out.png`
  (nix-shell with pillow; fonts in `work/fonts`). Screenshot of the real screen: read `/dev/fb0`
  (1080x2340, stride 4320, BGRX).

## Known limits / open issues
- **`poweroff` halts Linux but power is not cut** (no PMIC power-off in mainline); user then long-presses power.
  Shut down: `ssh -t easy@easy-server sudo poweroff`, wait ~30 s, then hold power. Plugging the
  charger into an off phone shows the charge animation, it does not boot.
- Dashboard **hardware keys don't work** (not investigated). Brightness not controllable, no touch.
- No battery/charger driver: battery sits at ~100% (4.39 V). Readable via IIO ADC
  `pmic@2:adc` (`in_voltage_vbat_sns_input`, `usb_in_*`, `chg_temp`). No CPU thermal zones
  (only `pm6125-thermal`, `pmi632-thermal`).
- Wi-Fi signal: good next to the router (-55 dBm, 5 GHz, 433 Mbit/s), weak elsewhere.
- PC USB port sometimes drops the phone in fastboot → replug / other port.

## Next steps (agreed order)
1. attaccateARR plan items 5–7 (see its CLAUDE.md): NAS status on the phone dashboard, update
   notifications (Diun, notify-only) + config backup to the PC, Telegram bot.
2. Optional, offered: power-key long press → clean poweroff; fix dashboard keys; PMIC power-off in kernel.
3. Change sudo password at the end (user), upstream patches, charging limit (smart plug or driver).

## Tool/environment gotchas
- Python reading untrusted data: `python3 -I`; for nix packages use
  `nix-shell -p "python3.withPackages(p: [p.pillow])"` (plain `-p python3Packages.x` + `-I` loses PYTHONPATH).
- Don't chain long `sleep`s: use `until <cond>; do sleep N; done` loops or background tasks.
- `ping` from Claude's shell fails (sandbox); test with TCP (`/dev/tcp`) or curl instead.
- Headless screenshots: `nix-shell -p chromium --run 'chromium --headless=new --no-sandbox --screenshot=... URL'`.
