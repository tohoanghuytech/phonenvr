"""Tải một đoạn video (/api/export): kiểm tham số, chọn đoạn + điểm cắt, tên file, quyền, giới hạn cùng lúc,
ffmpeg thật trên file fMP4 giả giống MediaMTX (H.264/H.265 + tiếng pcm_mulaw hoặc AAC), đoạn chỉ còn trên Drive.
python3 tests/test_export.py src/cctv.py"""
import json, os, sys, tempfile, threading, time, subprocess, importlib.util, urllib.request, urllib.error, functools
from datetime import date, timedelta
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
SimpleHTTPRequestHandler.log_message = lambda *a: None
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T; m.PTZ_F = T + "/ptz_state.json"
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"
m.REC = T + "/rec"; m.SD_MNT = T + "/sdm"; m.SD_DIR = T + "/sdm/cctv"; m.CACHE = T + "/cache"; m.META = T + "/meta"
m.EXPORT_DIR = T + "/export"
LOGS = []
m.log = lambda s: LOGS.append(s)
m.sd_mounted = lambda: False
m.mtx_list = lambda cam, a=None, b=None: []
m.drive_ready = lambda: False
m.drive_meta_get = lambda cam, day: {}
open(T + "/index.html", "w").write("<!DOCTYPE html><title>x</title>")
m.ALLOWED = [m.ipaddress.ip_network("127.0.0.0/8")]
m.time.sleep = lambda s: None
m.status = lambda: {"cams": [{"id": c["id"], "group": c.get("group", ""), "url": "", "url_sub": "", "enc": "", "enc_opt": ""} for c in m.cams()],
                    "settings": {}, "archive": "", "guard": "", "disk": {}, "sd": {}, "device": {}, "now": ""}
ok_n = [0, 0]


def ok(c, msg):
    ok_n[0 if c else 1] += 1
    print(("PASS " if c else "FAIL ") + msg)


DAY = (date.today() - timedelta(days=1)).isoformat()
PREV = (date.today() - timedelta(days=2)).isoformat()
m.save(m.CAMS_F, [{"id": "a", "name": "Cổng Đường số 1", "group": "VL", "url": "rtsp://x"},
                  {"id": "h", "name": "H265", "group": "VL", "url": "rtsp://x"},
                  {"id": "c", "name": "AAC", "group": "VL", "url": "rtsp://x"},
                  {"id": "mix", "name": "Mix", "group": "VL", "url": "rtsp://x"},
                  {"id": "d", "name": "Drive", "group": "VL", "url": "rtsp://x"},
                  {"id": "b", "name": "B", "group": "Nhà", "url": "rtsp://x"}])


