"""Nhiều tài khoản: quản trị + người xem. Chạy máy chủ HTTP thật của cctv.py ở cổng tạm, gọi qua urllib.
python3 tests/test_users.py src/cctv.py"""
import json, os, sys, tempfile, threading, time, importlib.util, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T; m.PTZ_F = T + "/ptz_state.json"
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"; m.REC = T + "/rec"; m.SD_DIR = T + "/sd"
open(T + "/index.html", "w").write("<!DOCTYPE html><title>x</title>")
m.ALLOWED = [m.ipaddress.ip_network("127.0.0.0/8")]
m.time.sleep = lambda s: None               # bỏ chờ 1 giây khi sai mật khẩu
RTC = {"n": 0}
m.mtx = lambda method, path, body=None: {"items": [{}] * RTC["n"]} if "webrtcsessions" in path else {"items": []}
m.status = lambda: {"cams": [{"id": c["id"], "group": c.get("group", ""), "url": "rtsp://u:***@h/x", "url_sub": "", "enc": "x", "enc_opt": "auto"} for c in m.cams()],
                    "settings": {}, "archive": "a", "guard": "g", "disk": {}, "sd": {}, "device": {}, "now": ""}
m.save(m.CAMS_F, [{"id": "a1", "name": "A1", "group": "VL", "url": "rtsp://x"}, {"id": "b1", "name": "B1", "group": "Nhà", "url": "rtsp://y"},
                  {"id": "c1", "name": "C1", "url": "rtsp://z"}])
os.makedirs(T + "/rec/a1/2026-12-16"); os.makedirs(T + "/rec/b1/2026-12-16")
m.store_password("adminpass1")
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)


def req(path, data=None, cookie=None):
    h = {"Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = "cctv_s=" + cookie
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=None if data is None else json.dumps(data).encode(), headers=h,
                               method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(r) as x:
            ck = (x.headers.get("Set-Cookie") or "").split(";")[0].partition("=")[2]
            b = x.read()
            return x.status, (json.loads(b) if "json" in (x.headers.get("Content-Type") or "") else b.decode()), ck
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b), ""
        except ValueError:
            return e.code, b.decode(errors="replace"), ""


# quản trị: đăng nhập như cũ (không tên đăng nhập), phiên cũ dạng ts.sig vẫn dùng được
st, j, ADM = req("/api/login", {"password": "adminpass1"})
ok(st == 200 and ADM and not ADM.startswith("u."), "quản trị đăng nhập bằng mật khẩu như cũ (để trống tên)")
st, j, _ = req("/api/status", cookie=ADM)
ok(st == 200 and j["me"]["role"] == "admin" and len(j["cams"]) == 3 and j["cams"][0]["url"], "quản trị: thấy mọi camera + link (đã che)")
ok(req("/api/login", {"username": "admin", "password": "adminpass1"})[0] == 200, "tên đăng nhập 'admin' cũng là quản trị")

# thêm người xem (chỉ nhóm VL) -> mã mời
st, j, _ = req("/api/users", {"name": "Bé Na", "username": "Na", "groups": ["VL"]}, ADM)
code, uid = j.get("code"), j.get("user", {}).get("id")
ok(st == 200 and code and len(code) == 14 and j["user"]["username"] == "na" and j["user"]["groups"] == ["VL"] and not j["user"]["has_pw"],
   "thêm người xem: trả mã mời, tên đăng nhập chữ thường, nhóm VL, chưa có mật khẩu")
ok(req("/api/users", {"name": "X", "username": "na"}, ADM)[0] == 400, "trùng tên đăng nhập: từ chối")
ok(req("/api/users", {"name": "X", "username": "a b"}, ADM)[0] == 400 and req("/api/users", {"name": "X", "username": "admin"}, ADM)[0] == 400,
   "tên đăng nhập sai dạng / 'admin': từ chối")
raw = open(m.USERS_F).read()
ok(code not in raw and "adminpass1" not in raw, "users.json không chứa mã mời thô")
ok(req("/api/login", {"username": "na", "password": "whatever1"})[0] == 401, "chưa đặt mật khẩu: không đăng nhập được")
st, html, _ = req("/?invite=1")
ok(st == 200 and "/api/invite" in html and "Mã mời" in html, "trang đăng nhập có form mã mời")
ok(req("/api/invite", {"code": "AAAA-BBBB-CCCC", "password": "nana12345"})[0] == 401, "mã mời sai: từ chối")
m.fails.clear()
ok(req("/api/invite", {"code": code.lower(), "password": "short"})[0] == 400, "mật khẩu ngắn: từ chối")
st, j, NA = req("/api/invite", {"code": code.lower(), "password": "nana12345"})
ok(st == 200 and NA.startswith("u."), "mã mời đúng (chữ thường cũng được): đặt mật khẩu, đăng nhập luôn")
ok(req("/api/invite", {"code": code, "password": "nana12345"})[0] == 401, "mã mời chỉ dùng 1 lần")
m.fails.clear()

# quyền người xem
st, j, _ = req("/api/status", cookie=NA)
ok(st == 200 and j["me"]["role"] == "viewer" and [c["id"] for c in j["cams"]] == ["a1"] and j["cams"][0]["url"] == "" and j["cams"][0]["enc"] == "" and j["archive"] == "",
   "người xem: chỉ thấy camera nhóm VL, không có link RTSP/trạng thái tối ưu: " + json.dumps(j["cams"]))
