#!/usr/bin/env bash
# Khôi phục cấu hình PhoneNVR từ bản sao lưu MÃ HOÁ trên Google Drive.
# cctv.py tạo mỗi ngày (Cài đặt › Sao lưu cấu hình) vào thư mục "<thư mục Drive>/_config/", tên phonenvr-config-YYYYMMDD-HHMMSS.tar.gz.enc.
#
# HƯỚNG DẪN NGẮN (trên PhoneNVR mới, đã chép lại /opt/phonenvr từ git, chạy bằng root):
#   1. Lấy bản sao lưu, một trong hai cách:
#      a) Tải tay: mở drive.google.com › "PhoneNVR" › "_config", tải file phonenvr-config-….tar.gz.enc mới nhất,
#         chép lên PhoneNVR (scp) rồi dùng  --file <đường dẫn>.  Không cần rclone.
#      b) Để script tự tải: cần /opt/phonenvr/rclone.conf (kết nối lại Drive ở web PhoneNVR, Cài đặt › Ghi hình › Kết nối Google Drive).
#         Quyền drive.file: rclone chỉ thấy file do CHÍNH mã ứng dụng (Client ID) đó tạo -> dùng lại đúng Client ID cũ,
#         không thì dùng cách a).
#   2. Xem trước:      bash ops/restore_config.sh --dry-run [--file …]   (giải mã, kiểm tra, liệt kê; không ghi gì)
#   3. Dừng web:       pnvr stop web      (để cctv.py không ghi đè file trong lúc chép)
#   4. Khôi phục:      bash ops/restore_config.sh [--file …]   (hỏi mật khẩu, hỏi xác nhận; file cũ đổi tên <file>.bak-YYYYMMDD-restore)
#   5. Chạy lại:       pnvr start web ; pnvr restart mtx     (cctv.py sinh lại mediamtx.yml từ mediamtx.base.yml + cameras.json)
#   6. Đăng nhập web bằng mật khẩu quản trị CŨ (auth.json đã khôi phục). rclone.conf KHÔNG có trong bản sao lưu:
#      kết nối lại Google Drive nếu chưa làm ở bước 1b. Đặt lại mật khẩu sao lưu ở Cài đặt › Sao lưu cấu hình.
#
# Tuỳ chọn:
#   --list                liệt kê các bản trên Drive rồi thoát
#   --name TÊN            dùng bản có tên này trên Drive (mặc định: bản mới nhất)
#   --file ĐƯỜNG_DẪN      dùng file .tar.gz.enc có sẵn trên máy
#   --dry-run             chỉ giải mã + kiểm tra + liệt kê, không chép
#   --root "PhoneNVR"   thư mục trên Drive (mặc định: drive_root trong <app>/settings.json, không có thì "PhoneNVR")
#   --config ĐƯỜNG_DẪN    rclone.conf (mặc định <app>/rclone.conf)
#   --app THƯ_MỤC         nơi chép file app/* (mặc định /opt/phonenvr)
#   --meta THƯ_MỤC        nơi chép file meta/* (mặc định /srv/phonenvr-meta)
#   --yes                 không hỏi xác nhận (vẫn hỏi mật khẩu)
# Mật khẩu hỏi bằng read -s và đưa cho openssl qua stdin (-pass stdin): không nằm trên dòng lệnh, `ps` không thấy.
# Mã hoá: openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 (đúng như BK_ENC trong cctv.py).
set -euo pipefail
umask 077

APP=/opt/phonenvr
META=/srv/phonenvr-meta
ROOT=""
CONF=""
NAME=""
FILE=""
DRY=0
LIST=0
YES=0
NAME_RE='^phonenvr-config-[0-9]{8}-[0-9]{6}\.tar\.gz\.enc$'