def mk(path, secs, vc="libx264", ac="pcm_mulaw"):
    """File fMP4 giống MediaMTX ghi: khung khoá mỗi 2 giây, tiếng 8 kHz."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-y", "-threads", "2", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=15", "-f", "lavfi", "-i", "sine=f=440:sample_rate=8000",
           "-t", str(secs), "-c:v", vc, "-threads", "2", "-g", "30", "-pix_fmt", "yuv420p"]
    cmd += ["-x265-params", "log-level=error"] if vc == "libx265" else []
    cmd += ["-c:a", ac] + (["-b:a", "32k"] if ac == "aac" else [])
    # mp4 không nhận pcm_mulaw: dùng mov phân mảnh (cùng hộp moof/mdat như fMP4 của MediaMTX)
    cmd += ["-movflags", "+frag_keyframe+empty_moov", "-f", "mov" if ac != "aac" else "mp4", path]
    subprocess.run(cmd, check=True)
    return path


def segs(cam, day, starts, secs=20, **kw):
    d = os.path.join(m.REC, cam, day)
    names = [f"{s}-000001.mp4" for s in starts]
    for n in names:
        mk(os.path.join(d, n), secs, **kw)
    m.write_index(d, {n: float(secs) for n in names})
    return names


segs("a", DAY, ["08-00-00", "08-00-20", "08-00-40"])
segs("a", PREV, ["23-59-50"])                  # phủ sang 00:00–00:10 của DAY
segs("h", DAY, ["09-00-00", "09-00-20"], vc="libx265")
segs("c", DAY, ["10-00-00"], ac="aac")
segs("mix", DAY, ["11-00-00"]); segs("mix", DAY, ["11-00-20"], vc="libx265")
H8 = 8 * 3600


def probe(p, entry, sel="v:0"):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", sel, "-show_entries", entry, "-of", "csv=p=0", p], capture_output=True, text=True)
    return r.stdout.strip()


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                                capture_output=True, text=True).stdout.strip() or 0)


# ---------- kiểm tham số ----------
A = m.export_args
ok(A({"cam": "a", "day": DAY, "start": "100", "end": "200"}) == ("a", DAY, 100.0, 200.0), "tham số đúng: trả (cam, ngày, giây, giây)")
for q, why in (({"cam": "../a", "day": DAY, "start": "1", "end": "9"}, "camera có ../"),
               ({"cam": "a", "day": "2026-13-45", "start": "1", "end": "9"}, "ngày không có thật"),
               ({"cam": "a", "day": "../../etc", "start": "1", "end": "9"}, "ngày lạ"),
               ({"cam": "a", "day": DAY, "start": "x", "end": "9"}, "giờ không phải số"),
               ({"cam": "a", "day": DAY, "start": "nan", "end": "9"}, "NaN"),
               ({"cam": "a", "day": DAY, "start": "9", "end": "9"}, "kết thúc = bắt đầu"),
               ({"cam": "a", "day": DAY, "start": "90", "end": "9"}, "kết thúc trước bắt đầu"),
               ({"cam": "a", "day": DAY, "start": "86000", "end": "86500"}, "quá 24 giờ"),
               ({"cam": "a", "day": DAY, "start": "-5", "end": "9"}, "giờ âm"),
               ({"cam": "a", "day": DAY, "start": "0", "end": "1801"}, "dài hơn 30 phút"),
               ({"cam": "a", "day": DAY}, "thiếu giờ")):
    ok(isinstance(A(q), str), "từ chối: " + why + f" -> {A(q)}")
ok(A({"cam": "a", "day": DAY, "start": "0", "end": "1800"}) == ("a", DAY, 0.0, 1800.0), "đúng 30 phút: được")

# ---------- chọn đoạn + điểm cắt ----------
P = m.export_plan("a", DAY, H8 + 10, H8 + 50)
ok([p["name"] for p in P] == ["08-00-00-000001.mp4", "08-00-20-000001.mp4", "08-00-40-000001.mp4"], "chọn đúng 3 đoạn phủ 08:00:10–08:00:50")
ok(P[0]["in"] == 10 and P[0]["out"] is None and P[1]["in"] == 0 and P[1]["out"] is None and P[2]["in"] == 0 and P[2]["out"] == 10,
   "điểm cắt: đoạn đầu vào ở giây 10, đoạn cuối ra ở giây 10: " + json.dumps([(p["in"], p["out"]) for p in P]))
ok(all(p["path"] and p["path"].startswith(m.REC) for p in P), "đường dẫn file nằm trong thư mục ghi")
sz = [os.path.getsize(p["path"]) for p in P]
ok(abs(sum(p["bytes"] for p in P) - (sz[0] / 2 + sz[1] + sz[2] / 2)) < 3, "ước lượng dung lượng theo tỉ lệ thời gian trong đoạn")
P = m.export_plan("a", DAY, H8 + 22, H8 + 30)
ok(len(P) == 1 and P[0]["in"] == 2 and P[0]["out"] == 10, "khoảng nằm gọn trong 1 đoạn: in 2, out 10")
ok(m.export_plan("a", DAY, H8 + 60, H8 + 120) == [] and m.export_plan("a", DAY, 3600, 3700) == [], "không có bản ghi: danh sách rỗng")
P = m.export_plan("a", DAY, 0, 5)
ok(len(P) == 1 and P[0]["rel"] == f"a/{PREV}/23-59-50-000001.mp4" and P[0]["in"] == 10 and P[0]["out"] == 15,
   "đầu ngày: lấy đoạn bắt đầu 23:59:50 hôm trước (in 10, out 15)")
ok(m.export_plan("zzz", DAY, 0, 100) == [], "camera không có thư mục: rỗng")

# ---------- tên file ----------
ok(m.export_slug("Cổng Đường số 1") == "Cong-Duong-so-1" and m.export_slug("") == "camera" and m.export_slug("../x/\"y") == "x-y",
   "tên camera -> không dấu, không ký tự lạ")
ok(m.export_name("a", DAY, H8 + 10.7) == f"Cong-Duong-so-1_{DAY}_08-00-10.mp4", "tên file: <camera>_<ngày>_<giờ>.mp4")
ok(m.export_name("khong", DAY, 3661) == f"khong_{DAY}_01-01-01.mp4", "camera không có trong cấu hình: dùng mã camera")

# ---------- ffmpeg thật ----------
CPU0 = os.times()
r = m.export_make("a", DAY, H8 + 10, H8 + 50)
ok("path" in r and os.path.exists(r["path"]) and r["path"].startswith(m.EXPORT_DIR), "H.264 + G711: xuất được file trong thư mục tạm")
if "path" in r:
    p = r["path"]
    d = dur(p)
    ok(38 <= d <= 43, f"thời lượng ~40 giây (lệch theo khung khoá): {d:.2f}")
    ok(probe(p, "stream=codec_name") == "h264" and probe(p, "stream=codec_name", "a:0") == "aac" and r["audio"], "hình h264 chép nguyên, tiếng G711 -> AAC")
    ok(probe(p, "stream=channels,bit_rate", "a:0").startswith("1,") , "tiếng AAC mono: " + probe(p, "stream=channels,bit_rate", "a:0"))
    b = open(p, "rb").read()
    ok(0 < b.find(b"moov") < b.find(b"mdat") and b.find(b"moof") < 0, "mp4 thường, moov ở đầu (faststart), không còn phân mảnh")
    ok(r["name"] == f"Cong-Duong-so-1_{DAY}_08-00-10.mp4" and r["size"] == len(b), "trả tên + cỡ file")
    ok(not [x for x in os.listdir(m.EXPORT_DIR) if x.endswith(".txt")], "đã xoá danh sách concat tạm")
r = m.export_make("h", DAY, 9 * 3600 + 5, 9 * 3600 + 35)
ok("path" in r and probe(r["path"], "stream=codec_name,codec_tag_string") == "hevc,hvc1", "H.265: gắn nhãn hvc1 cho iPhone/QuickTime")
ok("path" in r and 28 <= dur(r["path"]) <= 33, "H.265: ~30 giây")
r = m.export_make("c", DAY, 10 * 3600 + 2, 10 * 3600 + 12)
ok("path" in r and probe(r["path"], "stream=codec_name", "a:0") == "aac" and r["audio"], "tiếng AAC sẵn: chép nguyên")
r = m.export_make("a", DAY, 0, 5)
ok("path" in r and 4 <= dur(r["path"]) <= 8, "đầu ngày từ thư mục hôm trước: xuất được")
r = m.export_make("a", DAY, 3600, 3700)
ok(r.get("code") == 404 and "Không có bản ghi" in r["error"], "không có bản ghi: 404 rõ ràng")
r = m.export_make("mix", DAY, 11 * 3600, 11 * 3600 + 40)
ok(r.get("code") == 409 and "đổi kiểu hình" in r["error"], "đổi codec giữa chừng: 409, bảo chọn ngắn hơn")
r = m.export_make("mix", DAY, 11 * 3600 + 21, 11 * 3600 + 39)
ok("path" in r and probe(r["path"], "stream=codec_name") == "hevc", "cùng camera đó, chỉ trong đoạn H.265: được")
# tiếng lỗi -> làm lại chỉ hình
_ff = m.export_ffmpeg
m.export_ffmpeg = lambda cmd, drv: (1, "Error: audio") if "-c:a" in cmd else _ff(cmd, drv)
r = m.export_make("a", DAY, H8 + 2, H8 + 12)
m.export_ffmpeg = _ff
ok("path" in r and not r["audio"] and probe(r["path"], "stream=codec_name", "a:0") == "" and probe(r["path"], "stream=codec_name") == "h264",
   "ffmpeg lỗi với tiếng: tự bỏ tiếng, vẫn ra hình")
ok(any("bỏ tiếng" in x for x in LOGS), "ghi log lần bỏ tiếng")
# ffmpeg hỏng hẳn
m.export_ffmpeg = lambda cmd, drv: (1, "boom")
r = m.export_make("a", DAY, H8 + 2, H8 + 12)
m.export_ffmpeg = _ff
ok(r.get("code") == 500 and not [x for x in os.listdir(m.EXPORT_DIR) if x.endswith(".txt")], "ffmpeg lỗi: 500, không để lại file tạm")

# ---------- Drive ----------
DRV = T + "/drive"
os.makedirs(f"{DRV}/d/{DAY}")
mk(f"{DRV}/d/{DAY}/12-00-00-000001.mp4", 20)
dsz = os.path.getsize(f"{DRV}/d/{DAY}/12-00-00-000001.mp4")
hs = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(SimpleHTTPRequestHandler, directory=DRV))
threading.Thread(target=hs.serve_forever, daemon=True).start()
m.DRIVE_SERVE_PORT = hs.server_address[1]
m.drive_ready = lambda: True
m.drive_day_files = lambda cam, day: {"12-00-00-000001.mp4": (dsz, 20.0)} if (cam, day) == ("d", DAY) else {}
SERVE = {"ok": False}
m.drive_serve = lambda: SERVE["ok"]
P = m.export_plan("d", DAY, 12 * 3600 + 3, 12 * 3600 + 13)
ok(len(P) == 1 and P[0]["src"] == "drive" and P[0]["path"] is None, "đoạn chỉ còn trên Drive: đánh dấu đọc từ Drive")
r = m.export_make("d", DAY, 12 * 3600 + 3, 12 * 3600 + 13)
ok(r.get("code") == 503 and "Google Drive" in r["error"], "Drive không kết nối được: 503 rõ ràng")
SERVE["ok"] = True
r = m.export_make("d", DAY, 12 * 3600 + 3, 12 * 3600 + 13)
ok("path" in r and 9 <= dur(r["path"]) <= 14 and   # máy chủ thử không có Range: có thể đọc từ đầu file
   probe(r["path"], "stream=codec_name", "a:0") == "aac", "Drive: ffmpeg đọc qua rclone serve http, xuất được kèm tiếng")
m.drive_ready = lambda: False

# ---------- dọn file ----------
old = os.path.join(m.EXPORT_DIR, "old.mp4"); open(old, "wb").write(b"x"); os.utime(old, (time.time() - 2000,) * 2)
new = os.path.join(m.EXPORT_DIR, "new.mp4"); open(new, "wb").write(b"x")
m.export_clean()
ok(not os.path.exists(old) and os.path.exists(new), "dọn: xoá file xuất cũ hơn 15 phút, giữ file mới")

# ---------- HTTP: quyền, tải thẳng, làm sẵn, Range, cùng lúc ----------
for x in os.listdir(m.EXPORT_DIR):
    os.remove(os.path.join(m.EXPORT_DIR, x))
m.store_password("adminpass1")
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()


def req(path, data=None, cookie=None, hdr=None):
    h = {"Content-Type": "application/json"} | (hdr or {})
    if cookie:
        h["Cookie"] = "cctv_s=" + cookie
    rq = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=None if data is None else json.dumps(data).encode(), headers=h,
                                method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(rq) as x:
            ck = (x.headers.get("Set-Cookie") or "").split(";")[0].partition("=")[2]
            b = x.read()
            return x.status, (json.loads(b) if "json" in (x.headers.get("Content-Type") or "") else b), ck, x.headers
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b), "", e.headers
        except ValueError:
            return e.code, b, "", e.headers


ADM = req("/api/login", {"password": "adminpass1"})[2]
code = req("/api/users", {"name": "Na", "username": "na", "groups": ["VL"]}, ADM)[1]["code"]
NA = req("/api/invite", {"code": code, "password": "nana12345"})[2]
Q = f"/api/export?cam=a&day={DAY}&start={H8 + 10}&end={H8 + 50}"
ok(req(Q)[0] == 401, "chưa đăng nhập: 401")
st, b, _, hd = req(Q, cookie=ADM)
ok(st == 200 and hd["Content-Type"] == "video/mp4" and b[4:8] == b"ftyp" and int(hd["Content-Length"]) == len(b), "tải thẳng: 200, video/mp4")
ok(hd["Content-Disposition"] == f'attachment; filename="Cong-Duong-so-1_{DAY}_08-00-10.mp4"', "Content-Disposition attachment + tên file: " + str(hd["Content-Disposition"]))
ok(not [x for x in os.listdir(m.EXPORT_DIR) if x.endswith(".mp4")], "tải thẳng xong: đã xoá file tạm")
ok(req(f"/api/export?cam=b&day={DAY}&start=1&end=9", cookie=NA)[0] == 403, "người xem: không được tải (403)")
ok(req(Q + "&prep=1", cookie=NA)[0] == 403, "người xem: camera được phép cũng 403 (người xem không tải file)")
ok(req(f"/api/export?cam=a&day={DAY}&start=1&end=9999", cookie=ADM)[0] == 400, "quá 30 phút -> 400")
NA_ = NA; NA = ADM                 # phần dưới: quản trị làm sẵn + tải
st, j, _, _ = req(Q + "&prep=1", cookie=NA)
ok(st == 200 and j.get("ok") and j["url"].startswith("/api/export?cam=a&id=") and j["size"] > 0 and j["name"].endswith("08-00-10.mp4"),
   "làm sẵn trả url + tên + cỡ: " + json.dumps(j, ensure_ascii=False))
st, b, _, hd = req(j["url"], cookie=NA)
ok(st == 200 and len(b) == j["size"] and "attachment" in hd["Content-Disposition"], "tải file làm sẵn: đủ byte, attachment")
st, b2, _, hd = req(j["url"], cookie=NA, hdr={"Range": "bytes=0-99"})
ok(st == 206 and len(b2) == 100 and hd["Content-Range"] == f"bytes 0-99/{j['size']}" and b2 == b[:100], "Range: 206 đúng đoạn byte")
st, b2, _, _ = req(j["url"], cookie=NA, hdr={"Range": f"bytes={j['size'] + 5}-"})
ok(st == 416, "Range ngoài file: 416")
ok(req(j["url"], cookie=NA)[0] == 200, "tải lại lần 2 (iPhone hay hỏi lại) vẫn được")
ok(req(j["url"], cookie=NA_)[0] == 403, "người xem dùng mã của quản trị: 403")
ok(req(j["url"].replace("cam=a", "cam=h"), cookie=NA)[0] == 404, "mã đúng nhưng sai camera: 404")
ok(req("/api/export?cam=a&id=deadbeefdeadbeef", cookie=NA)[0] == 404, "mã lạ: 404")
ok(req("/api/export?cam=b&id=" + j["url"].split("id=")[1], cookie=NA)[0] == 404, "mã đúng nhưng của camera khác: 404")
ok(req(f"/api/export?cam=a&day={DAY}&start=3600&end=3700", cookie=ADM)[1].get("error") == "Không có bản ghi trong khoảng này", "không có bản ghi: báo lỗi tiếng Việt")
m.export_sem.acquire(); m.export_sem.acquire()
st, j2, _, _ = req(Q, cookie=ADM)
m.export_sem.release(); m.export_sem.release()
ok(st == 429 and "thử lại" in j2["error"], "đã có 2 lượt xuất: lượt thứ 3 nhận 429")
ok(req(Q, cookie=ADM)[0] == 200, "xong lượt trước: xuất lại được (không giữ khoá)")
m.export_jobs[j["url"].split("id=")[1]]["t"] -= 2000
m.export_clean()
ok(req(j["url"], cookie=NA)[0] == 404, "quá 15 phút: file làm sẵn hết hạn")
srv.shutdown(); hs.shutdown()
print(f"\n{ok_n[0]}/{sum(ok_n)} đạt")
sys.exit(1 if ok_n[1] else 0)
