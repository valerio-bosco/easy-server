# easy-server

Xiaomi Redmi Note 8 (`ginkgo`, Snapdragon 665 / SM6125) trasformato in un piccolo server domestico con Linux vero, senza Termux.

## Stato attuale del telefono
- Bootloader sbloccato, LineageOS installato.

## Ricerca (19 nov 2026)
- postmarketOS si è rinominato **Nura** (sett. 2026): sito `nura.eco`, wiki `wiki.nura.eco`, sorgenti `gitlab.nura.eco`.
  Il tool di installazione è ancora `pmbootstrap`.
- Pacchetto `device-xiaomi-ginkgo` presente in `pmaports/device/testing` (categoria "testing" = sperimentale).
- Kernel: `linux-nura-qcom-sm61x5` 7.2.3, quasi mainline.
- Il devicetree del ginkgo abilita solo: USB, eMMC, microSD, tasti, vibrazione, display "framebuffer" lasciato dal bootloader.
- **Wi-Fi NON abilitato** (niente remoteproc/wifi nel devicetree, nessun pacchetto firmware per ginkgo).
- **Ricarica**: nessun driver del caricatore abilitato → da verificare se ricarica comunque.

## Problema da decidere
Senza Wi-Fi il telefono ha rete solo via USB (collegato al PC, oppure adattatore USB-Ethernet).

## Perché il Wi-Fi non c'è (analisi del kernel sm61x5-mainline)
- Il Wi-Fi (chip WCN3990, driver `ath10k_snoc`) dipende dal processore del modem (MPSS),
  che va avviato dal kernel tramite "remoteproc".
- In `sm6125.dtsi` mancano proprio i nodi: `smp2p-mpss`, `remoteproc_mpss`, `wifi`.
  Le aree di memoria (`modem_mem`, `wlan_msa_mem`) invece ci sono già.
- Il chip "cugino" **SM6115** ha tutto in mainline (`qcom,sm6115-mpss-pas` + `wifi@c800000`): è il nostro modello da copiare.
- Non risultano patch pubbliche per SM6125: nessuno ci sta lavorando.

## Piano
- [x] 0. Strada scelta: abilitare noi il Wi-Fi su Nura
- [x] 1. Strumenti sul PC (NixOS): `android-tools` (adb/fastboot), `pmbootstrap`
- [x] 2. Confermare codename + backup partizioni firmware dal telefono (modem, persist, bluetooth, dsp)
- [x] 3. Build Nura per ginkgo, flash e SSH via USB
- [ ] 4. Patch kernel: smp2p + remoteproc MPSS + nodo wifi in `sm6125.dtsi`, attivazione in ginkgo
- [ ] 5. Pacchetto firmware ginkgo, test, iterazioni
- [ ] 6. Install definitiva + servizi del server
- [ ] 7. (Opzionale) mandare le patch upstream

## Note step 2 (19 nov 2026)
- Codename `ginkgo` confermato, LineageOS 24.0 nightly.
- Backup in `backups/` (escluso da git: contiene IMEI). Checksum verificati sul telefono per persist, modemst1, fsg.
- La partizione `modem` (FAT) contiene tutto il necessario per il Wi-Fi: `modem.mdt`/`modem.bXX`,
  `wlanmdsp.mbn`, `bdwlan.*` (calibrazione scheda). Bonus: `adsp`, `cdsp`, `venus` (audio, DSP, video).

## Note step 3 (19 nov 2026)
- `pmbootstrap` gira in Docker (`scripts/pmb`), perché qui `sudo` chiede la password.
- Gestore dei servizi: OpenRC (i pacchetti di systemd-edge oggi sono rotti).
- `fastboot boot` sul ginkgo non funziona: il kernel va scritto nella partizione `boot`.
- Va svuotata `dtbo` (`fastboot erase dtbo`): le patch di LineageOS fanno scartare al bootloader il devicetree mainline.
- Bug nel pacchetto `device-xiaomi-ginkgo`: settori da 4096 byte (giusti per UFS), ma il Note 8 ha eMMC da 512.
  Patch in `patches/pmaports/` (da mandare upstream).
- Accesso: `scripts/ssh` (chiave del progetto in `work/ssh/`), oppure `ssh easy@172.16.42.1`.
- Il sistema non vede la batteria: c'è solo `tcpm-source-psy` (controller USB-C).
- Il modello è da 4 GB di RAM; la root ha 47 GB.

## Note step 4: Wi-Fi (in corso)
- Patch kernel in `patches/kernel/`:
  - `0001`: in `sm6125.dtsi` rmtfs (2 MB + pagine di guardia), smp2p-mpss, remoteproc MPSS
    (`qcom,sm6125-mpss-pas` con fallback `sm6115`), nodo `wifi`; attivazione sul ginkgo con regolatori L8/L16/L17/L23.
  - `0002`: SM6125 nella tabella del pd-mapper del kernel (stessi domini di SM6115).
- Firmware: `modem.mbn` (creato da `modem.mdt` + `.bXX` con `pil-squasher`), `wlanmdsp.mbn`, `bdwlan.*`
  in un pacchetto locale `firmware-xiaomi-ginkgo` (non in git: file proprietari).
- Primo risultato: TrustZone accetta e avvia il modem, i canali GLINK/QRTR si aprono.
  Con `rmtfs` attivo crashava subito: buffer da 0x1fe000 invece di 2 MB (pagine di guardia).
