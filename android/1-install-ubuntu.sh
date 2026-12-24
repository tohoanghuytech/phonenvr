#!/system/bin/sh
# STEP 1: install Ubuntu 24.04 (chroot) into /data/local/ubuntu. Needs a rooted arm64 phone and Termux:
#   pkg install tsu curl tar && tsu
#   sh 1-install-ubuntu.sh
set -e
export PATH=/data/data/com.termux/files/usr/bin:/system/bin:$PATH
SRC=$(cd "$(dirname "$0")" && pwd)
D=/data/local/phonenvr
R=/data/local/ubuntu
BASE=https://cdimage.ubuntu.com/ubuntu-base/releases/24.04/release

[ "$(id -u)" = 0 ] || { echo "Root is required: run 'tsu' first"; exit 1; }
[ "$(uname -m)" = aarch64 ] || { echo "This phone is $(uname -m); a 64-bit ARM (aarch64) phone is required"; exit 1; }

mkdir -p $D
cp "$SRC"/*.sh $D/ && chmod 755 $D/*.sh

if [ -x $R/bin/bash ]; then
  echo "==> Ubuntu is already in $R, keeping it"
else
  F=$(curl -fsSL $BASE/ | grep -o 'ubuntu-base-24\.04[.0-9]*-base-arm64\.tar\.gz' | sort -uV | tail -n1)
  [ -n "$F" ] || { echo "Ubuntu base image not found"; exit 1; }
  echo "==> Downloading $F"
  T=/data/local/tmp/phonenvr-ubuntu.tar.gz
  curl -fL --progress-bar -o $T $BASE/$F
  SUM=$(curl -fsSL $BASE/SHA256SUMS | grep "$F" | cut -d' ' -f1)
  echo "$SUM  $T" | sha256sum -c - || { echo "Checksum mismatch, run again"; exit 1; }
  mkdir -p $R
  tar --numeric-owner -xpzf $T -C $R
  rm -f /data/local/tmp/phonenvr-ubuntu.tar.gz
fi

printf 'nameserver 1.1.1.1\nnameserver 8.8.8.8\n' > $R/etc/resolv.conf
printf '127.0.0.1 localhost phonenvr\n::1 localhost\n' > $R/etc/hosts
echo phonenvr > $R/etc/hostname
# there is no systemd in the chroot: apt must not try to start services
printf '#!/bin/sh\nexit 101\n' > $R/usr/sbin/policy-rc.d
chmod 755 $R/usr/sbin/policy-rc.d

echo "==> Preparing Ubuntu (a few minutes)"
# Android only lets members of these groups use the network
sh $D/ubuntu.sh '
set -e
export DEBIAN_FRONTEND=noninteractive
groupadd -f -g 3003 aid_inet
groupadd -f -g 3004 aid_net_raw
usermod -aG aid_inet,aid_net_raw root
usermod -g aid_inet _apt
apt-get update
apt-get install -y --no-install-recommends ca-certificates curl git
'
echo
echo "Step 1 done. Next, install PhoneNVR inside Ubuntu:"
echo "  sh $D/ubuntu.sh"
echo "  git clone https://github.com/tohoanghuytech/phonenvr.git phonenvr && bash phonenvr/install.sh"
echo "then leave Ubuntu (exit) and run:  sh $D/2-autostart.sh"
