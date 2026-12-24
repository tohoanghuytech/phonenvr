"""Nút "Không phải người": xoá lần có người khỏi json ngày + ảnh, nhớ vật vào ignore.json, danh sách, bỏ đánh dấu, quyền.
Chạy máy chủ HTTP thật của cctv.py ở cổng tạm, gọi qua urllib.  python3 tests/test_notperson.py src/cctv.py"""
import json, os, sys, tempfile, threading, importlib.util, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T; m.PTZ_F = T + "/ptz_state.json"
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"; m.REC = T + "/rec"; m.SD_DIR = T + "/sd"
m.META = T + "/meta"; m.SD_MNT = T + "/sdm"
open(T + "/index.html", "w").write("<!DOCTYPE html><title>x</title>")
m.ALLOWED = [m.ipaddress.ip_network("127.0.0.0/8")]
m.time.sleep = lambda s: None
LOGS = []
m.log = lambda s: LOGS.append(s)
m.drive_ready = lambda: False
m.save(m.CAMS_F, [{"id": "a1", "name": "A1", "group": "VL", "url": "rtsp://x"}, {"id": "b1", "name": "B1", "group": "Nhà", "url": "rtsp://y"}])
m.store_password("adminpass1")
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
DAY, SEG, SEG2 = "2026-12-20", "08-00-00-000001.mp4", "08-15-00-000002.mp4"
MD = f"{m.META}/a1/{DAY}"


def req(path, data=None, cookie=None, raw=False):
    h = {"Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = "cctv_s=" + cookie
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=None if data is None else json.dumps(data).encode(), headers=h,
                               method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(r) as x:
            ck = (x.headers.get("Set-Cookie") or "").split(";")[0].partition("=")[2]
            b = x.read()
            return x.status, (b if raw else json.loads(b) if "json" in (x.headers.get("Content-Type") or "") else b.decode()), ck
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b), ""
        except ValueError:
            return e.code, b.decode(errors="replace"), ""


def jpeg(w, h, tag):
    """JPEG tối giản đủ đoạn SOF0 để đọc cỡ (nội dung không cần giải mã được) + nhãn để phân biệt ảnh."""
    sof = b"\xff\xc0" + (17).to_bytes(2, "big") + b"\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x03" + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    return b"\xff\xd8" + b"\xff\xe0" + (2 + len(tag)).to_bytes(2, "big") + tag + sof + b"\xff\xd9"


def setup():
    os.makedirs(MD, exist_ok=True)
    for f in os.listdir(MD):
        os.remove(os.path.join(MD, f))
    meta = {SEG: {"v": 4, "people": [[1.0, 5.0], [20.0, 30.0], [40.0, 50.0], [60.0, 70.0]], "shots": [2.0, None, 45.0, 65.0],
                  "shot_boxes": [[[100, 50, 160, 250]], None, [[300, 60, 380, 260], [10, 10, 60, 120]], [[5, 5, 50, 90]]],
                  "thumb": {"w": 160, "h": 90, "cols": 10, "t": [0.0]}, "frames": 200, "audio": True},
            SEG2: {"v": 4, "people": [[3.0, 9.0], [100.0, 110.0]], "shots": [4.0, 101.0], "frames": 200, "audio": False}}   # ảnh cũ: chưa có shot_boxes
    m.np_save(f"{m.META}/a1/{DAY}.json", meta)
    for k in (0, 2, 3):
        open(f"{MD}/08-00-00-000001-s{k}.jpg", "wb").write(jpeg(320, 180, b"s%d" % k))
    for k in (0, 1):
        open(f"{MD}/08-15-00-000002-s{k}.jpg", "wb").write(jpeg(320, 180, b"o%d" % k))
    os.makedirs(f"{m.REC}/a1/{DAY}", exist_ok=True)
    for n in (SEG, SEG2):
        open(f"{m.REC}/a1/{DAY}/{n}", "wb").write(b"x" * 10)


