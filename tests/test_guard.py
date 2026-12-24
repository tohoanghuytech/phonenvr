"""Bảo vệ ổ 3 mức : giữ trống 15 GB (xoá bản đã lên Drive), vùng đệm 2 GB (chờ Drive), sàn bắt buộc 10 GB.
Dung lượng trống giả lập: mỗi file đoạn ghi "chiếm" 1 GB; free = TOTAL_FREE_BASE - số file còn lại.
Telegram giả (tg_send bị thay). python3 tests/test_guard.py src/cctv.py"""
import json, os, sys, tempfile, importlib.util, urllib.request
from datetime import date, timedelta
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"; m.REC = T + "/rec"; m.SD_DIR = T + "/sd"
m.META = T + "/meta"; m.ALERT_F = T + "/alerts.json"; m.ALERT_ST_F = T + "/alerts_state.json"; m.DRIVE_F = T + "/drive_state.json"
m.TG_INI = T + "/none.ini"; m.TG_API = "https://tg.invalid"
open(T + "/index.html", "w").write("<!DOCTYPE html><title>x</title>")
m.ALLOWED = [m.ipaddress.ip_network("127.0.0.0/8")]
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
logtxt = lambda: open(m.LOG).read() if os.path.exists(m.LOG) else ""

SENT = []
m.tg_send = lambda text, photo=None: SENT.append(text) or True
m.enc_mark_pressure = lambda: None
m.sd_on = lambda: False
m.drive_ready = lambda: True
real_urlopen = urllib.request.urlopen
urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(AssertionError("không được ra mạng"))

TODAY = date.today()
D0, D1 = (TODAY - timedelta(days=1)).isoformat(), TODAY.isoformat()
json.dump([{"id": "a", "name": "A", "url": "rtsp://x/a", "drive_days": 3},           # camera dùng Drive
           {"id": "b", "name": "B", "url": "rtsp://x/b"}], open(m.CAMS_F, "w"))        # camera không dùng Drive
BASE = [0.0]


def fake_free(p):
    n = sum(len(fs) for _, _, fs in os.walk(m.REC))
    return BASE[0] - n


m.free_gb = fake_free


def mk(cam, day, hh, mi):
    d = os.path.join(m.REC, cam, day)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{hh:02d}-{mi:02d}-00-000000.mp4")
    open(p, "wb").write(b"x" * 10)
    return p


def reset():
    import shutil
    shutil.rmtree(m.REC, ignore_errors=True)
    for f in (m.DRIVE_F, m.SET_F, m.ALERT_F, m.LOG):
        try:
            os.remove(f)
        except OSError:
            pass
    m.drive_st_cache = None
    m.guard_st.update(wait=False, lost=0, low=False)
    m._disk_alert_t.clear()
    m.state["guard"] = ""
    SENT.clear()


def up(p):
    day, cam = os.path.basename(os.path.dirname(p)), os.path.basename(os.path.dirname(os.path.dirname(p)))
    m.drive_mark(cam, day, os.path.basename(p), os.path.getsize(p))


def exists(p):
    return os.path.exists(p)


# ---------- mức ----------
ok(m.guard_levels({"min_free_gb": 15, "guard_buffer_gb": 2}) == (15, 13), "mức mặc định: 15 / 13")
ok(m.guard_levels({"min_free_gb": 5, "guard_buffer_gb": 2})[1] >= 11, "cài đặt cũ quá thấp: vẫn trên sàn 10 GB")
ok(m.guard_levels({"min_free_gb": 12, "guard_buffer_gb": 5}) == (12, 11), "đệm quá lớn: mức xoá ép không xuống dưới 11")
ok(m.GUARD_FLOOR_GB == 10, "sàn bắt buộc 10 GB")

# ---------- 1. trên mức lý tưởng: không xoá gì ----------
reset()
ps = [mk("a", D0, h, 0) for h in range(3)]
BASE[0] = 20 + len(ps)
m.guard()
ok(all(exists(p) for p in ps), "còn >= 15 GB: không xoá")

