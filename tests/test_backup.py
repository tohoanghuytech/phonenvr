"""Sao lưu cấu hình PhoneNVR lên Drive (mã hoá) + ops/restore_config.sh.
rclone giả (tests/fake_rclone.py, Drive = thư mục tạm); openssl THẬT của máy này mã hoá/giải mã bằng mật khẩu giả.
Kiểm: danh sách file đúng, không lộ bí mật ra log/API/dòng lệnh, giữ 14 bản, lịch 03:00, khôi phục (--dry-run, sai mật khẩu, chép + giữ bản cũ).
Chạy: python3 tests/test_backup.py src/cctv.py"""
import json, os, sys, io, re, time, tarfile, tempfile, threading, subprocess, importlib.util, urllib.request, urllib.error
from datetime import datetime
from http.server import ThreadingHTTPServer
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
HERE = os.path.dirname(os.path.abspath(__file__))
RESTORE = os.path.join(HERE, "..", "ops", "restore_config.sh")
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"; m.REC = T + "/rec"; m.SD_DIR = T + "/sd"
m.META = T + "/meta"; m.ALERT_F = T + "/alerts.json"; m.ALERT_ST_F = T + "/alerts_state.json"; m.DRIVE_F = T + "/drive_state.json"
m.RCLONE_CONF = T + "/rclone.conf"; m.TG_INI = T + "/none.ini"; m.TG_API = "https://tg.invalid"
m.BK_KEY_F = T + "/backup_key"; m.BK_F = T + "/backup.json"; m.BK_ST_F = T + "/backup_state.json"
open(T + "/index.html", "w").write("<!DOCTYPE html><title>x</title>")
m.ALLOWED = [m.ipaddress.ip_network("127.0.0.0/8")]
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
logtxt = lambda: open(m.LOG).read() if os.path.exists(m.LOG) else ""
REAL = urllib.request.urlopen
m.tg_send = lambda *a, **k: (_ for _ in ()).throw(AssertionError("không được gửi Telegram"))

# rclone giả trên PATH
DRV = T + "/drive"; os.makedirs(DRV)
BIN = T + "/bin"; os.makedirs(BIN)
os.symlink(os.path.join(HERE, "fake_rclone.py"), BIN + "/rclone")
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
os.environ["FAKE_DRIVE"] = DRV
RLOG = DRV + ".log"
rlog = lambda: open(RLOG).read() if os.path.exists(RLOG) else ""

# ---------- dữ liệu giả: mọi file bí mật có một chuỗi đánh dấu để dò lộ ----------
SECRET = {"cameras.json": "MKCAM-bi-mat-123", "auth.json": "MKADMIN-hash-456", "users.json": "MKUSERS-hash-789",
          "alerts.json": "MKTG-token-000", "rclone.conf": "MKRCLONE-token-abc", "mediamtx.yml": "MKMTX-pass-def",
          "setup.json": "MKSETUP-code"}
json.dump([{"id": "a1", "name": "Cổng", "url": "rtsp://u:" + SECRET["cameras.json"] + "@10.0.0.1/s", "zones": [[[0, 0], [1, 0], [1, 1]]]}],
          open(m.CAMS_F, "w"))
for n in ("auth.json", "users.json", "alerts.json", "setup.json"):
    json.dump({"x": SECRET[n]}, open(os.path.join(T, n), "w"))
open(m.RCLONE_CONF, "w").write("[gdrive]\ntype = drive\ntoken = " + SECRET["rclone.conf"] + "\n")
open(T + "/mediamtx.yml", "w").write("paths: {a1: {source: rtsp://u:" + SECRET["mediamtx.yml"] + "@x}}\n")
open(T + "/mediamtx.base.yml", "w").write("api: yes\n")
json.dump({"drive_root": "Camera/Nhà", "keep_days": 2}, open(m.SET_F, "w"))
for n in ("nat_state.json", "enc_state.json", "ptz_presets.json", "drive_state.json", "archive_state.json",
          "alerts_state.json", "ptz_state.json"):
    json.dump({"f": n}, open(os.path.join(T, n), "w"))
os.chmod(m.CAMS_F, 0o600)
for d in ("zoneimg", "ptzthumb/a1", "models"):
    os.makedirs(os.path.join(T, d))
