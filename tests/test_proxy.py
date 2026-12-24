"""Xem qua tên miền (nginx trên VPS -> đường hầm SSH ngược -> PhoneNVR). Chạy máy chủ HTTP thật của cctv.py ở cổng tạm.
Đường hầm được giả lập bằng cách nối vào IP không phải loopback của chính máy này (IP nguồn = IP đích), giống ssh -R trên PhoneNVR.
python3 tests/test_proxy.py src/cctv.py"""
import json, os, socket, sys, tempfile, threading, importlib.util, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s.connect(("192.0.2.1", 9)); LAN = s.getsockname()[0]          # không gửi gói nào, chỉ hỏi bảng định tuyến
finally:
    s.close()
if LAN.startswith("127."):
    print("FAIL máy này không có IP nào ngoài loopback để giả lập đường hầm"); sys.exit(1)

T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T; m.PTZ_F = T + "/ptz_state.json"
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"; m.REC = T + "/rec"; m.SD_DIR = T + "/sd"
open(T + "/index.html", "w").write("<!DOCTYPE html><title>x</title>")
m.ALLOWED = [m.ipaddress.ip_network("127.0.0.0/8"), m.ipaddress.ip_network(LAN + "/32")]
m.time.sleep = lambda s: None
m.mtx = lambda method, path, body=None: {"items": []}
m.status = lambda: {"cams": [{"id": c["id"], "group": c.get("group", ""), "url": "rtsp://u:***@h/x", "url_sub": "", "enc": "x", "enc_opt": "auto"} for c in m.cams()],
                    "settings": m.settings(), "archive": "a", "guard": "g", "disk": {}, "sd": {}, "device": {}, "now": ""}