# ---------- 2. dưới 15, có bản đã lên Drive: xoá bản cũ nhất ĐÃ lên Drive, không đụng bản chưa lên ----------
reset()
a = [mk("a", D0, h, 0) for h in range(6)]          # 6 file, 0..5 giờ
for p in a[2:5]:
    up(p)                                           # đã lên: 2, 3, 4 (0, 1 chưa lên; 5 mới nhất)
BASE[0] = 14 + 6                                    # free = 14
m.guard()
ok(exists(a[0]) and exists(a[1]), "file cũ hơn mà CHƯA lên Drive: giữ lại")
ok(not exists(a[2]), "xoá file cũ nhất đã lên Drive")
ok(fake_free(None) >= 15, "về lại mức lý tưởng 15 GB (còn %.0f)" % fake_free(None))
ok(exists(a[5]), "file mới nhất (đang ghi) không đụng")
ok("đã có trên Drive" in m.state["guard"], "trạng thái: " + m.state["guard"])
ok(not SENT, "không báo Telegram khi chỉ xoá bản đã có trên Drive")

# ---------- 3. chỉ còn bản chưa lên Drive, còn trong vùng đệm: CHỜ, không xoá ----------
reset()
json.dump({"disk_on": True}, open(m.ALERT_F, "w"))
a = [mk("a", D0, h, 0) for h in range(5)]
BASE[0] = 14 + 5                                    # free 14: dưới 15 nhưng trên 13
m.guard()
ok(all(exists(p) for p in a), "vùng đệm (14 GB): giữ mọi file chưa lên Drive")
ok(m.guard_st["wait"] and m.guard_public()["wait"], "trạng thái chờ Drive (wait)")
ok("chờ Drive" in m.state["guard"] and "vùng đệm" in logtxt(), "log + trạng thái nói đang dùng vùng đệm")
ok(len(SENT) == 1 and "vùng đệm" in SENT[0], "báo Telegram 1 tin vùng đệm (disk_on bật): " + (SENT[0] if SENT else ""))
m.guard()
ok(len(SENT) == 1, "vòng sau vẫn chờ: không báo lặp")
# Drive tải lên xong file cũ nhất -> xoá được file đó, ra khỏi vùng đệm
up(a[0]); up(a[1])
m.guard()
ok(not exists(a[0]) and exists(a[2]), "Drive tải lên xong: xoá bản đã lên, bản chưa lên vẫn giữ")
ok(fake_free(None) >= 15 and not m.guard_st["wait"], "về 15 GB: hết trạng thái chờ")
ok("về lại" in logtxt(), "log: bộ nhớ về lại")

# ---------- 4. hết vùng đệm (< 13): xoá ép bản cũ nhất dù chưa lên Drive, chỉ tới mức 13 ----------
reset()
json.dump({"disk_on": True}, open(m.ALERT_F, "w"))
a = [mk("a", D0, 0, k * 10) for k in range(6)] + [mk("a", D0, 2, 0), mk("a", D0, 3, 0), mk("a", D0, 4, 0)]   # giờ 0 có 6 đoạn
BASE[0] = 12.5 + 9                                  # free 12.5 < 13
m.guard()
ok(not any(exists(p) for p in a[:6]), "hết vùng đệm: xoá cả giờ cũ nhất (6 đoạn chưa lên Drive)")
ok(exists(a[6]) and exists(a[8]), "chỉ xoá giờ cũ nhất, phần sau giữ")
ok(fake_free(None) >= 13, "trên mức xoá ép (còn %.1f)" % fake_free(None))
ok(m.guard_st["lost"] == 6, "đếm 6 đoạn mất (chưa lên Drive)")
ok(any("chưa kịp lên Drive" in t for t in SENT), "báo Telegram xoá bản chưa lên Drive: " + " | ".join(SENT))
ok("hết vùng đệm" in logtxt(), "log: hết vùng đệm")

