#!/usr/bin/env bash
# PhoneNVR installer / bộ cài PhoneNVR.
# For Ubuntu 24.04+ or Debian 13+ (arm64, amd64): a PC, a Raspberry Pi, or an Ubuntu chroot on a rooted Android phone.
#   sudo bash install.sh            install or upgrade
#   sudo bash install.sh --no-ai    skip person detection (no OpenCV, no models)
# Your settings, cameras and recordings are never overwritten.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

APP=/opt/phonenvr
REC=/srv/phonenvr
MTX_VER=v1.22.1
HF=https://huggingface.co/opencv
AI=1
for a in "$@"; do
  case "$a" in
    --no-ai) AI=0 ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "Unknown option: $a" >&2; exit 1 ;;
  esac
done
say() { printf '\n==> %s\n' "$*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "run as root (sudo bash install.sh)"
command -v apt-get >/dev/null || die "only Debian/Ubuntu are supported"
case "$(dpkg --print-architecture)" in
  arm64) MTX_ARCH=arm64 MTX_SHA=8e87db9faa4f875a1edbae708cfc817ded30ea24a0a249a7f30ae46015d53bf7 ;;
  amd64) MTX_ARCH=amd64 MTX_SHA=654fefeaefacec7af6b439ab918cddef24189111a50a6df23ee29aa0c0c31d13 ;;
  *) die "unsupported CPU: $(dpkg --print-architecture) (need arm64 or amd64)" ;;
esac

# fetch URL SHA256 DEST: download, verify, then move into place
fetch() {
  if [ -f "$3" ] && echo "$2  $3" | sha256sum -c --status; then return; fi
  curl -fL --retry 3 --progress-bar -o "$3.part" "$1"
  echo "$2  $3.part" | sha256sum -c --status || die "checksum mismatch: $1 (kept as $3.part)"
  mv "$3.part" "$3"
}

say "System packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates curl ffmpeg iproute2 iptables openssl procps python3 python3-venv rclone tzdata util-linux >/dev/null
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || die "Python 3.12+ is required (Ubuntu 24.04+, Debian 13+)"

say "PhoneNVR -> $APP"
mkdir -p $APP/static $APP/models $APP/mediamtx/dl $REC /var/log/mediamtx
for f in cctv.py worker.py livedet.py detectors.py index.html mediamtx.base.yml static/hls.min.js $(cd src && ls static/i18n.js static/lang-*.json); do
  install -m 644 "src/$f" "$APP/$f.new" && mv "$APP/$f.new" "$APP/$f"
done
install -m 644 src/static/*.png "$APP/static/"
install -m 755 ops/restore_config.sh $APP/restore_config.sh
install -m 755 pnvr /usr/local/bin/pnvr
[ -f /etc/phonenvr.env ] || install -m 644 phonenvr.env.example /etc/phonenvr.env

say "MediaMTX $MTX_VER"
if [ "$($APP/mediamtx/mediamtx --version 2>/dev/null || true)" != "$MTX_VER" ]; then
  fetch "https://github.com/bluenviron/mediamtx/releases/download/$MTX_VER/mediamtx_${MTX_VER}_linux_$MTX_ARCH.tar.gz" $MTX_SHA $APP/mediamtx/dl/mediamtx.tar.gz
  tar -xzf $APP/mediamtx/dl/mediamtx.tar.gz -C $APP/mediamtx/dl mediamtx LICENSE
  mv $APP/mediamtx/dl/mediamtx $APP/mediamtx/mediamtx
  mv $APP/mediamtx/dl/LICENSE $APP/mediamtx/LICENSE
fi

if [ $AI = 1 ]; then
  say "Person detection (OpenCV + models)"
  [ -x $APP/venv/bin/python ] || python3 -m venv $APP/venv
  $APP/venv/bin/pip install -q --disable-pip-version-check 'numpy>=2' 'opencv-python-headless>=4.10'
  fetch $HF/object_detection_nanodet/resolve/main/object_detection_nanodet_2022nov.onnx \
    4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186 $APP/models/object_detection_nanodet_2022nov.onnx
  fetch $HF/object_detection_yolox/resolve/main/object_detection_yolox_2022nov.onnx \
    c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063 $APP/models/yolox_s.onnx
fi

say "Services"
if [ -d /run/systemd/system ]; then
  install -m 644 systemd/phonenvr-web.service systemd/phonenvr-mtx.service /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable -q phonenvr-web phonenvr-mtx
fi
pnvr restart

IP=$(ip -4 -o addr 2>/dev/null | awk '$2!="lo" {sub("/.*","",$4); print $4; exit}')
say "Done / Xong"
echo "Open / Mở:  http://${IP:-<ip>}:8090"
if [ ! -f $APP/auth.json ]; then
  echo "Activation code (24 h, one use) / Mã kích hoạt (24 giờ, dùng 1 lần):  $(python3 $APP/cctv.py setup-code)"
fi
echo "Status / Trạng thái:  pnvr"