open(T + "/zoneimg/a1.jpg", "wb").write(b"\xff\xd8zone")
open(T + "/ptzthumb/a1/0000000000000001.jpg", "wb").write(b"\xff\xd8ptz")
open(T + "/models/yolox_s.onnx", "wb").write(b"model")
os.makedirs(m.META + "/a1/ignore"); os.makedirs(m.META + "/a1/2026-12-22"); os.makedirs(m.META + "/b2")
json.dump({"items": [{"id": "0123456789ab", "img": "0123456789ab"}]}, open(m.META + "/a1/ignore.json", "w"))
open(m.META + "/a1/ignore/0123456789ab.jpg", "wb").write(b"\xff\xd8ignore")
open(m.META + "/a1/ignore/notes.txt", "w").write("x")
open(m.META + "/a1/static.json", "w").write("{}")
open(m.META + "/a1/2026-12-22.json", "w").write("{}")
open(m.META + "/a1/2026-12-22/10-00-00-1-s0.jpg", "wb").write(b"\xff\xd8event")
os.makedirs(m.REC + "/a1/2026-12-22"); open(m.REC + "/a1/2026-12-22/10-00-00-0.mp4", "wb").write(b"video")
KEY = "Mat-khau giả Đúng 2026!"

# ---------- danh sách file ----------
arcs = [a for _, a in m.bk_items()]
want = ["app/" + n for n in ("cameras.json", "settings.json", "alerts.json", "users.json", "auth.json", "nat_state.json",
                             "enc_state.json", "ptz_presets.json", "drive_state.json", "archive_state.json", "mediamtx.base.yml")]
ok(all(w in arcs for w in want), "gói có đủ file cấu hình + *_state quan trọng + mediamtx.base.yml")
ok("meta/a1/ignore.json" in arcs and "meta/a1/ignore/0123456789ab.jpg" in arcs, "gói có ignore.json + ảnh ignore/ (Không phải người)")
ok(not any(x in a for a in arcs for x in ("rclone.conf", "mediamtx.yml", "setup.json", "backup_key", "alerts_state", "ptz_state",
                                         "zoneimg", "ptzthumb", "models", "static.json", "2026-12-22", ".mp4", "notes.txt")),
   "KHÔNG có rclone.conf, mediamtx.yml, setup.json, mật khẩu, trạng thái tạm, ảnh camera, mô hình, video: " + ", ".join(arcs))

# ---------- chưa đặt mật khẩu: không sao lưu ----------
ok(m.bk_why() == "Chưa đặt mật khẩu sao lưu" and not m.backup_due(datetime(2030, 1, 1, 4, 0)), "chưa đặt mật khẩu: không đến lịch, có lý do")
ok(m.backup_run() == "Chưa đặt mật khẩu sao lưu" and not rlog(), "bấm sao lưu khi chưa có mật khẩu: lỗi, không gọi rclone")

# ---------- API ----------
m.store_password("adminpass1")
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()


def req(path, data=None, cookie=None):
    h = {"Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = "cctv_s=" + cookie
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=None if data is None else json.dumps(data).encode(), headers=h,
                               method="GET" if data is None else "POST")
    try:
        with REAL(r) as x:
            ck = (x.headers.get("Set-Cookie") or "").split(";")[0].partition("=")[2]
            return x.status, json.loads(x.read()), ck
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), ""


_, _, ADM = req("/api/login", {"password": "adminpass1"})
st, j, _ = req("/api/backup", cookie=ADM)
ok(st == 200 and j["on"] is True and j["at"] == "03:00" and j["keep"] == 14 and j["key_set"] is False and j["drive"] is True
   and j["why"] == "Chưa đặt mật khẩu sao lưu" and j["dir"] == "Camera/Nhà/_config", "GET /api/backup: mặc định bật, 03:00, 14 bản, chưa có mật khẩu")
ok(req("/api/backup/now", {}, ADM)[0] == 400, "Sao lưu ngay khi chưa có mật khẩu: 400")
for bad, why in (({"key": "ngan"}, "mật khẩu quá ngắn"), ({"key": "x" * 201}, "quá dài"), ({"key": "dong1\ndong2-dai"}, "xuống dòng"),
                 ({"key": " cach-dau-cuoi "}, "dấu cách đầu/cuối"), ({"key": 12345678901}, "không phải chuỗi"), ({"at": "3h"}, "giờ sai"),
                 ({"at": "24:00"}, "giờ 24:00")):
    ok(req("/api/backup", bad, ADM)[0] == 400, f"từ chối: {why}")