# ---------- 5. ưu tiên xoá bản đã có trên Drive hoặc camera không dùng Drive, trước bản chưa lên ----------
reset()
a = [mk("a", D0, h, 0) for h in range(4)]           # camera a: chưa lên Drive
b = [mk("b", D1, h, 0) for h in range(3)]           # camera b: không dùng Drive (mới hơn)
BASE[0] = 14 + 7
m.guard()
ok(all(exists(p) for p in a), "bản chưa lên Drive của a giữ nguyên")
ok(not exists(b[0]) and exists(b[2]), "xoá bản cũ nhất của camera không dùng Drive trước")

# ---------- 6. ngoài số ngày giữ trên Drive: không cần chờ ----------
reset()
old = (TODAY - timedelta(days=10)).isoformat()
o = [mk("a", old, h, 0) for h in range(3)] + [mk("a", D1, 0, 0)]
BASE[0] = 14 + 4
m.guard()
ok(not exists(o[0]), "ngày ngoài cửa sổ Drive (3 ngày): xoá luôn, không chờ")

# ---------- 7. dưới sàn 10 GB mà không còn gì để xoá: log + báo ----------
reset()
json.dump({"disk_on": True}, open(m.ALERT_F, "w"))
x = mk("a", D1, 0, 0)                               # chỉ 1 file (đang ghi)
BASE[0] = 9 + 1
m.guard()
ok(exists(x), "file đang ghi không xoá")
ok(m.guard_public()["low"] and "dưới sàn" in logtxt(), "dưới 10 GB: trạng thái low + log")
ok(any("dưới mức bắt buộc" in t for t in SENT), "báo Telegram dưới 10 GB")

# ---------- 8. báo bộ nhớ tắt (mặc định): không gửi ----------
reset()
a = [mk("a", D0, h, 0) for h in range(4)]
BASE[0] = 12 + 4
m.guard()
ok(not SENT, "disk_on tắt (mặc định): không gửi Telegram")
ok(m.alert_conf()["disk_on"] is False, "mặc định disk_on = False")

# ---------- 9. API cài đặt: kiểm giới hạn ----------
from http.server import ThreadingHTTPServer
import threading
m.store_password("adminpass1")
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.H); threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_address[1]
urllib.request.urlopen = real_urlopen


def req(path, body=None, cookie=None):
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode() if body is not None else None,
                               headers={"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})})
    try:
        with urllib.request.urlopen(r, timeout=10) as x:
            return x.status, json.loads(x.read() or b"null"), x.headers.get("Set-Cookie")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null"), None


st, _, ck = req("/api/login", {"password": "adminpass1"})
ADM = "cctv_s=" + ck.split(";")[0].partition("=")[2] if ck else None
ok(bool(ADM), "đăng nhập quản trị (test)")
ok(req("/api/settings", {"min_free_gb": 9}, ADM)[0] == 400, "giữ trống 9 GB: từ chối (dưới sàn)")
ok(req("/api/settings", {"min_free_gb": 15, "guard_buffer_gb": 5}, ADM)[0] == 400, "15 - đệm 5 = 10 < 11: từ chối")
st, j, _ = req("/api/settings", {"min_free_gb": 16, "guard_buffer_gb": 3}, ADM)
ok(st == 200 and j["min_free_gb"] == 16 and j["guard_buffer_gb"] == 3, "16 GB + đệm 3: lưu được")
st, j, _ = req("/api/status", None, ADM)
ok(st == 200 and j["disk"]["soft"] == 16 and j["disk"]["force_at"] == 13 and j["disk"]["floor"] == 10, "status.disk có soft/force_at/floor: " + json.dumps(j["disk"]))
st, j, _ = req("/api/alerts", {"disk_on": True}, ADM)
ok(st == 200 and j["disk_on"] is True, "bật báo bộ nhớ qua /api/alerts")
srv.shutdown()