die() { echo "LỖI: $*" >&2; exit 1; }
while [ $# -gt 0 ]; do
  case "$1" in
    --list) LIST=1 ;;
    --name) NAME=${2:-}; shift ;;
    --file) FILE=${2:-}; shift ;;
    --dry-run) DRY=1 ;;
    --root) ROOT=${2:-}; shift ;;
    --config) CONF=${2:-}; shift ;;
    --app) APP=${2:-}; shift ;;
    --meta) META=${2:-}; shift ;;
    --yes|-y) YES=1 ;;
    -h|--help) sed -n '2,32p' "$0"; exit 0 ;;
    *) die "không hiểu tuỳ chọn: $1 (xem --help)" ;;
  esac
  shift
done
command -v openssl >/dev/null || die "thiếu openssl (apt install openssl)"
command -v python3 >/dev/null || die "thiếu python3"
CONF=${CONF:-$APP/rclone.conf}
if [ -z "$ROOT" ]; then
  [ -f "$APP/settings.json" ] && ROOT=$(python3 -c 'import json,sys
try: print(str(json.load(open(sys.argv[1])).get("drive_root") or "").strip("/"))
except Exception: print("")' "$APP/settings.json")
  ROOT=${ROOT:-PhoneNVR}
fi
TMP=$(mktemp -d /tmp/cctv-restore-XXXXXX)
trap 'rm -rf "$TMP"' EXIT

rcl() {
  command -v rclone >/dev/null || die "thiếu rclone: dùng --file với file đã tải tay từ drive.google.com"
  [ -f "$CONF" ] || die "chưa có $CONF (chưa kết nối Drive): kết nối lại ở web PhoneNVR hoặc dùng --file"
  rclone --config "$CONF" "$@"
}
remote_list() {
  rcl lsf --files-only "gdrive:$ROOT/_config" | grep -E "$NAME_RE" | sort || true
}

if [ "$LIST" = 1 ]; then
  echo "Các bản sao lưu trên Drive ($ROOT/_config), cũ trước:"
  remote_list
  exit 0
fi

# ----- 1. lấy file mã hoá -----
if [ -n "$FILE" ]; then
  [ -f "$FILE" ] || die "không có file $FILE"
  ENC=$FILE
else
  if [ -z "$NAME" ]; then
    NAME=$(remote_list | tail -n 1)
    [ -n "$NAME" ] || die "không thấy bản sao lưu nào trong \"$ROOT/_config\" trên Drive"
  fi
  [[ "$NAME" =~ $NAME_RE ]] || die "tên bản sao lưu không đúng dạng: $NAME"
  echo "Tải $ROOT/_config/$NAME …"
  rcl copyto "gdrive:$ROOT/_config/$NAME" "$TMP/$NAME" || die "tải từ Drive lỗi"
  ENC=$TMP/$NAME
fi
echo "Bản sao lưu: $(basename "$ENC") ($(stat -c %s "$ENC") byte)"

# ----- 2. giải mã (mật khẩu qua stdin) -----
if [ -t 0 ]; then
  IFS= read -rs -p "Mật khẩu sao lưu: " PW; echo
else
  IFS= read -r PW || true
fi
[ -n "${PW:-}" ] || die "chưa nhập mật khẩu"
if ! printf '%s\n' "$PW" | openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -pass stdin \
      -in "$ENC" -out "$TMP/cfg.tar.gz" 2>"$TMP/ossl.err"; then
  unset PW
  die "giải mã không được: sai mật khẩu hoặc file hỏng"
fi
unset PW

# ----- 3. kiểm tra + giải nén vào thư mục tạm, lập kế hoạch chép -----
# Chỉ nhận file thường có tên đúng mẫu (không đường dẫn tuyệt đối, không "..", không liên kết), sha256 khớp MANIFEST.json.
python3 - "$TMP/cfg.tar.gz" "$TMP/x" "$APP" "$META" >"$TMP/plan" <<'PY' || die "bản sao lưu không hợp lệ (xem dòng trên)"
import hashlib, json, os, re, sys, tarfile
src, out, app, meta = sys.argv[1:5]
OKN = re.compile(r"^(app/[A-Za-z0-9_.-]+\.(json|yml)|meta/[A-Za-z0-9_-]+/ignore\.json|meta/[A-Za-z0-9_-]+/ignore/[A-Za-z0-9_-]+\.jpg)$")
try:
    tf = tarfile.open(src, "r:gz")
    mem = tf.getmembers()
except (tarfile.TarError, OSError, EOFError) as e:
    sys.exit(f"không đọc được gói: {e}")
names = {m.name: m for m in mem}
if "MANIFEST.json" not in names:
    sys.exit("thiếu MANIFEST.json")
man = json.load(tf.extractfile(names["MANIFEST.json"]))
files = man.get("files") or {}
bad = [m.name for m in mem if m.name != "MANIFEST.json" and (not m.isfile() or not OKN.match(m.name) or ".." in m.name)]
if bad:
    sys.exit("gói có mục lạ: " + ", ".join(bad[:5]))
if set(files) != set(n for n in names if n != "MANIFEST.json"):
    sys.exit("danh sách file không khớp MANIFEST.json")
sys.stderr.write(f"Tạo lúc {man.get('time', '?')} trên máy {man.get('host', '?')}, {len(files)} file\n")
for n in sorted(files):
    b = tf.extractfile(names[n]).read()
    if hashlib.sha256(b).hexdigest() != files[n].get("sha256") or len(b) != files[n].get("size"):
        sys.exit(f"{n}: sha256 không khớp (file hỏng)")
    p = os.path.join(out, n)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b)
    dest = os.path.join(app, n[4:]) if n.startswith("app/") else os.path.join(meta, n[5:])
    mode = str(files[n].get("mode") or "600")
    mode = mode if re.fullmatch(r"[0-7]{3}", mode) else "600"
    if not os.path.exists(dest):
        st = "mới"
    else:
        with open(dest, "rb") as f:
            st = "giống" if f.read() == b else "thay"
    print(f"{st}\t{mode}\t{p}\t{dest}")