ok(not os.path.exists(m.BK_KEY_F), "mật khẩu sai dạng: không ghi file mật khẩu")
st, j, _ = req("/api/backup", {"key": KEY, "at": "02:30"}, ADM)
ok(st == 200 and j["key_set"] and j["at"] == "02:30" and KEY not in json.dumps(j, ensure_ascii=False) and "key" not in j,
   "POST /api/backup: đặt mật khẩu + giờ; KHÔNG trả mật khẩu")
ok(open(m.BK_KEY_F, encoding="utf-8").read() == KEY and oct(os.stat(m.BK_KEY_F).st_mode & 0o777) == "0o600", "backup_key đúng nội dung, quyền 600")
st, j, _ = req("/api/backup", {"key": "", "on": True}, ADM)
ok(st == 200 and open(m.BK_KEY_F, encoding="utf-8").read() == KEY, "ô mật khẩu để trống: giữ mật khẩu cũ")
st, j, _ = req("/api/users", {"name": "Na", "username": "na", "groups": []}, ADM)
_, _, NA = req("/api/invite", {"code": j["code"], "password": "na-pass-123"})
ok(req("/api/backup", cookie=NA)[0] == 403 and req("/api/backup", {"on": False}, NA)[0] == 403 and req("/api/backup/now", {}, NA)[0] == 403,
   "người xem: không đọc/sửa/bấm sao lưu")

# ---------- lịch ----------
m.bk_state_put(day="", try_t=0)
ok(not m.backup_due(datetime.now().replace(hour=2, minute=29)), "trước 02:30: chưa sao lưu")
ok(m.backup_due(datetime.now().replace(hour=2, minute=31)), "sau 02:30, hôm nay chưa có bản: đến lịch")

# ---------- sao lưu thật (openssl thật, Drive giả) ----------
seen_cmds = []
_run = subprocess.run


def spy_run(cmd, *a, **k):
    seen_cmds.append(" ".join(map(str, cmd)))
    return _run(cmd, *a, **k)


m.subprocess.run = spy_run
st, j, _ = req("/api/backup/now", {}, ADM)
ok(st == 200 and j["busy"], "Sao lưu ngay: chạy nền")
for _ in range(100):
    time.sleep(0.1)
    if not m.bk_busy[0] and m.bk_state().get("last_t"):
        break
st, j, _ = req("/api/backup", cookie=ADM)
ARCS = [a for _, a in m.bk_items()]
ok("app/backup.json" in ARCS, "có backup.json (cài đặt sao lưu) sau khi lưu")
ok(st == 200 and not j["busy"] and j["last_t"] and j["files"] == len(ARCS) and j["size"] > 0 and j["count"] == 1 and not j["err"]
   , f"trạng thái sau sao lưu: lần cuối, cỡ, số file ({j.get('files')}), 1 bản trên Drive")
cfg = DRV + "/Camera/Nhà/_config"
files = sorted(os.listdir(cfg)) if os.path.isdir(cfg) else []
ok(len(files) == 1 and m.BK_NAME_RE.match(files[0]) and files[0] == j["name"], "tải lên <thư mục Drive>/_config/phonenvr-config-….tar.gz.enc: " + str(files))
enc = open(os.path.join(cfg, files[0]), "rb").read() if files else b""
ok(enc.startswith(b"Salted__") and not any(s.encode() in enc for s in SECRET.values()) and b"MANIFEST" not in enc, "file trên Drive đã mã hoá (Salted__), không có chữ rõ")
ok(not any(KEY in c for c in seen_cmds) and any("-pass file:" + m.BK_KEY_F in c for c in seen_cmds)
   and any("-pbkdf2 -iter 200000" in c for c in seen_cmds), "mật khẩu đưa cho openssl bằng -pass file:, không nằm trên dòng lệnh")
L = logtxt() + rlog()
ok("Sao lưu cấu hình (bấm tay): đã tải lên _config/" in logtxt(), "log ghi lần sao lưu")
ok(KEY not in L and not any(s in L for s in SECRET.values()), "log cctv + log rclone: không lộ mật khẩu sao lưu hay nội dung file bí mật")
ok(not [x for x in os.listdir(tempfile.gettempdir()) if x.startswith("cctv-bk-")], "xoá thư mục tạm sau khi tải")