def tag(p):
    b = open(p, "rb").read()
    return b[6:8]


setup()
st, j, ADM = req("/api/login", {"password": "adminpass1"})
ok(st == 200 and ADM, "quản trị đăng nhập")
ok(m.np_jpeg_size(jpeg(320, 180, b"xx")) == (320, 180) and m.np_jpeg_size(b"abc") is None, "đọc cỡ ảnh JPEG từ đoạn SOF")

# /api/segments trả shot_boxes (để trang biết ảnh nào học được)
st, segs, _ = req(f"/api/segments?cam=a1&date={DAY}", cookie=ADM)
s1 = next((x for x in segs if x["url"].split("?")[0].endswith(SEG)), {}) if st == 200 else {}
s2 = next((x for x in segs if x["url"].split("?")[0].endswith(SEG2)), {}) if st == 200 else {}
ok(s1.get("shot_boxes") and len(s1["shot_boxes"]) == 4 and "shot_boxes" not in s2 and "rev" not in s1, "segments: có shot_boxes khi worker đã lưu, chưa có rev")

# kiểm dữ liệu vào: cam/ngày/đoạn/k sai định dạng
bad = [{"cam": "../a1", "day": DAY, "seg": SEG, "k": 0}, {"cam": "a1", "day": "2026-12-20/../x", "seg": SEG, "k": 0},
       {"cam": "a1", "day": DAY, "seg": "../../etc/passwd", "k": 0}, {"cam": "a1", "day": DAY, "seg": "08-00-00-000001-s0.jpg", "k": 0},
       {"cam": "a1", "day": DAY, "seg": SEG, "k": "0"}, {"cam": "a1", "day": DAY, "seg": SEG, "k": -1}, {"cam": "a1", "day": DAY, "seg": SEG, "k": True},
       {"cam": "A1", "day": DAY, "seg": SEG, "k": 0}]
ok(all(req("/api/notperson", b, ADM)[0] == 400 for b in bad), "cam/ngày/đoạn/k sai định dạng: 400")
ok(req("/api/notperson", {"cam": "zz9", "day": DAY, "seg": SEG, "k": 0}, ADM)[0] == 404, "camera không có: 404")
ok(req("/api/notperson", {"cam": "a1", "day": "2026-12-01", "seg": SEG, "k": 0}, ADM)[0] == 404, "ngày không có json: 404")
ok(req("/api/notperson", {"cam": "a1", "day": DAY, "seg": SEG, "k": 4}, ADM)[0] == 404, "k vượt số lần có người: 404")

# người xem: không được đánh dấu, không xem được danh sách/ảnh
st, j, _ = req("/api/users", {"name": "Na", "username": "na", "groups": ["VL"]}, ADM)
code = j.get("code")
st, j, VW = req("/api/invite", {"code": code, "password": "viewerpass1"})
ok(VW, "tạo người xem")
ok(req("/api/notperson", {"cam": "a1", "day": DAY, "seg": SEG, "k": 0}, VW)[0] == 403, "người xem bấm: 403")
ok(req("/api/notperson?cam=a1", cookie=VW)[0] == 403, "người xem xem danh sách: 403")
ok(req("/api/notperson", {"cam": "a1", "day": DAY, "seg": SEG, "k": 0})[0] == 401, "chưa đăng nhập: 401")
ok(json.load(open(f"{m.META}/a1/{DAY}.json"))[SEG]["people"][0] == [1.0, 5.0], "các lần bị từ chối không sửa gì")

