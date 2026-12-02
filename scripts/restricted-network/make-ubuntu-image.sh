#!/usr/bin/env bash
# Build ubuntu:24.04 from the official archive (no registry access needed).
# Usage: sudo ./make-ubuntu-image.sh [extra-ca.crt ...]
set -euo pipefail
ROOT="$(mktemp -d)"
apt-get install -y -q debootstrap >/dev/null
debootstrap --variant=minbase --include=ca-certificates noble "$ROOT" http://archive.ubuntu.com/ubuntu/
cat > "$ROOT/etc/apt/sources.list.d/ubuntu.sources" <<'SRC'
Types: deb
URIs: http://archive.ubuntu.com/ubuntu/
Suites: noble noble-updates noble-backports
Components: main universe restricted multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg

Types: deb
URIs: http://security.ubuntu.com/ubuntu/
Suites: noble-security
Components: main universe restricted multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
SRC
: > "$ROOT/etc/apt/sources.list"
for ca in "$@"; do cp "$ca" "$ROOT/usr/local/share/ca-certificates/"; done
chroot "$ROOT" update-ca-certificates >/dev/null
rm -rf "$ROOT"/var/lib/apt/lists/* "$ROOT"/var/cache/apt/archives/*.deb
tar -C "$ROOT" -c . | docker import \
  --change 'ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin' \
  --change 'ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt' \
  --change 'ENV REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt' \
  --change 'ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt' \
  --change 'CMD ["/bin/bash"]' - ubuntu:24.04
rm -rf "$ROOT"
