#!/bin/sh
# Installa la dashboard sul telefono. Da lanciare sul telefono come root,
# dalla cartella che contiene questi file.
set -eu
apk add -q python3 py3-pillow font-inter font-jetbrains-mono
install -Dm644 easy_dashboard.py /usr/local/lib/easy-dashboard/easy_dashboard.py
install -Dm755 easy-dashboard.initd /etc/init.d/easy-dashboard
install -Dm644 logind-powerkey.conf /etc/elogind/logind.conf.d/50-easy-dashboard.conf
rc-update add easy-dashboard default >/dev/null
rc-service elogind restart >/dev/null 2>&1 || true
rc-service easy-dashboard restart
