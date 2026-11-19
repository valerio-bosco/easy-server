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
- [x] 4. Patch kernel: smp2p + remoteproc MPSS + nodo wifi in `sm6125.dtsi`, attivazione in ginkgo
- [x] 5. Pacchetto firmware ginkgo, test, iterazioni (Wi-Fi funzionante, scansione OK)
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

## Note step 4-5: Wi-Fi (funziona, 19 nov 2026)
- Patch kernel in `patches/kernel/`:
  - `0001`: in `sm6125.dtsi` rmtfs (2 MB + pagine di guardia), smp2p-mpss, remoteproc MPSS
    (`qcom,sm6125-mpss-pas` con fallback `sm6115`), nodo `wifi`; attivazione sul ginkgo con regolatori L8/L16/L17/L23.
  - `0002`: SM6125 nella tabella del pd-mapper del kernel (stessi domini di SM6115).
- Firmware: `modem.mbn` (creato da `modem.mdt` + `.bXX` con `pil-squasher`), `wlanmdsp.mbn`, `bdwlan.*`
  in un pacchetto locale `firmware-xiaomi-ginkgo` (non in git: file proprietari).
- Primo risultato: TrustZone accetta e avvia il modem, i canali GLINK/QRTR si aprono.
  Con `rmtfs` attivo crashava subito: buffer da 0x1fe000 invece di 2 MB (pagine di guardia).

### Cosa serviva (in ordine di scoperta)
1. `fastboot erase dtbo`, settori da 512 byte (vedi step 3).
2. Nodi DT modem/smp2p/wifi (patch `0001`) + SM6125 nel pd-mapper (`0002`).
3. rmtfs **sotto i 4 GiB** (`alloc-ranges`): il modem (Hexagon) usa indirizzi a 32 bit.
   Sintomo: `[RMTFS] failed to read sector 1` e crash del modem.
4. `board-2.bin` generato da `bdwlan.bin` del telefono (`scripts/make-board2.py`), in
   `/lib/firmware/updates/ath10k/WCN3990/hw1.0/` (board id `0xff`, chip `0x120`).
5. Niente `qcom,msa-fixed-perm`: su SM6125 la memoria MSA va assegnata dall'host.
   Sintomo: crash "SFR Init: wdog or kernel error suspected" dopo `cal report`.
6. Regolatori WCN3990 sempre accesi (L8 a 640 mV, L9 I/O, L16, L17, L23).
7. ath10k non deve mandare il comando "quiet mode" a WCN3990 (`0003`), patch proposta
   upstream a marzo 2026 per HL3.2. Sintomo: `err_qdi.c:1033:EX:wlan_process:...:PC=0xb0006504`.
- Firmware Wi-Fi: `WLAN.HL.3.0.2-00656` (2021). `firmware-5.bin` variante `qcm2290`
  (feature `single-chan-info-per-channel`) in `/lib/firmware/updates/...`: da verificare se serve.
- Segnale delle reti in scansione basso (-81..-93 dBm): da verificare antenna/calibrazione.

## Step 5b: connessione alla rete (RISOLTO, 19 nov 2026)
- Scansione OK, ma l'associazione fallisce: `vdev-start-response reports status error: -1`
  su qualsiasi canale/modalità (2427 MHz 11ng/11g, 5220 MHz).
- Escluso: `firmware-5.bin` (generico e `qcm2290`), MAC casuale, calibrazione (`bdwlan.bin` e `.b0e`).
- Osservazioni: `bdwlan.bin` ha il campo all'offset 36 = 0 (le altre varianti 0x20/0x60);
  service ready: `min_tx_power 0x3f max_tx_power 0x3f num_rf_chains 1 eeprom_rd 0` (paese US di default).
- Ora in uso: `board-2.bin` da `bdwlan.b0e`, `firmware-5.bin` `qcm2290` in `/lib/firmware/updates/`.

### Step 5b: tentativi sull'associazione (19 nov 2026, sera)
Sintomo invariato: `vdev-start-response reports status error: -1` per i vdev **station**.
Invece un vdev **monitor** parte senza errori sullo stesso canale: il problema è specifico
della modalità client.

