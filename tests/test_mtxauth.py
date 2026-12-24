"""MediaMTX hỏi quyền cctv.py (authMethod: http) + gia hạn phiên cho app TV.
python3 tests/test_mtxauth.py src/cctv.py"""
import json, sys, tempfile, threading, importlib.util, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T; m.PTZ_F = T + "/ptz_state.json"
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"; m.REC = T + "/rec"; m.SD_DIR = T + "/sd"
open(T + "/index.html", "w").write("<!DOCTYPE html><title>x</title>")
m.ALLOWED = [m.ipaddress.ip_network(n) for n in ("127.0.0.0/8", "192.168.0.0/24", "100.64.0.0/10")]
m.time.sleep = lambda s: None
m.mtx = lambda method, path, body=None: {"items": []}
m.status = lambda: {"cams": [{"id": c["id"], "url": "", "url_sub": "", "enc": "", "enc_opt": ""} for c in m.cams()],
                    "settings": {}, "archive": "", "guard": "", "disk": {}, "sd": {}, "device": {}, "now": ""}
m.save(m.CAMS_F, [{"id": "a1", "name": "A1", "groups": ["VL"], "url": "rtsp://x"}, {"id": "b1", "name": "B1", "groups": ["Nhà"], "url": "rtsp://y"}])
m.store_password("adminpass1")
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
fails = 0


def ok(c, msg):
    global fails
    fails += not c
    print(("PASS " if c else "FAIL ") + msg)