# đánh dấu lần 2 (có ảnh, 2 ô) -> xoá, ảnh dồn, nhớ vật
st, j, _ = req("/api/notperson", {"cam": "a1", "day": DAY, "seg": SEG, "k": 2}, ADM)
ok(st == 200 and j.get("ok") and j.get("learned") is True, f"bấm trên ảnh có ô người: xoá + học ({st})")
mj = json.load(open(f"{m.META}/a1/{DAY}.json"))[SEG]
ok(mj["people"] == [[1.0, 5.0], [20.0, 30.0], [60.0, 70.0]] and mj["shots"] == [2.0, None, 65.0], "json: bỏ đúng lần thứ 2 ở people + shots")
ok(mj["shot_boxes"] == [[[100, 50, 160, 250]], None, [[5, 5, 50, 90]]], "json: shot_boxes song song")
ok(mj["rev"] == 1 and mj["np"] == 1 and mj["thumb"] and mj["frames"] == 200, "json: rev/np tăng, trường khác giữ nguyên")
ok(j["seg"]["people"] == mj["people"] and j["seg"]["rev"] == 1, "trả về dữ liệu mới của đoạn cho trang cập nhật ngay")
fs = sorted(f for f in os.listdir(MD) if f.startswith("08-00-00-000001-s"))
ok(fs == ["08-00-00-000001-s0.jpg", "08-00-00-000001-s2.jpg"] and tag(f"{MD}/08-00-00-000001-s2.jpg") == b"s3",
   f"ảnh: bỏ -s2, -s3 dồn thành -s2 ({fs})")
ign = json.load(open(f"{m.META}/a1/ignore.json"))
it = ign["items"][0] if ign.get("items") else {}
ok(len(ign["items"]) == 1 and it["boxes"] == [[300, 60, 380, 260], [10, 10, 60, 120]] and it["w"] == 320 and it["h"] == 180
   and it["day"] == DAY and it["seg"] == SEG and it["t"] == 45.0 and m.NP_ID_RE.match(it["id"]) and it["img"] == it["id"],
   "ignore.json: mục mới có các ô, cỡ ảnh, nguồn")
ok(tag(f"{m.META}/a1/ignore/{it['img']}.jpg") == b"s2", "chép ảnh sự kiện sang ignore/<id>.jpg (worker tính ảnh mẫu từ đó)")
st, segs, _ = req(f"/api/segments?cam=a1&date={DAY}", cookie=ADM)
s1 = next(x for x in segs if x["url"].split("?")[0].endswith(SEG))
ok(s1["people"] == mj["people"] and s1["rev"] == 1, "segments trả dữ liệu đã sửa + rev")

# lần không có ảnh (shots None) -> xoá được, không học
st, j, _ = req("/api/notperson", {"cam": "a1", "day": DAY, "seg": SEG, "k": 1}, ADM)
mj = json.load(open(f"{m.META}/a1/{DAY}.json"))[SEG]
ok(st == 200 and j["learned"] is False and mj["people"] == [[1.0, 5.0], [60.0, 70.0]] and mj["shots"] == [2.0, 65.0], "lần không có ảnh: chỉ xoá")
fs = sorted(f for f in os.listdir(MD) if f.startswith("08-00-00-000001-s"))
ok(fs == ["08-00-00-000001-s0.jpg", "08-00-00-000001-s1.jpg"] and tag(f"{MD}/08-00-00-000001-s1.jpg") == b"s3", f"ảnh dồn đúng khi có lỗ ({fs})")

# ảnh cũ chưa có shot_boxes: xoá được, không học
st, j, _ = req("/api/notperson", {"cam": "a1", "day": DAY, "seg": SEG2, "k": 0}, ADM)
m2 = json.load(open(f"{m.META}/a1/{DAY}.json"))[SEG2]
ok(st == 200 and j["learned"] is False and m2["people"] == [[100.0, 110.0]] and m2["shots"] == [101.0] and "shot_boxes" not in m2,
   "đoạn cũ chưa có shot_boxes: xoá, báo không học được")
ok(tag(f"{MD}/08-15-00-000002-s0.jpg") == b"o1" and not os.path.exists(f"{MD}/08-15-00-000002-s1.jpg"), "ảnh đoạn cũ cũng dồn")
ok(len(json.load(open(f"{m.META}/a1/ignore.json"))["items"]) == 1, "không thêm mục bỏ qua khi không học được")
ok(any("chỉ xoá" in x for x in LOGS) and any("đã nhớ" in x for x in LOGS), "ghi log từng lần")

