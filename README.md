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

## Step
- [ ] 0. Decidere la strada (Nura su ginkgo vs alternative)
