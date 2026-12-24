"""Thử tích hợp MediaMTX THẬT + cctv.py (authMethod: http) trên máy làm việc, không đụng PhoneNVR.
python3 ops/mtx_integ.py src/cctv.py src/mediamtx.base.yml /đường/dẫn/mediamtx [IP-ngoài, mặc định IP Tailscale]
Nguồn hình giả: ffmpeg testsrc đẩy vào path a1, b1 (riêng bản thử cho phép publish từ localhost để có nguồn).
Đọc thử từ IP Tailscale của chính máy này -> MediaMTX coi là máy ngoài (như app TV)."""
import importlib.util, json, os, re, signal, socket, subprocess, sys, tempfile, threading, time, urllib.request, urllib.error
from http.server import ThreadingHTTPServer

CCTV, BASE, BIN = sys.argv[1:4]
EXT = sys.argv[4] if len(sys.argv) > 4 else subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True).stdout.split()[0]
spec = importlib.util.spec_from_file_location("cctv", CCTV); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T; m.PTZ_F = T + "/ptz_state.json"
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"; m.REC = T + "/rec"; m.SD_DIR = T + "/sd"
open(T + "/index.html", "w").write("x")
m.ALLOWED = [m.ipaddress.ip_network(n) for n in ("127.0.0.0/8", "192.168.0.0/24", "100.64.0.0/10")]
m.time.sleep = lambda s: None
m.mtx = lambda method, path, body=None: {"items": []}
m.save(m.CAMS_F, [{"id": "a1", "name": "A1", "groups": ["VL"], "url": "rtsp://x"}, {"id": "b1", "name": "B1", "groups": ["Nhà"], "url": "rtsp://y"}])
m.store_password("adminpass1")
real = m.mtx_auth
CALLS = []


def wrapped(d):   # bản thử: thêm quyền publish từ localhost cho nguồn giả; mọi quyết định khác là của mtx_auth thật
    CALLS.append(d)
    if isinstance(d, dict) and d.get("action") == "publish" and str(d.get("ip")) in ("127.0.0.1", "::1"):
        return True
    return real(d)


m.mtx_auth = wrapped


def free():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