WHEP = []
m.H.whep = lambda self, cam: (WHEP.append(cam), self.send_json({"ok": True}))[1]
m.save(m.CAMS_F, [{"id": "a1", "name": "A1", "group": "VL", "url": "rtsp://x"}])
m.store_password("adminpass1")
srv = ThreadingHTTPServer(("0.0.0.0", 0), m.H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()


def req(path, data=None, cookie=None, via="127.0.0.1", hdr=None):
    h = {"Content-Type": "application/json"} | (hdr or {})
    if cookie:
        h["Cookie"] = "cctv_s=" + cookie
    r = urllib.request.Request(f"http://{via}:{PORT}{path}", data=None if data is None else json.dumps(data).encode(), headers=h,
                               method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(r) as x:
            sc = x.headers.get("Set-Cookie") or ""
            b = x.read()
            return x.status, (json.loads(b) if "json" in (x.headers.get("Content-Type") or "") else b.decode()), sc
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b), ""
        except ValueError:
            return e.code, b.decode(errors="replace"), ""


ck = lambda sc: sc.split(";")[0].partition("=")[2]
PX = lambda ip: {"X-Forwarded-For": ip, "X-Forwarded-Proto": "https"}   # nginx ghi đè 2 header này

# trong nhà / Tailscale (không qua đường hầm): như cũ
st, j, sc = req("/api/login", {"password": "adminpass1"})
ADM = ck(sc)
ok(st == 200 and ADM and "Secure" not in sc, "trong nhà: quản trị đăng nhập được, cookie không gắn Secure (http)")
st, j, _ = req("/api/status", cookie=ADM)
ok(st == 200 and j.get("rtc") is True, "trong nhà: /api/status báo rtc=true (được dùng WebRTC)")
ok(req("/api/whep/a1", {}, ADM)[0] == 200 and WHEP == ["a1"], "trong nhà: quản trị mở WebRTC được")

# tạo người xem
st, j, _ = req("/api/users", {"name": "Na", "username": "na", "groups": ["VL"]}, ADM)
code = j.get("code")
st, j, sc = req("/api/invite", {"code": code, "password": "nana12345"}, via=LAN, hdr=PX("1.0.0.7"))
NA = ck(sc)
ok(st == 200 and NA and "Secure" in sc, "qua tên miền: người xem đặt mật khẩu bằng mã mời được, cookie có Secure (https)")
ok("1.0.0.7" in open(m.LOG).read(), "log ghi IP thật của người xem (từ X-Forwarded-For)")

# qua tên miền: chỉ người xem
st, j, _ = req("/api/login", {"password": "adminpass1"}, via=LAN, hdr=PX("1.0.0.8"))
ok(st == 403 and "người xem" in j.get("error", ""), "qua tên miền: quản trị KHÔNG đăng nhập được (403, có lời giải thích)")
ok(req("/api/login", {"username": "admin", "password": "adminpass1"}, via=LAN, hdr=PX("1.0.0.8"))[0] == 403,
   "qua tên miền: tên đăng nhập 'admin' cũng bị chặn")
ok(req("/api/status", cookie=ADM, via=LAN, hdr=PX("1.0.0.8"))[0] == 401, "qua tên miền: phiên quản trị lấy từ trong nhà không dùng được")
ok(req("/api/users", cookie=ADM, via=LAN, hdr=PX("1.0.0.8"))[0] in (401, 403), "qua tên miền: phiên quản trị không đọc được danh sách tài khoản")
ok(req("/api/setup", {"code": "X", "password": "abcdefgh1"}, via=LAN, hdr=PX("1.0.0.8"))[0] in (403, 404),
   "qua tên miền: không đặt được mật khẩu quản trị bằng mã kích hoạt")
st, j, sc = req("/api/login", {"username": "na", "password": "nana12345"}, via=LAN, hdr=PX("203.0.113.9"))
ok(st == 200 and ck(sc) and "Secure" in sc, "qua tên miền: người xem đăng nhập được, cookie Secure")
st, j, _ = req("/api/status", cookie=NA, via=LAN, hdr=PX("203.0.113.9"))
ok(st == 200 and j.get("rtc") is False and j["me"]["role"] == "viewer" and [c["id"] for c in j["cams"]] == ["a1"],
   "qua tên miền: /api/status báo rtc=false, chỉ camera được phép")
ok(req("/api/whep/a1", {}, NA, via=LAN, hdr=PX("203.0.113.9"))[0] == 409 and WHEP == ["a1"], "qua tên miền: WebRTC bị từ chối (409), không gọi MediaMTX")
st, j, _ = req("/api/status", cookie=NA)
ok(st == 200 and j.get("rtc") is True, "cùng người xem đó trong nhà: rtc=true")
ok(req("/api/login", {"username": "na", "password": "nana12345"}, via=LAN, hdr={"X-Forwarded-For": "203.0.113.9"})[2].find("Secure") < 0,
   "qua đường hầm mà không có X-Forwarded-Proto https: không gắn Secure")

# khoá đăng nhập sai theo IP thật, không khoá chung mọi người
for _ in range(5):
    req("/api/login", {"username": "na", "password": "sai-mat-khau"}, via=LAN, hdr=PX("198.51.100.1"))
ok(req("/api/login", {"username": "na", "password": "nana12345"}, via=LAN, hdr=PX("198.51.100.1"))[0] == 429, "sai 5 lần từ một IP: IP đó bị chặn 5 phút")
ok(req("/api/login", {"username": "na", "password": "nana12345"}, via=LAN, hdr=PX("198.51.100.2"))[0] == 200, "IP khác qua tên miền vẫn đăng nhập được")
ok(req("/api/login", {"username": "na", "password": "nana12345"}, via=LAN, hdr=PX("198.51.100.1, 198.51.100.2"))[0] == 200,
   "nhiều IP trong X-Forwarded-For: lấy IP cuối (nginx đặt), không lấy IP người dùng tự ghi ở đầu")
ok(req("/api/login", {"password": "adminpass1"}, via=LAN, hdr={})[0] == 403, "qua đường hầm dù thiếu header: vẫn chặn quản trị")
for _ in range(5):
    req("/api/login", {"username": "na", "password": "sai-mat-khau"}, via=LAN, hdr={"X-Forwarded-Proto": "https"})
ok(req("/api/login", {"username": "na", "password": "nana12345"}, via=LAN, hdr=PX("198.51.100.3"))[0] == 200,
   "đường hầm thiếu X-Forwarded-For: gom chung một mục, không làm khoá các IP khác")
for _ in range(5):
    req("/api/login", {"username": "na", "password": "sai-mat-khau"}, hdr={"X-Forwarded-For": "198.51.100.9"})
ok(req("/api/login", {"username": "na", "password": "nana12345"}, hdr={"X-Forwarded-For": "198.51.100.10"})[0] == 429,
   "không qua đường hầm: bỏ qua X-Forwarded-For (không giả IP để né khoá)")

# địa chỉ gửi cho người xem
ok(m.settings()["public_url"] == "", "mặc định chưa có địa chỉ xem từ xa")
ok(req("/api/settings", {"public_url": "https://CAM.example.com/"}, ADM)[0] == 200 and m.settings()["public_url"] == "https://cam.example.com",
   "lưu địa chỉ: bỏ dấu / cuối, chữ thường")
for bad in ("http://cam.example.com", "https://cam.example.com/x", "javascript:alert(1)", "https://", "https://a b.vn", "https://-x.vn"):
    ok(req("/api/settings", {"public_url": bad}, ADM)[0] == 400, f"địa chỉ sai bị từ chối: {bad}")
ok(m.settings()["public_url"] == "https://cam.example.com", "địa chỉ sai không ghi đè địa chỉ cũ")
ok(req("/api/settings", {"public_url": "https://cam.example.com:8443"}, ADM)[0] == 200, "có cổng: được")
ok(req("/api/settings", {"public_url": ""}, ADM)[0] == 200 and m.settings()["public_url"] == "", "để trống: xoá địa chỉ")
ok(req("/api/settings", {"public_url": "https://cam.example.com"}, NA)[0] in (401, 403), "người xem không đổi được địa chỉ")

# ---------- giai đoạn 2: MediaMTX trên VPS phát WebRTC (relay) ----------
m.RELAY_F = T + "/relay.json"
st, j, _ = req("/api/status", cookie=NA, via=LAN, hdr=PX("203.0.113.20"))
ok(j.get("rtc") is False, "chưa có relay.json: qua tên miền rtc=false (HLS)")
TOK = "r" * 20 + "0123456789abcdef0123"
m.save(m.RELAY_F, {"hash": m.hashlib.sha256(TOK.encode()).hexdigest()})
st, j, _ = req("/api/status", cookie=NA, via=LAN, hdr=PX("203.0.113.20"))
ok(j.get("rtc") == "relay", "có relay.json: qua tên miền rtc='relay' (WebRTC từ VPS)")
ok(req("/api/status", cookie=NA)[1].get("rtc") is True, "trong nhà vẫn rtc=true")
raw = open(m.RELAY_F).read()
ok(TOK not in raw, "relay.json chỉ có băm, không có mã bí mật")

m.own_ips = lambda: frozenset({"192.168.0.10"})
A = lambda **k: m.mtx_auth({"user": "relay", "password": TOK, "ip": "192.168.0.10", "action": "read", "protocol": "rtsp", "path": "a1"} | k)
ok(A() is True, "relay: đọc RTSP qua đường hầm đúng mã -> cho phép")
ok(A(path="a1_alt") is True, "relay: đọc luồng _alt -> cho phép")
ok(A(password=TOK[:-1] + "x") is False, "relay: sai mã -> từ chối")
ok(A(password="") is False and A(password="short") is False, "relay: mã rỗng/ngắn -> từ chối")
ok(A(user="khac") is False, "relay: tên người dùng khác 'relay' -> từ chối")
ok(A(ip="192.168.0.50") is False, "relay: đúng mã nhưng từ máy khác trong LAN (không phải đường hầm) -> từ chối")
ok(A(ip="100.64.0.11") is False, "relay: đúng mã nhưng từ Tailscale -> từ chối")
ok(A(action="publish") is False, "relay: đẩy luồng -> từ chối")
ok(A(action="api") is False and A(action="playback") is False, "relay: API / xem lại -> từ chối")
ok(A(protocol="webrtc") is False and A(protocol="hls") is False, "relay: chỉ RTSP")
ok(A(path="a1_aac") is False and A(path="../a1") is False and A(path="") is False, "relay: chỉ path camera / _alt")
os.remove(m.RELAY_F)
ok(A() is False, "relay: xoá relay.json -> tắt hẳn")
m.save(m.RELAY_F, {"hash": m.hashlib.sha256(TOK.encode()).hexdigest()})

# /api/camauth: nginx hỏi trước khi chuyển WHEP sang VPS
m.save(m.CAMS_F, [{"id": "a1", "name": "A1", "group": "VL", "url": "rtsp://x"}, {"id": "b1", "name": "B1", "group": "Nhà", "url": "rtsp://y"}])
CA = lambda uri, ck=NA, meth="GET": req("/api/camauth", None if meth == "GET" else {}, ck, via=LAN, hdr=PX("203.0.113.21") | ({"X-Original-URI": uri} if uri else {}))[0]
ok(CA("/api/whep/a1") == 204 and CA("/api/whep/a1_alt") == 204, "camauth: người xem được phép (nhóm VL) -> 204")
ok(CA("/api/whep/b1") == 403 and CA("/api/whep/b1_alt") == 403, "camauth: camera nhóm khác -> 403")
ok(CA("/api/whep/a1", ck=None) == 401, "camauth: chưa đăng nhập -> 401")
ok(CA("/api/whep/a1", ck="u.gia.mao") == 401, "camauth: cookie giả -> 401")
ok(CA("/api/whep/a1", ck=ADM) == 401, "camauth: phiên quản trị qua tên miền -> 401")
ok(CA("/api/whep/a1_aac") == 403 and CA("/api/whep/../b1") == 403 and CA("/api/hls/a1/x") == 403 and CA(None) == 403,
   "camauth: URI lạ / thiếu -> 403")
ok(CA("/api/whep/a1", meth="POST") == 204, "camauth: subrequest kiểu POST cũng trả lời")
ok(CA("/api/whep/a1?x=1") == 204, "camauth: bỏ qua query trong URI gốc")
srv.shutdown()
