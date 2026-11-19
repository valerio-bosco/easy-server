# Container per pmbootstrap: root disponibile senza password (via sudo NOPASSWD)
FROM alpine:edge

RUN apk add --no-cache pmbootstrap git sudo openssl util-linux multipath-tools \
        android-tools bash coreutils

# pmbootstrap rifiuta di girare come root: utente normale con stesso uid dell'host
ARG UID=1000
RUN adduser -D -u ${UID} pmos \
 && echo 'pmos ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/pmos

USER pmos
WORKDIR /home/pmos