Provato senza successo (patch in `patches/kernel/`, quelle `DEBUG` sono solo diagnostica):
- campi `preferred_tx/rx_streams` nel vdev start (struttura HL3) → `0005`
- DTIM e beacon interval non nulli → `0006`
- self peer per i vdev station (come il driver Android) → `0007`
- MAC inviato al firmware via QMI `WLFW_MAC_ADDR_REQ` (il firmware ha MAC 00:..:00) → `0009`
- nessuna impostazione iniziale del vdev station (`sta_bare`, debug) → `0008`
- un solo vdev (P2P disattivato), power save off, calibrazioni `bdwlan.bin`/`.b0e`.

Scoperte utili:
- Il firmware fa *regulatory offload*: manda `WMI_REG_CHAN_LIST_CC_EVENTID` (0x3A001),
  paese US, regole valide (1 per 2.4 GHz, 4 per 5 GHz).
- Manda anche `SERVICE_READY_EXT`/`EXT2` (0x4009/0x4022) e `COLD_BOOT_CAL_DATA` (0x401F),
  che ath10k ignora.
- `fw_dbglog` via WMI non produce messaggi: i log del firmware vanno probabilmente su diag.
- Configurazione Android: `vendor` (mmcblk0p85) intatta, `WCNSS_qcom_cfg.ini` copiato in `work/vendor/`.

### Soluzione (19 nov 2026, 15:50)
**Il Wi-Fi si connette**: `TIM-80970900`, 2427 MHz, IP `192.168.1.16`, Internet e DNS OK, SSH via Wi-Fi OK.

Causa: il firmware WCN3990 HL3.x rifiuta il vdev start di una station se il **peer del BSS (AP)
non esiste già**. Il driver Android lo crea prima del vdev start (`wma_add_bss_lfr2_vdev_start`
rifiuta di partire senza); ath10k lo creava dopo (mac80211 inserisce la station dopo il canale).
Fix: `0012` crea il peer del BSS (BSSID già noto a mac80211) prima del vdev start e rende
`ath10k_peer_create` idempotente.

Da fare: ripulire le patch (togliere quelle `DEBUG`, capire quali delle 0005-0009 servono davvero),
MAC stabile (ora casuale a ogni avvio), segnale debole (-80 dBm), mandare upstream.

## Stato Wi-Fi dopo la pulizia (19 nov 2026, 16:05)
Serie pulita, testata con due riavvii: connessione automatica, MAC fisso `02:15:ed:af:df:01`,
IP `192.168.1.17` stabile, firmware `firmware-5.bin` standard.

Patch kernel (`patches/kernel/`):
| # | Cosa | Upstream? |
|---|------|-----------|
| 0001 | DT SM6125: rmtfs, smp2p, modem PAS, nodo wifi; attivazione su ginkgo | sì |
| 0002 | pd-mapper: SM6125 | sì |
| 0003 | ath10k: niente "quiet mode" su WCN3990 (patch proposta a marzo 2026) | sì |
| 0004 | DT: rmtfs sotto 4 GiB, niente `msa-fixed-perm`, alimentazioni WCN3990 accese | sì |
| 0005 | ath10k: riconosce i firmware con regulatory offload (HL3.x) | sì |
| 0006 | ath10k: crea il peer del BSS prima del vdev start (HL3.x) | sì |
| 0007 | DT: MAC fisso di questo telefono | **no, solo locale** |

Non servivano (scartate, restano nel branch `experiments` di `work/kernel/linux`): campi
`preferred_tx/rx_streams`, DTIM/beacon non nulli, self peer dei client, MAC via QMI.

Patch pmaports (`patches/pmaports/`): settori 512 byte, kernel con le patch, ricetta
`firmware-xiaomi-ginkgo` (i file proprietari restano in `work/`, fuori da git).
Calibrazione in uso: `bdwlan.b0e` (`bdwlan.bin` non è stato riprovato dopo la soluzione).