# xoá hết lần có người của đoạn -> bỏ luôn shots/shot_boxes rỗng
req("/api/notperson", {"cam": "a1", "day": DAY, "seg": SEG2, "k": 0}, ADM)
m2 = json.load(open(f"{m.META}/a1/{DAY}.json"))[SEG2]
ok(m2["people"] == [] and "shots" not in m2 and m2["rev"] == 2 and not [f for f in os.listdir(MD) if f.startswith("08-15-00-000002-s")],
   "xoá hết: people rỗng, bỏ shots, không còn ảnh")

# danh sách + ảnh + bỏ đánh dấu
st, j, _ = req("/api/notperson", {"cam": "a1", "day": DAY, "seg": SEG, "k": 0}, ADM)   # học thêm 1 vật
st, j, _ = req("/api/notperson?cam=a1", cookie=ADM)
items = j.get("items", [])
ok(st == 200 and len(items) == 2 and items[0]["boxes"] == [[100, 50, 160, 250]] and items[1]["t"] == 45.0, "danh sách: mới nhất trước")
ok(all(x["img"] == f"/api/notperson/a1/{x['id']}.jpg" and x["fw"] == 640 for x in items), "danh sách: địa chỉ ảnh, cỡ khung gốc")
st, b, _ = req(items[0]["img"], cookie=ADM, raw=True)
ok(st == 200 and b[6:8] == b"s0", "tải được ảnh vật đã đánh dấu")
ok(req(items[0]["img"], cookie=VW)[0] == 403 and req("/api/notperson/a1/zzzzzzzzzzzz.jpg", cookie=ADM)[0] == 404, "ảnh: người xem 403, tên lạ 404")
ok(req("/api/notperson?cam=../x", cookie=ADM)[0] == 400 and req("/api/notperson?cam=b1", cookie=ADM)[1] == {"items": []}, "danh sách: cam sai 400, camera chưa có: rỗng")
ok(req(f"/api/notperson/a1/{items[0]['id']}/delete", {}, VW)[0] == 403, "người xem bỏ đánh dấu: 403")
ok(req("/api/notperson/a1/000000000000/delete", {}, ADM)[0] == 404, "bỏ đánh dấu mục không có: 404")
st, j, _ = req(f"/api/notperson/a1/{items[0]['id']}/delete", {}, ADM)
left = json.load(open(f"{m.META}/a1/ignore.json"))["items"]
ok(st == 200 and [x["id"] for x in left] == [items[1]["id"]] and not os.path.exists(f"{m.META}/a1/ignore/{items[0]['id']}.jpg")
   and os.path.exists(f"{m.META}/a1/ignore/{items[1]['id']}.jpg"), "bỏ đánh dấu: xoá mục + ảnh của nó, giữ mục khác")

# ignore.json hỏng không làm sập
open(f"{m.META}/a1/ignore.json", "w").write("[1,2")
ok(req("/api/notperson?cam=a1", cookie=ADM)[1] == {"items": []}, "ignore.json hỏng: danh sách rỗng, không lỗi")

# giới hạn NP_MAX: bỏ mục cũ nhất + ảnh của nó
m.NP_MAX = 2
import shutil; shutil.rmtree(f"{m.META}/a1/ignore"); os.remove(f"{m.META}/a1/ignore.json")
for _ in range(3):
    setup()
    req("/api/notperson", {"cam": "a1", "day": DAY, "seg": SEG, "k": 0}, ADM)
left = json.load(open(f"{m.META}/a1/ignore.json"))["items"]
ok(len(left) == 2 and sorted(os.listdir(f"{m.META}/a1/ignore")) == sorted(x["id"] + ".jpg" for x in left), "quá NP_MAX: bỏ mục cũ nhất cùng ảnh")
srv.shutdown()
os.system(f"rm -rf {T}")