ok(req("/api/days?cam=a1", cookie=NA)[0] == 200 and req("/api/days?cam=b1", cookie=NA)[0] == 403, "ngày ghi: camera được phép 200, camera khác 403")
ok(req("/api/segments?cam=b1&date=2026-12-16", cookie=NA)[0] == 403, "đoạn ghi camera khác: 403")
ok(req("/media/int/b1/2026-12-16/01-00-00-000000.mp4", cookie=NA)[0] == 403, "video camera khác: 403")
ok(req("/media/int/a1/2026-12-16/01-00-00-000000.mp4", cookie=NA)[0] == 404, "video camera được phép: qua kiểm quyền (file không có -> 404)")
ok(req("/media/int/a1/2026-12-16/01-00-00-000000.mp4?dl=1", cookie=NA)[0] == 403, "người xem không tải file gốc")
ok(req("/thumb/b1/2026-12-16/01-00-00-000000.jpg", cookie=NA)[0] == 403, "ảnh sự kiện camera khác: 403")
ok(req("/api/hls/b1_alt/index.m3u8", cookie=NA)[0] == 403, "HLS camera khác (cả path _alt): 403")
for p in ("/api/metrics", "/api/storage", "/api/users"):
    ok(req(p, cookie=NA)[0] == 403, f"người xem GET {p}: 403")
for p, d in (("/api/cameras", {"name": "x", "url": "rtsp://h/x"}), ("/api/settings", {"keep_days": 9}), ("/api/storage/delete", {}),
             ("/api/cameras/a1/hide", {"hidden": True}), ("/api/cameras/order", {"ids": []}), ("/api/users", {"name": "h", "username": "hack"}),
             ("/api/cameras/a1/delete", {}), ("/api/archive-now", {})):
    ok(req(p, d, NA)[0] == 403, f"người xem POST {p}: 403")
ok(len(m.cams()) == 3 and not m.load(m.SET_F, {}).get("keep_days"), "các lệnh bị chặn không thay đổi gì")
st, j, _ = req("/api/whep/b1_alt", {}, NA)
ok(st == 403, "WebRTC camera khác: 403")
RTC["n"] = 12
ok(req("/api/whep/a1_alt", {}, NA)[0] == 503, "PhoneNVR đã phục vụ 12 phiên WebRTC: người xem nhận 503")
RTC["n"] = 0

# người xem đổi mật khẩu của mình -> phiên cũ hết hạn, phiên mới dùng được
st, j, NA2 = req("/api/password", {"old": "nana12345", "password": "nana67890"}, NA)
ok(st == 200 and NA2 and NA2 != NA, "người xem đổi mật khẩu của mình")
ok(req("/api/status", cookie=NA)[0] == 401 and req("/api/status", cookie=NA2)[0] == 200, "đổi mật khẩu: thiết bị khác (phiên cũ) bị đăng xuất")
ok(req("/api/login", {"username": "NA", "password": "nana67890"})[0] == 200, "đăng nhập bằng tên + mật khẩu mới (không phân biệt hoa thường)")
ok(req("/api/status", cookie=ADM)[0] == 200, "người xem đổi mật khẩu không ảnh hưởng quản trị")

# quản trị: sửa nhóm, khoá, cấp mã mới, xoá
st, j, _ = req("/api/users", {"id": uid, "name": "Bé Na", "username": "na", "groups": None}, ADM)
st, j, _ = req("/api/status", cookie=NA2)
ok(len(j["cams"]) == 3, "đổi sang mọi nhóm: thấy cả 3 camera ngay (không cần đăng nhập lại)")
req("/api/users", {"id": uid, "name": "Bé Na", "username": "na", "groups": [""]}, ADM)
ok([c["id"] for c in req("/api/status", cookie=NA2)[1]["cams"]] == ["c1"], "nhóm \"\" = camera chưa nhóm")
req(f"/api/users/{uid}/disable", {"disabled": True}, ADM)
ok(req("/api/status", cookie=NA2)[0] == 401, "khoá: đăng xuất ngay")
st, j, _ = req("/api/login", {"username": "na", "password": "nana67890"})
ok(st == 403 and "khoá" in j["error"], "khoá: đăng nhập báo tài khoản bị khoá")
req(f"/api/users/{uid}/disable", {"disabled": False}, ADM)
st, j, NA3 = req("/api/login", {"username": "na", "password": "nana67890"})
ok(st == 200, "mở khoá: đăng nhập lại được")
st, j, _ = req(f"/api/users/{uid}/invite", {}, ADM)
ok(st == 200 and j.get("code") and req("/api/status", cookie=NA3)[0] == 401 and req("/api/login", {"username": "na", "password": "nana67890"})[0] == 401,
   "cấp mã mới: bỏ mật khẩu cũ, đăng xuất mọi thiết bị")
m.fails.clear()
st, j, _ = req("/api/users", cookie=ADM)
u = j["users"][0]
ok(st == 200 and u["invite_exp"] and not u["has_pw"] and "hash" not in u and "salt" not in u and "invite" not in u, "danh sách người dùng: không lộ băm/mã")
ok(req(f"/api/users/{uid}/delete", {}, ADM)[0] == 200 and req("/api/users", cookie=ADM)[1]["users"] == [], "xoá người dùng")
ok(req("/api/status", cookie="u.x.1.1.abc")[0] == 401 and req("/api/status", cookie="1.abc")[0] == 401, "cookie giả: 401")
srv.shutdown()