## Dashboard sullo schermo (19 nov 2026)
`dashboard/easy_dashboard.py`: Python + Pillow, disegna direttamente su `/dev/fb0` ogni 5 s
(rendering 2x e riduzione per bordi morbidi), servizio OpenRC `easy-dashboard`.
- Pagine: riepilogo (ora, batteria, temperature, Wi-Fi, memoria/disco), dettagli
  (grafico temperature 2 h, rete, sistema), schermo scuro con orologio che si sposta.
- Tasti: volume su/giù cambiano pagina, accensione oscura/riaccende.
  `elogind` è configurato per ignorare il tasto di accensione (prima spegneva il telefono).
- Dati: ADC del PMI632 (tensione batteria, ingresso USB), zone termiche `pm6125`/`pmi632`
  (non ci sono sensori CPU), `iw`/`ip` per il Wi-Fi. Percentuale batteria stimata dalla tensione.
- Anteprima sul PC: `python3 dashboard/easy_dashboard.py --fake --page 0 --png out.png`
  (font in `work/fonts`). Installazione: copiare `dashboard/` sul telefono e lanciare `install.sh`.
- Limiti: luminosità non regolabile (manca il driver del pannello), niente touch.
- **Da sistemare:** i tasti fisici non cambiano pagina (segnalato il 19 nov 2026, non ancora indagato).

## Step 6: servizi (dal 19 nov 2026)
Configurazione salvata in `server/etc/`.
- **Sicurezza:** SSH solo con chiave (`sshd-easy.conf` → `/etc/ssh/sshd_config.d/10-easy.conf`).
  Password `easy-temp` ancora attiva per `sudo`: da cambiare a fine lavori (scelta dell'utente).
  Firewall nftables di Nura attivo (input drop di default).
- **Tailscale:** `easy-server` = `100.67.184.42`, avvio automatico; il firewall accetta tutto
  da `tailscale0` (`nftables-tailscale.nft` → `/etc/nftables.d/60_tailscale.nft`).
- **AdGuard Home:** pannello `http://easy-server` / `http://192.168.1.17` (porta 80), DNS sulla 53.
  Verificato: `doubleclick.net` → `0.0.0.0`, siti normali OK, sia da LAN sia da Tailscale.
  In Tailscale il nameserver è `100.67.184.42` (override del DNS locale): il PC lo usa già.
  Firewall: `nftables-adguard.nft` → `/etc/nftables.d/61_adguard.nft` (porte 80/3000 su wlan).
  Non blocca la pubblicità di YouTube (stessi server dei video).
- **File/sincronizzazione:** scartato dall'utente (niente backup sul server).

## Stato: IN PAUSA (19 nov 2026)
Funziona: Nura con Wi-Fi (`192.168.1.17`, MAC fisso), dashboard sullo schermo, SSH solo chiave,
Tailscale (`easy-server` / `100.67.184.42`), AdGuard Home.

Da fare quando si riprende:
- **cambiare la password `easy-temp`** (serve a `sudo`): `ssh -t easy@easy-server passwd`
- tasti fisici della dashboard che non rispondono
- batteria sempre al 100% (presa smart o driver del caricatore)
- segnale Wi-Fi debole (-73..-83 dBm), provare la calibrazione `bdwlan.bin`
- mandare upstream le patch `0001`-`0006` (kernel) e `0001` (pmaports)
- domotica / bot Telegram / sito: rimandati dall'utente

## Ora e DNS all'avvio (corretto il 19 nov 2026)
Dopo uno spegnimento l'orologio ripartiva dal 1970 (l'RTC `pm8xxx` non è utilizzabile) e il DNS
del telefono lo gestiva Tailscale: senza ora giusta Tailscale non si collega (certificati "non
ancora validi"), senza Tailscale niente DNS, senza DNS `chrony` non sincronizza l'ora. Correzioni:
- `tailscale set --accept-dns=false`: il server usa il DNS del router, non sé stesso.
- `/etc/resolv.conf` → link a `/run/NetworkManager/resolv.conf` (prima restava vuoto).
- `swclock` al posto di `hwclock` (runlevel boot): salva l'ora allo spegnimento e la rilegge all'avvio.
- `chrony` ha già `makestep 1 -1`: corregge subito anche salti grandi.