# giải mã bằng openssl thật (như restore) và đối chiếu
r = _run(["openssl", "enc", "-d"] + m.BK_ENC + ["-pass", "stdin", "-in", os.path.join(cfg, files[0])], input=(KEY + "\n").encode(), capture_output=True)
ok(r.returncode == 0, "openssl giải mã lại được bằng mật khẩu (-pass stdin)")
tf = tarfile.open(fileobj=io.BytesIO(r.stdout), mode="r:gz")
man = json.load(tf.extractfile("MANIFEST.json"))
ok(set(man["files"]) == set(ARCS) and tf.extractfile("app/cameras.json").read() == open(m.CAMS_F, "rb").read()
   and man["files"]["app/cameras.json"]["mode"] == "600", "gói giải mã: MANIFEST đủ file, nội dung + quyền đúng")
r = _run(["openssl", "enc", "-d"] + m.BK_ENC + ["-pass", "stdin", "-in", os.path.join(cfg, files[0])], input=b"sai-mat-khau-roi\n", capture_output=True)
ok(r.returncode != 0, "sai mật khẩu: openssl không giải mã được")
ok(not m.backup_due(datetime.now().replace(hour=23, minute=0)), "đã có bản hôm nay: không sao lưu lại theo lịch")

# ---------- giữ 14 bản ----------
for i in range(15):
    open(f"{cfg}/phonenvr-config-202601{i + 1:02d}-030000.tar.gz.enc", "wb").write(b"old")
open(f"{cfg}/ghi-chu-khac.txt", "w").write("không đụng")
time.sleep(1.1)
ok(m.backup_run() is None, "sao lưu lần 2 (lịch)")
left = sorted(x for x in os.listdir(cfg) if m.BK_NAME_RE.match(x))
ok(len(left) == 14 and not {f"phonenvr-config-202601{i:02d}-030000.tar.gz.enc" for i in (1, 2, 3)} & set(left)
   and "phonenvr-config-20260104-030000.tar.gz.enc" in left and files[0] in left and m.bk_state()["name"] in left and m.bk_state()["count"] == 14,
   f"giữ 14 bản mới nhất, xoá bản cũ nhất ({len(left)} bản)")
ok(os.path.exists(f"{cfg}/ghi-chu-khac.txt"), "không xoá file khác trong _config")

# ---------- lỗi tải lên ----------
req("/api/backup", {"at": "00:00"}, ADM)
open(DRV + ".fail", "w").close()
err = m.backup_run()
os.remove(DRV + ".fail")
st, j, _ = req("/api/backup", cookie=ADM)
ok(err and "tải lên Drive lỗi" in err and j["err"] == err and j["err_t"] >= j["last_t"], "Drive lỗi: ghi lỗi, giao diện thấy")
ok(not m.backup_due(datetime.now()), "hôm nay đã có bản (lỗi ở lần bấm tay sau đó): không chạy theo lịch")
m.bk_state_put(day="")
ok(not m.backup_due(datetime.now()), "chưa có bản hôm nay, lỗi vừa xong: chờ 1 giờ mới thử lại")
m.bk_state_put(try_t=time.time() - 3700)
ok(m.backup_due(datetime.now()), "lỗi đã quá 1 giờ: thử lại")

# Drive chưa kết nối / tắt
os.rename(m.RCLONE_CONF, m.RCLONE_CONF + ".x")
ok(m.bk_why() == "Chưa kết nối Google Drive" and not m.backup_due(datetime.now()), "chưa kết nối Drive: không sao lưu")
os.rename(m.RCLONE_CONF + ".x", m.RCLONE_CONF)
req("/api/backup", {"on": False}, ADM)
m.bk_state_put(day="", try_t=0)
ok(not m.backup_due(datetime.now()), "tắt sao lưu: không theo lịch")
ok("Sao lưu cấu hình: TẮT" in logtxt(), "log bật/tắt")
req("/api/backup", {"on": True}, ADM)

# ---------- khôi phục: ops/restore_config.sh ----------
NEW = T + "/may-moi"; os.makedirs(NEW + "/app"); os.makedirs(NEW + "/meta")
open(NEW + "/app/cameras.json", "w").write("[]")                      # PhoneNVR mới: file khác -> thay, giữ bản cũ
open(NEW + "/app/mediamtx.base.yml", "w").write("api: yes\n")          # giống -> bỏ qua
bk = os.path.join(cfg, sorted(left)[-1])


def restore(*args, pw=KEY, extra_env=None):
    env = dict(os.environ, **(extra_env or {}))
    return _run(["bash", RESTORE, "--app", NEW + "/app", "--meta", NEW + "/meta", "--config", m.RCLONE_CONF] + list(args),
                input=(pw + "\n").encode(), capture_output=True, env=env, timeout=120)