def req(path, data=None, cookie=None):
    h = {"Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = "cctv_s=" + cookie
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=None if data is None else json.dumps(data).encode(), headers=h,
                               method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(r) as x:
            return x.status, x.read(), (x.headers.get("Set-Cookie") or "").split(";")[0].partition("=")[2]
    except urllib.error.HTTPError as e:
        return e.code, e.read(), ""


st, _, ADM = req("/api/login", {"password": "adminpass1"})
st, j, _ = req("/api/users", {"name": "TV", "username": "tv", "groups": ["VL"]}, ADM)
code = json.loads(j)["code"]; uid = json.loads(j)["user"]["id"]
st, _, TV = req("/api/invite", {"code": code, "password": "tvpass123"})
ok(ADM and TV.startswith("u."), "có phiên quản trị và phiên người xem 'tv' (nhóm VL)")

A = lambda **k: m.mtx_auth({"ip": "192.168.0.77", "action": "read", "protocol": "rtsp", "path": "a1", "user": "tv", "password": "", **k})
# từ chính PhoneNVR: như cấu hình cũ (read/playback/api/metrics), publish cấm
for act in ("read", "playback", "api", "metrics"):
    ok(m.mtx_auth({"ip": "127.0.0.1", "action": act, "path": "a1", "protocol": "webrtc"}), f"localhost {act}: cho phép")
ok(m.mtx_auth({"ip": "::1", "action": "read", "path": "a1_alt", "protocol": "hls"}), "localhost IPv6 đọc: cho phép")
ok(not m.mtx_auth({"ip": "127.0.0.1", "action": "publish", "path": "a1"}), "localhost publish: cấm")
# luồng tiếng AAC: chỉ ffmpeg trên chính PhoneNVR được đẩy vào "<path>_aac"
ok(m.mtx_auth({"ip": "127.0.0.1", "action": "publish", "path": "a1_aac"}) and m.mtx_auth({"ip": "127.0.0.1", "action": "publish", "path": "a1_alt_aac"}), "localhost publish <path>_aac: cho phép (ffmpeg đổi tiếng)")
ok(not m.mtx_auth({"ip": "127.0.0.1", "action": "publish", "path": "a1_aacx"}) and not m.mtx_auth({"ip": "127.0.0.1", "action": "publish", "path": "a1_alt"}), "localhost publish path khác: vẫn cấm")
ok(not m.mtx_auth({"ip": "192.168.0.77", "action": "publish", "protocol": "rtsp", "path": "a1_aac", "password": "x"}), "máy khác publish _aac: cấm")
# máy trong LAN (TV)
ok(not A(), "LAN đọc RTSP không mật khẩu: từ chối (MediaMTX sẽ hỏi mật khẩu)")
ok(not A(password="sai.sai"), "mật khẩu sai: từ chối")
ok(A(password=TV) and A(password=TV, path="a1_alt"), "phiên người xem, camera nhóm được xem (cả _alt): cho phép")
ok(not A(password=TV, path="b1") and not A(password=TV, path="b1_alt"), "phiên người xem, camera nhóm khác: từ chối")
ok(A(password=ADM, path="b1"), "phiên quản trị: xem mọi camera")
ok(A(password="", token=TV), "phiên gửi dạng token (MediaMTX JWT/bearer): cũng được")
ok(not A(password=TV, protocol="hls") and not A(password=TV, protocol="webrtc"), "LAN qua HLS/WebRTC trực tiếp MediaMTX: từ chối (web đi qua cctv.py)")
ok(not A(password=TV, action="playback") and not A(password=ADM, action="publish") and not A(password=ADM, action="api"), "LAN playback/publish/api: từ chối")
ok(not A(password=ADM, ip="10.0.0.5") and not A(password=ADM, ip="8.8.8.8"), "IP ngoài LAN/Tailscale: từ chối")
ok(A(password=ADM, ip="100.79.1.2"), "IP Tailscale: cho phép")
ok(not A(password=ADM, path="../x") and not A(password=ADM, path="a1/sub"), "path lạ: từ chối")
ok(not m.mtx_auth({"ip": "nope"}) and not m.mtx_auth("x") and not m.mtx_auth(None), "dữ liệu hỏng: từ chối")
# khoá / đổi mã: phiên TV mất hiệu lực ngay
req(f"/api/users/{uid}/disable", {"disabled": True}, ADM)
ok(not A(password=TV), "người xem bị khoá: TV mất quyền xem ngay")
req(f"/api/users/{uid}/disable", {"disabled": False}, ADM)
ok(not A(password=TV), "mở khoá: phiên cũ vẫn hết hiệu lực (khoá = đăng xuất mọi thiết bị)")
st, _, TV = req("/api/login", {"username": "tv", "password": "tvpass123"})
ok(A(password=TV), "mở khoá + đăng nhập lại: xem được")

# quyền xem path AAC theo camera gốc
ok(m.cam_allowed(m.session_user(TV), "a1_aac") and m.cam_allowed(m.session_user(TV), "a1_alt_aac"), "người xem: được xem a1_aac / a1_alt_aac")
ok(not m.cam_allowed(m.session_user(TV), "b1_aac") and not m.cam_allowed(m.session_user(TV), "b1_alt_aac"), "người xem: không xem b1_aac của nhóm khác")
# proxy HLS nhận path _aac (MediaMTX giả trả playlist)
import http.server
class HL(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        HL.seen.append(self.path); b = b"#EXTM3U\n"
        self.send_response(200); self.send_header("Content-Type", "application/vnd.apple.mpegurl"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
HL.seen = []
_ou = m.urllib.request.urlopen
hs = ThreadingHTTPServer(("127.0.0.1", 0), HL); threading.Thread(target=hs.serve_forever, daemon=True).start()
m.urllib.request.urlopen = lambda url, timeout=None, **k: _ou(url.replace("127.0.0.1:8888", f"127.0.0.1:{hs.server_address[1]}") if isinstance(url, str) else url, timeout=timeout, **k)
st, b, _ = req("/api/hls/a1_alt_aac/index.m3u8", cookie=TV)
ok(st == 200 and b.startswith(b"#EXTM3U") and HL.seen and HL.seen[-1].startswith("/a1_alt_aac/index.m3u8"), f"proxy HLS: /api/hls/a1_alt_aac đi tới MediaMTX ({st} {HL.seen[-1:]})")
st, _, _ = req("/api/hls/b1_aac/index.m3u8", cookie=TV)
ok(st == 403, f"proxy HLS: người xem không có quyền b1_aac ({st})")
m.urllib.request.urlopen = _ou
# cấu hình MediaMTX: path regex AAC (ffmpeg chạy khi có người xem, không ghi)
m.shutil.which = lambda x: "/usr/bin/ffmpeg" if x == "ffmpeg" else None
open(T + "/mediamtx.base.yml", "w").write("logLevel: info\n")
m.write_yml(); y = open(T + "/mediamtx.yml").read()
ok('"~^([a-z0-9]+(?:_alt)?)_aac$":' in y and "runOnDemand:" in y and "-c:v copy -c:a aac" in y and "$G1" in y and "record: false" in y.split("_aac$")[1], "mediamtx.yml: path AAC theo nhu cầu, chép nguyên hình, không ghi")
calls = []
m.mtx = lambda method, path, body=None: (calls.append((method, path, body)), {"error": "404"} if method == "GET" else {})[1]
ok(m.apply_aac() and calls[-1][0] == "POST" and calls[-1][1].startswith("/v3/config/paths/add/~%5E") and calls[-1][2]["runOnDemandCloseAfter"] == m.AAC_CLOSE, "MediaMTX đang chạy: thêm path AAC qua API (không khởi động lại)")
m.shutil.which = lambda x: None
ok(m.aac_conf() is None and not m.apply_aac(), "không có ffmpeg: không thêm")

# endpoint HTTP
st, _, _ = req("/api/mtxauth", {"ip": "192.168.0.77", "action": "read", "protocol": "rtsp", "path": "a1", "password": TV})
ok(st == 200, "POST /api/mtxauth cho phép -> 200")
st, _, _ = req("/api/mtxauth", {"ip": "192.168.0.77", "action": "read", "protocol": "rtsp", "path": "b1", "password": TV})
ok(st == 401, "POST /api/mtxauth từ chối -> 401")
st, _, _ = req("/api/mtxauth", {"ip": "192.168.0.77", "action": "read", "protocol": "rtsp", "path": "a1", "password": TV}, cookie=ADM)
ok(st == 200, "/api/mtxauth không cần cookie")
class FakeAddr(m.H):   # giả máy LAN gọi /api/mtxauth: phải bị chặn
    def setup(self):
        super().setup(); self.client_address = ("192.168.0.50", 1)


srv3 = ThreadingHTTPServer(("127.0.0.1", 0), FakeAddr); P3 = srv3.server_address[1]
threading.Thread(target=srv3.serve_forever, daemon=True).start()
try:
    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{P3}/api/mtxauth", data=b'{"ip":"127.0.0.1","action":"read"}', method="POST"))
    ok(False, "máy LAN gọi /api/mtxauth: phải bị chặn")
except urllib.error.HTTPError as e:
    ok(e.code == 403, "máy LAN gọi /api/mtxauth: 403")

# gia hạn phiên
ok(req("/api/renew", {})[0] == 401, "gia hạn khi chưa đăng nhập: 401")
st, _, TV2 = req("/api/renew", {}, TV)
ok(st == 200 and TV2.startswith("u.") and TV2.split(".")[3] >= TV.split(".")[3] and m.session_user(TV2)["id"] == uid, "người xem gia hạn: nhận phiên mới cùng tài khoản")
ok(A(password=TV2), "phiên gia hạn dùng được cho RTSP")
st, _, ADM2 = req("/api/renew", {}, ADM)
ok(st == 200 and ADM2 and not ADM2.startswith("u.") and m.token_ok(ADM2), "quản trị gia hạn: phiên quản trị mới")
# phiên quá 30 ngày: không còn dùng được, gia hạn cũng không
old = "u." + ".".join(TV.split(".")[1:3]) + ".1000000000." + "0" * 64
ok(not A(password=old), "phiên giả/hết hạn: từ chối")

print(f"{'TẤT CẢ ĐẠT' if not fails else str(fails) + ' FAIL'}")
sys.exit(1 if fails else 0)
