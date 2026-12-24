#!/system/bin/sh
# Mounts and enters the Ubuntu chroot (run as root on the Android side).
#   sh ubuntu.sh            open a shell
#   sh ubuntu.sh mount      only mount
#   sh ubuntu.sh 'command'  run a command inside Ubuntu
export PATH=/system/bin:/system/xbin:$PATH
unset LD_PRELOAD
R=/data/local/ubuntu

[ "$(id -u)" = 0 ] || { echo "Root is required (run 'su' or 'tsu' first)"; exit 1; }
[ -d $R/usr ] || { echo "No Ubuntu in $R: run 1-install-ubuntu.sh first"; exit 1; }
is_mounted() { grep -q " $1 " /proc/mounts; }

if ! is_mounted $R/proc; then
  mount -o remount,dev,suid /data 2>/dev/null
  is_mounted $R/dev     || mount -o bind /dev $R/dev
  is_mounted $R/dev/pts || mount -t devpts devpts $R/dev/pts
  mkdir -p $R/dev/shm
  is_mounted $R/dev/shm || mount -t tmpfs -o size=256M tmpfs $R/dev/shm
  is_mounted $R/proc    || mount -t proc proc $R/proc
  is_mounted $R/sys     || mount -t sysfs sysfs $R/sys
fi
[ "$1" = mount ] && exit 0

TZ=$(getprop persist.sys.timezone)
ENV="HOME=/root TERM=${TERM:-xterm-256color} LANG=C.UTF-8 TZ=${TZ:-UTC} PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
if [ $# -eq 0 ]; then exec chroot $R /usr/bin/env -i $ENV /bin/bash -l
else exec chroot $R /usr/bin/env -i $ENV /bin/bash -lc "$*"; fi