r = restore("--file", bk, "--dry-run")
out = r.stdout.decode() + r.stderr.decode()
ok(r.returncode == 0 and "thay" in out and "giống" in out and "mới" in out and "--dry-run: không chép gì" in out, "--dry-run: liệt kê mới/thay/giống")
ok(open(NEW + "/app/cameras.json").read() == "[]" and not os.path.exists(NEW + "/app/auth.json"), "--dry-run: không ghi gì")
ok(KEY not in out and not any(s in out for s in SECRET.values()), "khôi phục: không in mật khẩu hay nội dung bí mật")
r = restore("--file", bk, "--yes", pw="sai-mat-khau-123")
ok(r.returncode != 0 and "sai mật khẩu" in r.stderr.decode() and open(NEW + "/app/cameras.json").read() == "[]", "sai mật khẩu: báo lỗi, không chép")
r = restore("--file", bk, pw=KEY)                                     # không --yes, stdin hết dòng -> không có "CO" -> huỷ
ok(r.returncode != 0 and open(NEW + "/app/cameras.json").read() == "[]", "không xác nhận CO: huỷ, không chép")
r = restore("--yes")                                                  # tải bản mới nhất từ Drive (rclone giả), thư mục đọc từ --root mặc định
ok(r.returncode != 0 and "PhoneNVR/_config" in (r.stdout + r.stderr).decode(), "PhoneNVR mới chưa có settings.json: thư mục mặc định “PhoneNVR”")
r = restore("--yes", "--root", "Camera/Nhà")
out = r.stdout.decode() + r.stderr.decode()
ok(r.returncode == 0 and "đã chép" in out, "khôi phục bản mới nhất từ Drive (--root): " + out.strip().splitlines()[-1])
ok(open(NEW + "/app/cameras.json", "rb").read() == open(m.CAMS_F, "rb").read() and oct(os.stat(NEW + "/app/cameras.json").st_mode & 0o777) == "0o600",
   "cameras.json khôi phục đúng nội dung, quyền 600")
bak = [x for x in os.listdir(NEW + "/app") if x.startswith("cameras.json.bak-") and x.endswith("-restore")]
ok(len(bak) == 1 and open(NEW + "/app/" + bak[0]).read() == "[]", "giữ bản cũ cameras.json.bak-YYYYMMDD-restore")
ok(not [x for x in os.listdir(NEW + "/app") if x.startswith("mediamtx.base.yml.bak")], "file giống: không đụng")
ok(open(NEW + "/meta/a1/ignore/0123456789ab.jpg", "rb").read() == b"\xff\xd8ignore" and os.path.exists(NEW + "/meta/a1/ignore.json"),
   "khôi phục ignore.json + ảnh ignore/ vào thư mục meta")
ok(not os.path.exists(NEW + "/app/rclone.conf") and not os.path.exists(NEW + "/app/backup_key"), "không có rclone.conf / backup_key trong bản khôi phục")
r = restore("--list", "--root", "Camera/Nhà")
ok(r.returncode == 0 and r.stdout.decode().count("phonenvr-config-") == 14, "--list: 14 bản trên Drive")
r = restore("--name", "../../etc/passwd", "--yes", "--root", "Camera/Nhà")
ok(r.returncode != 0 and "không đúng dạng" in r.stderr.decode(), "--name lạ: từ chối")

# gói giả có mục lạ (đường dẫn thoát ra ngoài) -> từ chối
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as t2:
    for nm, b in (("MANIFEST.json", json.dumps({"files": {}}).encode()), ("../evil.json", b"x")):
        ti = tarfile.TarInfo(nm); ti.size = len(b); t2.addfile(ti, io.BytesIO(b))
evil = T + "/evil.tar.gz.enc"
_run(["openssl", "enc"] + m.BK_ENC + ["-salt", "-pass", "file:" + m.BK_KEY_F, "-out", evil], input=buf.getvalue(), check=True)
r = restore("--file", evil, "--yes")
ok(r.returncode != 0 and "không hợp lệ" in r.stderr.decode() and not os.path.exists(NEW + "/evil.json"), "gói có đường dẫn ../: từ chối")

# ---------- bỏ mật khẩu ----------
st, j, _ = req("/api/backup", {"key_clear": True}, ADM)
ok(st == 200 and not j["key_set"] and not os.path.exists(m.BK_KEY_F) and j["why"] == "Chưa đặt mật khẩu sao lưu", "bỏ mật khẩu: ngừng sao lưu")
ok(KEY not in logtxt(), "cuối cùng: log không có mật khẩu")
srv.shutdown()