HP = free()
ThreadingHTTPServer.allow_reuse_address = True
srv = ThreadingHTTPServer(("127.0.0.1", HP), m.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

fails = 0


def ok(c, msg):
    global fails
    fails += not c
    print(("PASS " if c else "FAIL ") + msg, flush=True)


def post(path, data, cookie=None):
    h = {"Content-Type": "application/json"} | ({"Cookie": "cctv_s=" + cookie} if cookie else {})
    r = urllib.request.Request(f"http://127.0.0.1:{HP}{path}", data=json.dumps(data).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(r) as x:
            return x.status, x.read(), (x.headers.get("Set-Cookie") or "").split(";")[0].partition("=")[2]
    except urllib.error.HTTPError as e:
        return e.code, e.read(), ""


_, _, ADM = post("/api/login", {"password": "adminpass1"})
_, j, _ = post("/api/users", {"name": "TV", "username": "tv", "groups": ["VL"]}, ADM)
_, _, TV = post("/api/invite", {"code": json.loads(j)["code"], "password": "tvpass123"})

# cấu hình MediaMTX: phần chung THẬT (base.yml) + cổng riêng + 2 path nguồn giả
R, RTP, HLS, WRTC, WUDP, PB, API = (free() for _ in range(7))
RTP = RTP - RTP % 2
y = open(BASE).read()
y = re.sub(r"(?m)^logDestinations:.*$", "logDestinations: [stdout]", y)
y = re.sub(r"(?m)^logFile:.*\n", "", y)
y = y.replace("http://127.0.0.1:8090/api/mtxauth", f"http://127.0.0.1:{HP}/api/mtxauth")
for k, v in (("rtspAddress", f":{R}"), ("rtpAddress", f":{RTP}"), ("rtcpAddress", f":{RTP + 1}"), ("hlsAddress", f":{HLS}"),
             ("webrtcAddress", f":{WRTC}"), ("webrtcLocalUDPAddress", f":{WUDP}"), ("playbackAddress", f":{PB}"), ("apiAddress", f"127.0.0.1:{API}")):
    y = re.sub(rf"(?m)^{k}:.*$", f"{k}: {v}", y)
y = re.sub(r"(?m)^(\s+)record: .*$", r"\1record: false", y)
y = re.sub(r"(?m)^(\s+)recordPath: .*$", rf"\1recordPath: {T}/rec/%path/%Y-%m-%d/%H-%M-%S-%f", y)
src = "ffmpeg -nostdin -loglevel error -re -f lavfi -i testsrc=size=640x360:rate=15 -c:v libx264 -preset ultrafast -tune zerolatency -g 15 -f rtsp rtsp://127.0.0.1:$RTSP_PORT/$MTX_PATH"
y += f"\npaths:\n  a1:\n    runOnInit: {src}\n    runOnInitRestart: yes\n  b1:\n    runOnInit: {src}\n    runOnInitRestart: yes\n"
cf = T + "/mediamtx.yml"; open(cf, "w").write(y)
log = open(T + "/mtx.log", "w")
mp = subprocess.Popen([BIN, cf], stdout=log, stderr=subprocess.STDOUT, preexec_fn=os.setsid)


def ready(p):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{API}/v3/paths/get/{p}", timeout=2) as x:
            return json.load(x).get("ready")
    except Exception:
        return False


t0 = time.time()
while time.time() - t0 < 60:
    if mp.poll() is not None or (ready("a1") and ready("b1")):
        break
    time.sleep(0.5)
print(f"(nguồn giả sẵn sàng sau {time.time() - t0:.1f}s)", flush=True)
time.sleep(1)
ok(mp.poll() is None, "MediaMTX v1.22.1 chạy được với cấu hình mới (authMethod: http, rtspAuthMethods, authHTTPExclude)")
ok(ready("a1") and ready("b1"), "nguồn giả a1, b1 sẵn sàng (API không cần hỏi quyền nhờ authHTTPExclude)")


def probe(url):
    r = subprocess.run(["timeout", "15", "ffprobe", "-v", "error", "-rtsp_transport", "tcp", "-select_streams", "v:0",
                        "-show_entries", "stream=codec_name", "-of", "csv=p=0", url], capture_output=True, text=True)
    return r.stdout.strip() == "h264", (r.stderr.strip().splitlines() or [""])[-1][:90]


def show(t):
    return t.replace(TV, "<TV>").replace(ADM, "<ADM>")


try:
    for url, want, msg in (
        (f"rtsp://127.0.0.1:{R}/a1", True, "localhost đọc không mật khẩu (như trang web/cctv.py)"),
        (f"rtsp://{EXT}:{R}/a1", False, "máy ngoài không mật khẩu: bị từ chối"),
        (f"rtsp://tv:sai@{EXT}:{R}/a1", False, "máy ngoài mật khẩu sai: bị từ chối"),
        (f"rtsp://tv:{TV}@{EXT}:{R}/a1", True, "máy ngoài + phiên người xem 'tv', camera nhóm VL: xem được"),
        (f"rtsp://tv:{TV}@{EXT}:{R}/b1", False, "máy ngoài + phiên 'tv', camera nhóm khác: bị từ chối"),
        (f"rtsp://admin:{ADM}@{EXT}:{R}/b1", True, "máy ngoài + phiên quản trị: xem mọi camera"),
    ):
        got, err = probe(url)
        ok(got == want, f"{msg}{'' if got == want else ' -> ' + show(err)}")
    # HLS của MediaMTX từ máy ngoài: phải bị chặn kể cả có phiên
    try:
        rq = urllib.request.Request(f"http://{EXT}:{HLS}/a1/index.m3u8", headers={"Authorization": "Basic " + __import__("base64").b64encode(f"tv:{TV}".encode()).decode()})
        st = urllib.request.urlopen(rq, timeout=8).status
    except urllib.error.HTTPError as e:
        st = e.code
    except Exception:
        st = 0
    ok(st in (401, 403), f"HLS MediaMTX từ máy ngoài (có phiên): bị chặn ({st})")
    ext = [c for c in CALLS if c.get("ip") == EXT]
    ok(ext and all(c.get("protocol") in ("rtsp", "hls") for c in ext) and any(c.get("password") == TV for c in ext),
       f"MediaMTX gửi đúng ip/protocol/password sang cctv.py ({len(ext)} lượt từ máy ngoài)")
    # cctv.py tắt: đọc mới bị từ chối, nguồn đang chạy vẫn chạy (ghi hình không phụ thuộc cctv.py)
    srv.shutdown(); srv.server_close()
    got, _ = probe(f"rtsp://127.0.0.1:{R}/a1")
    ok(not got, "cctv.py tắt: lượt đọc mới bị từ chối (như dự kiến)")
    ok(ready("a1"), "cctv.py tắt: luồng nguồn vẫn chạy (MediaMTX kéo/ghi không cần hỏi quyền đọc)")
    srv = ThreadingHTTPServer(("127.0.0.1", HP), m.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    got, _ = probe(f"rtsp://127.0.0.1:{R}/a1")
    ok(got, "cctv.py chạy lại: đọc lại được ngay")
finally:
    os.killpg(mp.pid, signal.SIGTERM)
    try:
        mp.wait(5)
    except Exception:
        os.killpg(mp.pid, signal.SIGKILL)
    if fails:
        print("--- log MediaMTX (cuối) ---"); print(show(open(T + "/mtx.log").read()[-3000:]))
print("TẤT CẢ ĐẠT" if not fails else f"{fails} FAIL")
sys.exit(1 if fails else 0)