PY

echo
echo "Trạng thái  Đích"
awk -F'\t' '{printf "  %-8s  %s\n", $1, $4}' "$TMP/plan"
NNEW=$(grep -c $'^mới\t' "$TMP/plan" || true)
NREP=$(grep -c $'^thay\t' "$TMP/plan" || true)
NSAME=$(grep -c $'^giống\t' "$TMP/plan" || true)
echo "Mới: $NNEW · Thay (giữ bản cũ .bak-…-restore): $NREP · Giống, bỏ qua: $NSAME"
echo "Không có trong bản sao lưu: rclone.conf (kết nối lại Drive), mediamtx.yml (cctv.py tự sinh), bản ghi video, ảnh sự kiện."
if [ "$DRY" = 1 ]; then
  echo "--dry-run: không chép gì."
  exit 0
fi
[ "$NNEW" -gt 0 ] || [ "$NREP" -gt 0 ] || { echo "Không có gì cần chép."; exit 0; }

if pgrep -f '[c]ctv\.py' >/dev/null 2>&1; then
  echo "CHÚ Ý: cctv.py đang chạy, có thể ghi đè file vừa khôi phục. Nên chạy 'pnvr stop web' trước."
fi
if [ "$YES" != 1 ]; then
  read -r -p "Gõ CO để chép các file trên vào chỗ: " ANS
  [ "$ANS" = CO ] || { echo "Đã huỷ, không chép gì."; exit 1; }
fi

# ----- 4. chép vào chỗ (đổi tên bản cũ trước) -----
SUF=bak-$(date +%Y%m%d)-restore
while IFS=$'\t' read -r st mode src dest; do
  [ "$st" = giống ] && continue
  mkdir -p "$(dirname "$dest")"
  if [ -e "$dest" ]; then
    b="$dest.$SUF"
    [ -e "$b" ] && b="$dest.$SUF-$(date +%H%M%S)"
    cp -p "$dest" "$b"
    echo "  giữ bản cũ: $b"
  fi
  cp "$src" "$dest.restore-tmp"
  chmod "$mode" "$dest.restore-tmp"
  mv -f "$dest.restore-tmp" "$dest"
  echo "  đã chép: $dest"
done <"$TMP/plan"
echo "Xong. Chạy lại dịch vụ: pnvr start web ; pnvr restart mtx"
