#!/usr/bin/env python3
"""PhoneNVR - trang quản lý ghi camera (chạy trong chroot Ubuntu).

- Lưu danh sách camera ở cameras.json (quyền 600, có mật khẩu camera, không in ra).
- Sinh mediamtx.yml từ mediamtx.base.yml + danh sách camera, áp dụng ngay qua API MediaMTX.
- Mỗi phút: bật/tắt ghi theo lịch giờ của từng camera.
- Bảo vệ ổ: dưới min_free_gb xoá đoạn cũ nhất đã lên Drive; Drive chậm thì dùng vùng đệm; luôn chừa >= 10 GB.
- Mỗi đêm (archive_at): chuyển các ngày cũ hơn keep_days sang thẻ nhớ (chép, so sánh, rồi mới xoá).
- Web: trang index.html + API JSON + phát file ghi (hỗ trợ Range để tua).
"""
import json, os, re, hashlib, hmac, secrets, getpass, sys, shutil, shlex, subprocess, threading, time, ipaddress, urllib.request, urllib.parse, urllib.error, socket, base64, html
from datetime import datetime, timedelta, date
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

APP = os.path.dirname(os.path.abspath(__file__))
CAMS_F = os.path.join(APP, "cameras.json")
SET_F = os.path.join(APP, "settings.json")
MTX = os.environ.get("PNVR_MTX", os.path.join(APP, "mediamtx"))
MTX_API = "http://127.0.0.1:9997"
REC = os.environ.get("PNVR_REC", "/srv/phonenvr")                      # bộ nhớ trong
SD_DEV = os.environ.get("PNVR_SD_DEV", "/dev/block/mmcblk1p1")   # phân vùng thẻ nhớ (exFAT)
SD_MNT = "/mnt/phonenvr_sd"
SD_DIR = SD_MNT + "/cctv"
LOG = "/var/log/phonenvr.log"
CACHE = "/srv/phonenvr-cache"      # bản MP4 chuẩn (chỉ hình) để trình duyệt/iPhone tua mượt
CACHE_MAX_GB = 3
META = "/srv/phonenvr-meta"        # kết quả quét người + tiếng AAC (do worker.py tạo)
WORKER = [os.path.join(APP, "venv/bin/python"), os.path.join(APP, "worker.py")]
WORKER_LOCK = "/run/phonenvr-worker.lock"
CLIP_VER = "a2"                # đổi khi đổi cách tạo bản phát lại (bỏ cache cũ)
clip_locks = {}
clip_meta = threading.Lock()
PORT = 8090
AUTH_F = os.path.join(APP, "auth.json")
SETUP_F = os.path.join(APP, "setup.json")   # mã kích hoạt dùng 1 lần (lưu dạng băm)
RELAY_F = os.path.join(APP, "relay.json")   # MediaMTX trên VPS (xem từ xa bằng WebRTC): chỉ lưu BĂM mã bí mật; KHÔNG commit
USERS_F = os.path.join(APP, "users.json")   # người xem (quản trị vẫn dùng auth.json): băm mật khẩu, nhóm được xem; KHÔNG commit
# Xem qua tên miền công khai (nginx trên VPS -> đường hầm SSH ngược, ops/tunnel): tài khoản quản trị KHÔNG đăng nhập được,
# chỉ người xem. Quản trị vẫn vào trong mạng nhà hoặc qua Tailscale. Đổi thành True nếu muốn mở cả quản trị ra ngoài.
PROXY_ADMIN = False
VIEW_RTC_MAX = 12   # người xem: không mở thêm luồng WebRTC khi PhoneNVR đã phục vụ chừng này phiên (máy yếu)
COOKIE = "cctv_s"
SESSION_DAYS = 30
fails = {}   # ip -> [thời điểm đăng nhập sai]
# Dải mạng được mở trang web: mặc định loopback, mạng nội bộ (RFC 1918) và Tailscale (100.64/10).
# Muốn siết lại: PNVR_ALLOWED="127.0.0.0/8,192.168.1.0/24" trong /etc/phonenvr.env
ALLOWED = [ipaddress.ip_network(n.strip()) for n in os.environ.get(
    "PNVR_ALLOWED", "127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10").split(",") if n.strip()]
SEG_RE = re.compile(r"^(\d\d)-(\d\d)-(\d\d)-(\d+)\.mp4$")
DEFAULT_SET = {"keep_days": 2, "min_free_gb": 15, "sd_min_free_gb": 1, "archive_at": "01:00",
               "guard_buffer_gb": 2,           # vùng đệm: file chưa lên Drive được giữ thêm tới (min_free_gb - đệm) GB trống
               "onvif_ports": "33000-34000",   # dải cổng ONVIF dò thêm khi bấm "Tự dò" (camera sau NAT hay đặt 33xxx)
               "snap_days": 7, "snap_max_mb": 2048,
               "drive_max_gb": 300, "drive_bw": 40, "drive_root": "PhoneNVR",
               "sd_on": True,
               "lang": "",                     # ngôn ngữ mặc định của web + tin Telegram ("" = web theo trình duyệt, Telegram tiếng Việt)
               "public_url": ""}   # False = bỏ hẳn thẻ nhớ (thẻ hỏng): không chuyển sang thẻ, không đọc thẻ; quá hạn giữ thì lên Drive rồi xoá   # Google Drive: trần dung lượng (GB), giới hạn tốc độ tải lên (Mbit/s, 0 = không giới hạn)   # ảnh chuyển động (camera SDK): giữ mấy ngày, tổng tối đa bao nhiêu MB   # dải cổng ONVIF dò thêm khi bấm "Tự dò" (camera sau NAT hay đặt 33xxx)
lock = threading.RLock()            # danh sách camera / cấu hình
store_lock = threading.Lock()       # chuyển thẻ / xoá bớt: archive() và guard() không chạy chồng nhau
ARCH_F = os.path.join(APP, "archive_state.json")   # ngày gần nhất đã chạy chuyển thẻ (tránh lỡ hoặc chạy lặp)
state = {"archive": "chưa chạy", "guard": ""}


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def settings():
    s = dict(DEFAULT_SET)
    s.update(load(SET_F, {}))
    return s


def cams():
    return load(CAMS_F, [])


_URL_RE = re.compile(r"(\w+://)(?:(.*)@)?(\[[^\]]*\](?::[^@/?#]*)?|[^@/?#]*)(.*)$", re.S)


def split_url(url):
    """'rtsp://user:pass@host:port/path' -> (user, pass, hostport, rest); user/pass đã giải mã %XX, None nếu không có.
    Lấy dấu @ CUỐI làm ranh giới, nên mật khẩu dán thẳng chưa mã hoá có @ : / # ? vẫn tách đúng."""
    m = _URL_RE.match(url or "")
    if not m:
        return None, None, "", ""
    _, info, hostport, rest = m.groups()
    if info is None:
        return None, None, hostport, rest
    user, sep, pw = info.partition(":")
    return urllib.parse.unquote(user), (urllib.parse.unquote(pw) if sep else None), hostport, rest


def mask(url):
    """Che mật khẩu trong mọi link xxx://user:pass@host có trong chuỗi (lấy @ cuối của link làm ranh giới)."""
    return re.sub(r"(\w+://)([^\s:@/]*):\S*@(?=[^\s@]*(?:\s|$))", r"\1\2:***@", url or "")


# ---------------- MediaMTX ----------------
def mtx(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(MTX_API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except Exception as e:  # noqa
        return {"error": str(e)}


def in_schedule(sched, now=None):
    sched = (sched or "").strip()
    if not sched or sched in ("00:00-24:00", "00:00-00:00"):
        return True
    now = now or datetime.now()
    t = now.hour * 60 + now.minute
    try:
        a, b = sched.split("-")
        ah, am = map(int, a.split(":")); bh, bm = map(int, b.split(":"))
    except ValueError:
        return True
    s, e = ah * 60 + am, bh * 60 + bm
    return s <= t < e if s < e else (t >= s or t < e)


def want_record(c):
    return c.get("mode", "record") == "record" and bool(c.get("enabled", True)) and in_schedule(c.get("schedule"))


def view_only(c):
    return c.get("mode") == "view"


def source_of(c):
    return c["url_sub"] if c.get("stream") == "sub" and c.get("url_sub") else c["url"]


def keep_of(c):
    return int(c.get("keep_days") or settings()["keep_days"])


def path_conf(c):
    return {"source": source_of(c), "rtspTransport": c.get("transport", "tcp"), "record": want_record(c),
            "sourceOnDemand": view_only(c)}   # chỉ xem: chỉ kéo hình khi có người đang xem


ALT = "_alt"                   # path phụ "<id>_alt": luồng KHÔNG ghi, chỉ kéo về khi có người đang xem
# Path "<id>_aac" / "<id>_alt_aac": cùng hình (chép nguyên, không giải mã) nhưng tiếng G711 -> AAC, cho trình duyệt phải xem
# qua HLS (Edge/Chrome không nhận H.265 qua WebRTC): HLS/MSE không chở được G711 nên trước đây mất tiếng. ffmpeg chỉ chạy khi
# có người xem (~10% một nhân, 60 MB), tắt sau AAC_CLOSE người xem cuối rời đi.
AAC = "_aac"
AAC_PATH = "~^([a-z0-9]+(?:_alt)?)_aac$"
AAC_CLOSE = "15s"


def aac_conf():
    """Cấu hình path regex cho luồng tiếng AAC ($G1 = path gốc). None nếu PhoneNVR không có ffmpeg."""
    if not shutil.which("ffmpeg"):
        return None
    src = "rtsp://127.0.0.1:$RTSP_PORT/$G1"
    cmd = (f"nice -n 10 ffmpeg -nostdin -hide_banner -loglevel error -rtsp_transport tcp -i {src} -map 0:v:0 -map 0:a:0? "
           f"-c:v copy -c:a aac -b:a 32k -ac 1 -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:$RTSP_PORT/$MTX_PATH")
    return {"record": False, "runOnDemand": cmd, "runOnDemandRestart": True, "runOnDemandStartTimeout": "20s",
            "runOnDemandCloseAfter": AAC_CLOSE}


def apply_aac():
    """Thêm path AAC vào MediaMTX đang chạy nếu chưa có (không phải khởi động lại, không ngắt ghi)."""
    conf = aac_conf()
    name = urllib.parse.quote(AAC_PATH, safe="")
    if not conf:
        return False
    if "error" in mtx("GET", f"/v3/config/paths/get/{name}"):
        return "error" not in mtx("POST", f"/v3/config/paths/add/{name}", conf)
    return True


def alt_source(c):
    """Luồng còn lại (chính nếu đang ghi phụ, phụ nếu đang ghi chính) để chọn khi xem trực tiếp."""
    if not c.get("url_sub"):
        return None
    return c["url"] if c.get("stream") == "sub" else c["url_sub"]


def alt_conf(c):
    return {"source": alt_source(c), "rtspTransport": c.get("transport", "tcp"), "record": False, "sourceOnDemand": True}


def live_paths(c):
    """Path MediaMTX của luồng chính / phụ (None = camera không có luồng phụ)."""
    alt = c["id"] + ALT if alt_source(c) else None
    if c.get("stream") == "sub" and c.get("url_sub"):
        return {"main": alt, "sub": c["id"]}
    return {"main": c["id"], "sub": alt}


def host_ips():
    """IPv4 nội bộ / Tailscale của máy, để trình duyệt biết nối WebRTC vào đâu. PNVR_HOSTS="ip1,ip2" thì dùng đúng danh sách đó."""
    if os.environ.get("PNVR_HOSTS"):
        return [x.strip() for x in os.environ["PNVR_HOSTS"].split(",") if x.strip()]
    ips = []
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True, timeout=5).stdout
        for dev, ip in re.findall(r"^\d+:\s+(\S+)\s+inet (\d+\.\d+\.\d+\.\d+)", out, re.M):
            if not re.match(r"lo$|docker|br-|veth|virbr", dev):
                ips.append(ip)
    except (OSError, subprocess.SubprocessError):
        pass
    return ips or [ip for ip in [lan_ip()] if ip]


def write_yml():
    base = open(os.path.join(APP, "mediamtx.base.yml")).read()
    base = re.sub(r"(?m)^webrtcAdditionalHosts:.*$", lambda _: "webrtcAdditionalHosts: " + json.dumps(host_ips()), base)
    base = base.replace("recordPath: /srv/phonenvr/", f"recordPath: {REC}/")
    out = [base.rstrip(), "", "paths:"]
    for c in cams():
        out += [f"  {c['id']}:", f"    source: {json.dumps(source_of(c))}",
                f"    rtspTransport: {c.get('transport', 'tcp')}",
                f"    record: {'true' if want_record(c) else 'false'}",
                f"    sourceOnDemand: {'true' if view_only(c) else 'false'}"]
        if alt_source(c):
            out += [f"  {c['id']}{ALT}:", f"    source: {json.dumps(alt_source(c))}",
                    f"    rtspTransport: {c.get('transport', 'tcp')}", "    record: false", "    sourceOnDemand: true"]
    ac = aac_conf()
    if ac:
        out += [f"  {json.dumps(AAC_PATH)}:"] + [f"    {k}: {json.dumps(v)}" for k, v in ac.items()]
    if not cams() and not ac:
        out.append("  {}")
    path = os.path.join(MTX, "mediamtx.yml")
    with open(path + ".tmp", "w") as f:
        f.write("\n".join(out) + "\n")
    os.chmod(path + ".tmp", 0o600)
    os.replace(path + ".tmp", path)


def apply_cam(c, old_id=None):
    if old_id and old_id != c["id"]:
        mtx("DELETE", f"/v3/config/paths/delete/{old_id}")
        mtx("DELETE", f"/v3/config/paths/delete/{old_id}{ALT}")
    r = mtx("PATCH", f"/v3/config/paths/patch/{c['id']}", path_conf(c))
    if "error" in r:
        mtx("POST", f"/v3/config/paths/add/{c['id']}", path_conf(c))
    apply_alt(c)


def apply_alt(c):
    name = c["id"] + ALT
    if not alt_source(c):
        mtx("DELETE", f"/v3/config/paths/delete/{name}")
        return
    if "error" in mtx("PATCH", f"/v3/config/paths/patch/{name}", alt_conf(c)):
        mtx("POST", f"/v3/config/paths/add/{name}", alt_conf(c))


def reconcile():
    """So trạng thái ghi THẬT của MediaMTX với lịch, lệch thì sửa.
    Không nhớ trạng thái trong biến: MediaMTX khởi động lại (đọc lại mediamtx.yml) vẫn được sửa đúng ở phút sau."""
    changed = False
    with lock:
        if aac_conf() and "error" in mtx("GET", f"/v3/config/paths/get/{urllib.parse.quote(AAC_PATH, safe='')}"):
            if apply_aac():
                changed = True
        for c in cams():
            w = want_record(c)
            cur = mtx("GET", f"/v3/config/paths/get/{c['id']}")
            if "error" in cur:               # MediaMTX chưa chạy, hoặc mất path: thêm lại
                if "Connection refused" in cur["error"] or "timed out" in cur["error"]:
                    continue
                apply_cam(c)
                log(f"{c['name']}: thêm lại vào MediaMTX")
                changed = True
                continue
            if alt_source(c) and "error" in mtx("GET", f"/v3/config/paths/get/{c['id']}{ALT}"):
                apply_alt(c)
                changed = True
            if bool(cur.get("record")) != w:
                if "error" not in mtx("PATCH", f"/v3/config/paths/patch/{c['id']}", {"record": w}):
                    log(f"{c['name']}: {'bắt đầu' if w else 'dừng'} ghi theo lịch")
                    changed = True
        if changed:
            write_yml()                      # để file khớp với thực tế nếu MediaMTX khởi động lại


def archive_due(now=None):
    """Đã qua giờ chuyển thẻ mà hôm nay chưa chạy -> True (không phụ thuộc phải đúng phút)."""
    now = now or datetime.now()
    if now.strftime("%H:%M") < settings()["archive_at"]:
        return False
    return load(ARCH_F, {}).get("last") != now.date().isoformat()


def ensure_worker():
    """Bộ quét người / chuẩn bị tiếng chạy nền; chết thì bật lại (khoá file cho biết nó còn sống)."""
    if not (os.path.exists(WORKER[0]) and os.path.exists(WORKER[1])):
        return
    import fcntl
    with open(WORKER_LOCK, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return                                   # đang chạy
        fcntl.flock(f, fcntl.LOCK_UN)
    subprocess.Popen(WORKER, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open("/var/log/phonenvr-worker.err", "a"),
                     start_new_session=True)


# ---------------- Phát hiện người trực tiếp (livedet.py) ----------------
# Camera không tự báo chuyển động (Yoosee, V380...): bật "live_detect" trong Sửa camera -> livedet.py (venv OpenCV) kéo
# LUỒNG PHỤ liên tục, giải mã bằng chip, có người thì lưu ảnh vào kho ảnh chuyển động (SNAPS), không ghi video.
# Ở đây chỉ quyết định camera nào (ghi LIVE_WANT_F mỗi vòng lịch) và bật tiến trình khi cần; nó tự thoát khi hết việc.
LIVEDET = [WORKER[0], os.path.join(APP, "livedet.py")]
LIVE_LOCK = "/run/phonenvr-live.lock"
LIVE_WANT_F = "/run/phonenvr-live-want.json"
LIVE_STATE_F = "/run/phonenvr-live-state.json"
LIVE_STATE_MAX = 120          # trạng thái cũ hơn chừng này giây: livedet không chạy
LIVE_ERR = "/var/log/phonenvr-live.err"


def live_on(c):
    return bool(c.get("live_detect")) and c.get("enabled", True) is not False


def live_path(c):
    """Path MediaMTX nhẹ nhất của camera: luồng phụ nếu có."""
    lp = live_paths(c)
    return lp.get("sub") or lp.get("main")


def live_want():
    """Danh sách camera cho livedet.py (ghi lại mỗi vòng: livedet coi danh sách cũ là cctv.py đã chết)."""
    out = [{"id": c["id"], "name": c.get("name", c["id"]), "path": live_path(c), "hours": c.get("live_hours", ""),
            "gap": snap_gap_of(c)} for c in cams() if live_on(c)]
    try:
        tmp = LIVE_WANT_F + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"t": int(time.time()), "cams": out}, f, ensure_ascii=False)
        os.replace(tmp, LIVE_WANT_F)
    except OSError:
        pass
    return out


def ensure_livedet():
    if not live_want() or not (os.path.exists(LIVEDET[0]) and os.path.exists(LIVEDET[1])):
        return
    import fcntl
    with open(LIVE_LOCK, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return                                   # đang chạy
        fcntl.flock(f, fcntl.LOCK_UN)
    subprocess.Popen(LIVEDET, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(LIVE_ERR, "a"),
                     start_new_session=True)


def live_status(c):
    """Cho /api/status: None (tắt) hoặc {"state", "since", "events", "hw", "rest"}."""
    if not live_on(c):
        return None
    st = load(LIVE_STATE_F, {})
    if not isinstance(st, dict) or time.time() - float(st.get("t") or 0) > LIVE_STATE_MAX:
        return {"state": "đang khởi động" if c.get("live_hours", "") == "" or in_schedule(c.get("live_hours")) else "ngoài khung giờ"}
    x = (st.get("cams") or {}).get(c["id"])
    if st.get("rest"):
        return {"state": "tạm nghỉ: " + str(st["rest"])}
    if not x:
        return {"state": "ngoài khung giờ" if c.get("live_hours") and not in_schedule(c.get("live_hours")) else "đang khởi động"}
    return {k: x.get(k) for k in ("state", "since", "events", "hw", "last", "size")}


# ---------------- Camera ở xa chỉ gửi hình bằng UDP ----------------
# Camera sau NAT (vd. Yoosee/V380 qua DDNS) khai trong SETUP "source=<IP nội bộ của nó>". MediaMTX tin địa chỉ này:
# gửi gói mồi tới IP nội bộ (không tới được) và bỏ gói hình đến từ IP internet -> "UDP timeout".
# Sửa: luật NAT trên PhoneNVR đổi đích <IP nội bộ camera> -> <IP internet hiện tại của camera>; gói về được hệ điều hành
# đổi ngược lại thành "từ IP nội bộ" đúng như MediaMTX chờ. Mỗi phút phân giải lại DDNS, 15 phút hỏi lại IP nội bộ.
# Hỏi không được (camera mất mạng, sai mật khẩu, vừa sửa link): GIỮ luật cũ, thử lại 1 -> 2 -> ... 10 phút.
NAT_F = os.path.join(APP, "nat_state.json")
NAT_TAG = "cctv-nat:"
NAT_RELEARN = 900          # đã biết IP nội bộ: 15 phút hỏi lại (sau cúp điện router có thể cấp IP khác)
NAT_RETRY = (60, 600)      # chưa hỏi được: thử lại sau 1 phút, giãn dần tới 10 phút


def rtsp_source(url, timeout=8):
    """Hỏi camera (DESCRIBE + SETUP luồng hình như VLC) địa chỉ "source=" nó tự khai. Trả về IP hoặc None."""
    import socket, base64
    u = urllib.parse.urlsplit(url)
    host, port = u.hostname, u.port or 554
    user, pw = urllib.parse.unquote(u.username or ""), urllib.parse.unquote(u.password or "")
    base = urllib.parse.urlunsplit(("rtsp", f"{host}:{port}", u.path or "/", u.query, ""))
    md5 = lambda x: hashlib.md5(x.encode()).hexdigest()
    with socket.create_connection((host, port), timeout=timeout) as sk:
        f = sk.makefile("rb")
        st = {"cseq": 0, "auth": None, "session": ""}

        def make_auth(challenges):
            dig = next((c for c in challenges if c.lower().startswith("digest")), None)
            if dig:
                kv = dict(re.findall(r'(\w+)="?([^",]*)"?', dig))
                realm, nonce = kv.get("realm", ""), kv.get("nonce", "")
                return lambda m, uri: (f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", '
                                       f'response="{md5(md5(f"{user}:{realm}:{pw}") + f":{nonce}:" + md5(f"{m}:{uri}"))}"')
            tok = base64.b64encode(f"{user}:{pw}".encode()).decode()
            return lambda m, uri: f"Basic {tok}"

        def req(method, uri, extra=""):
            for _ in range(2):
                st["cseq"] += 1
                h = f"{method} {uri} RTSP/1.0\r\nCSeq: {st['cseq']}\r\nUser-Agent: cctv\r\n"
                if st["auth"]:
                    h += f"Authorization: {st['auth'](method, uri)}\r\n"
                if st["session"]:
                    h += f"Session: {st['session']}\r\n"
                sk.sendall((h + extra + "\r\n").encode())
                status = f.readline().decode(errors="replace")
                hdr, chal = {}, []
                while True:
                    ln = f.readline().decode(errors="replace").strip()
                    if not ln:
                        break
                    k, _, v = ln.partition(":")
                    k = k.strip().lower()
                    if k == "www-authenticate":
                        chal.append(v.strip())
                    hdr.setdefault(k, v.strip())
                n = int(hdr.get("content-length") or 0)
                body = f.read(n).decode(errors="replace") if n else ""
                if " 401" in status and st["auth"] is None and user:
                    st["auth"] = make_auth(chal)
                    continue
                return status, hdr, body
            return status, hdr, body

        status, hdr, sdp = req("DESCRIBE", base, "Accept: application/sdp\r\n")
        if " 200" not in status:
            raise ValueError(f"camera trả {status.strip() or 'rỗng'}")
        cbase = hdr.get("content-base", base)
        ctl, media = None, None
        for ln in sdp.splitlines():
            if ln.startswith("m="):
                media = ln[2:].split()[0]
            elif ln.startswith("a=control:") and media == "video":
                ctl = ln[10:].strip()
                break
        uri = cbase if not ctl or ctl == "*" else (ctl if ctl.startswith("rtsp://") else cbase.rstrip("/") + "/" + ctl)
        status, hdr, _ = req("SETUP", uri, "Transport: RTP/AVP;unicast;client_port=50000-50001\r\n")
        st["session"] = hdr.get("session", "").split(";")[0]
        m = re.search(r"source=([0-9.]+)", hdr.get("transport", ""))
        try:
            req("TEARDOWN", base)
        except OSError:
            pass
        return m.group(1) if m else None


def iptables():
    return shutil.which("iptables-legacy") or shutil.which("iptables")


def nat_rules():
    """Luật NAT hiện có của trang quản lý: {(IP nội bộ, IP internet): id camera}."""
    out = subprocess.run([iptables(), "-t", "nat", "-S", "OUTPUT"], capture_output=True, text=True, timeout=10).stdout
    res = {}
    for ln in out.splitlines():
        m = re.search(r"-d ([0-9.]+)/32 .*--comment \"?" + NAT_TAG + r"([a-z0-9]+)\"? .*--to-destination ([0-9.]+)", ln)
        if m:
            res[(m.group(1), m.group(3))] = m.group(2)
    return res


_nat_lock = threading.Lock()


def _nat_targets():
    """Camera ở xa dùng UDP: {"id|host:cổng": (camera, [url...], host)}. url và url_sub cùng host:cổng là cùng
    một máy -> hỏi một lần, dùng chung IP nội bộ."""
    out = {}
    for c in cams():
        if c.get("transport") != "udp":
            continue
        for k in ("url", "url_sub"):
            url = c.get(k)
            if not url:
                continue
            u = urllib.parse.urlsplit(url)
            if not u.hostname:
                continue
            out.setdefault(f"{c['id']}|{u.hostname}:{u.port or 554}", (c, [], u.hostname))[1].append(url)
    return out


def nat_sync(force=False, only=None):
    """Giữ luật NAT khớp với các camera ở xa đang dùng UDP. force: hỏi lại ngay (only: chỉ các id này)."""
    if not iptables():
        return
    with _nat_lock:                                   # vòng lịch và nút "lưu camera" không chạy chồng nhau
        _nat_sync(force, only)


def _nat_sync(force, only):
    st = load(NAT_F, {})
    now = time.time()
    tg = _nat_targets()
    want = {}
    for key, (c, urls, host) in tg.items():
        e = st.get(key)
        if e is None:                                  # trạng thái kiểu cũ "id:url" -> giữ IP nội bộ đã biết
            e = {"src": None, "t": 0, "fails": 0}
            for u in urls:
                o = st.get(f"{c['id']}:{'url' if u == c.get('url') else 'url_sub'}") or {}
                if o.get("src") and o.get("sig") == hashlib.sha1(u.encode()).hexdigest()[:12]:
                    e.update(src=o["src"], t=o.get("t", 0))
                    break
            if not e["src"]:                           # vừa đổi host/cổng của chính camera này: giữ IP nội bộ cũ
                e["src"] = next((v.get("src") for k, v in st.items() if k.startswith(c["id"] + "|") and v.get("src")), None)
            st[key] = e
        try:
            e["pub"] = socket.gethostbyname(host)
        except OSError:
            pass                                       # DDNS tạm lỗi: dùng IP internet đã biết
        pub = e.get("pub")
        if not pub or ipaddress.ip_address(pub).is_private:
            continue                                   # camera trong mạng nhà: không cần
        uh = hashlib.sha1("\n".join(urls).encode()).hexdigest()[:12]
        fails = e.get("fails", 0)
        wait = NAT_RELEARN if not fails else min(NAT_RETRY[0] * 2 ** (fails - 1), NAT_RETRY[1])
        if (force and (only is None or c["id"] in only)) or e.get("uh") != uh or now - e.get("t", 0) >= wait:
            e["t"], e["uh"] = now, uh
            err, src = None, None
            for u in urls:
                try:
                    src, err = rtsp_source(u), None
                    break
                except OSError as ex:                  # cùng host:cổng, thử link kia cũng vậy
                    err = ex
                    break
                except ValueError as ex:
                    err = ex
            if err is None:
                if fails or src != e.get("src"):
                    log(f"{c['name']}: IP nội bộ camera {src or '(không khai)'}" + (f" – kết nối lại sau {fails} lần lỗi" if fails else ""))
                e.update(src=src, fails=0)
            else:
                e["fails"] = fails + 1
                if not fails:                          # chỉ ghi lần lỗi đầu, khỏi đầy log khi camera tắt lâu
                    log(f"{c['name']}: chưa hỏi được IP nội bộ camera ({err}); "
                        + (f"giữ luật NAT cũ {e['src']}" if e.get("src") else "thử lại sau 1 phút"))
        src = e.get("src")
        if src and src != pub and ipaddress.ip_address(src).is_private:
            if src in {s for s, _ in want} and (src, pub) not in want:
                log(f"{c['name']}: trùng IP nội bộ {src} với camera ở nơi khác, bỏ qua")
                continue
            want[(src, pub)] = c["id"]
    st = {k: v for k, v in st.items() if k in tg}     # bỏ camera đã xoá / trạng thái kiểu cũ
    save(NAT_F, st)
    have = nat_rules()
    for (src, pub), cid in have.items():
        if (src, pub) not in want:
            subprocess.run([iptables(), "-t", "nat", "-D", "OUTPUT", "-p", "udp", "-d", src, "-m", "comment", "--comment", NAT_TAG + cid,
                            "-j", "DNAT", "--to-destination", pub], capture_output=True, timeout=10)
            log(f"bỏ luật NAT {cid}: {src} -> {pub}")
    for (src, pub), cid in want.items():
        if (src, pub) not in have:
            subprocess.run([iptables(), "-t", "nat", "-I", "OUTPUT", "-p", "udp", "-d", src, "-m", "comment", "--comment", NAT_TAG + cid,
                            "-j", "DNAT", "--to-destination", pub], capture_output=True, timeout=10)
            log(f"thêm luật NAT {cid}: gói tới {src} (IP nội bộ camera tự khai) -> {pub} (IP internet hiện tại)")


def _nat_bg():
    try:
        nat_sync()
    except Exception as e:  # noqa
        log(f"lỗi NAT camera UDP: {e}")


def scheduler():
    while True:
        try:
            reconcile()
        except Exception as e:  # noqa
            log(f"lỗi vòng lịch: {e}")
        if not _nat_lock.locked():                     # hỏi camera ở xa có thể mất vài giây: chạy nền
            threading.Thread(target=_nat_bg, daemon=True).start()
        try:
            ensure_worker()
            ensure_livedet()
        except Exception as e:  # noqa
            log(f"lỗi bật bộ quét: {e}")
        try:
            if store_lock.acquire(blocking=False):   # đang chuyển thẻ thì để lượt sau
                try:
                    guard()
                finally:
                    store_lock.release()
        except Exception as e:  # noqa
            log(f"lỗi bảo vệ bộ nhớ: {e}")
        try:
            if store_lock.acquire(blocking=False):
                try:
                    slim_pass()
                finally:
                    store_lock.release()
        except Exception as e:  # noqa
            log(f"lỗi làm bản gọn: {e}")
        try:
            if archive_due():
                save(ARCH_F, {"last": date.today().isoformat()})
                threading.Thread(target=archive, daemon=True).start()
        except Exception as e:  # noqa
            log(f"lỗi hẹn giờ chuyển thẻ: {e}")
        time.sleep(max(1, 60 - datetime.now().second))


# ---------------- Cảnh báo: camera mất kết nối, có người (gửi Telegram) ----------------
# Một luồng nền (alerts_loop) mỗi ALERT_TICK giây:
#  - hỏi MediaMTX path nào sẵn sàng, nhớ camera "mất từ lúc nào" (web hiện dải cảnh báo; tuỳ chọn báo Telegram);
#  - đọc kết quả quét của worker (META/<cam>/<ngày>.json): có "lần có người" mới thì gửi Telegram ảnh -s<k>.jpg.
# Mọi thông báo mặc định TẮT. Telegram mặc định dùng token/chat_id/topic_id của [telegram] trong /opt/phonenvr/telegram.ini,
# ghi đè được trong alerts.json (chỉ quản trị; trả về giao diện thì che token).
ALERT_F = os.path.join(APP, "alerts.json")           # cài đặt cảnh báo; có thể chứa token Telegram -> quyền 600, KHÔNG commit
ALERT_ST_F = os.path.join(APP, "alerts_state.json")  # trạng thái lúc chạy: camera mất từ lúc nào, đoạn đã xét, tin đã gửi
TG_INI = "/opt/phonenvr/telegram.ini"
ALERT_DEF = {"tg_token": "", "tg_chat": "", "tg_topic": "",          # trống = lấy từ TG_INI
             "down_on": False, "down_min": 10,                       # báo khi camera mất quá N phút (và khi có lại)
             "people_on": False, "people_cams": None,                # None = mọi camera; danh sách id = chỉ các camera này
             "people_hours": "", "people_gap": 10,                   # khung giờ "22:00-06:00" (trống = cả ngày); phút chờ giữa 2 tin
             "disk_on": False,                                       # báo khi bộ nhớ PhoneNVR dùng vùng đệm / phải xoá bản chưa lên Drive / dưới 10 GB
             "rec_on": False}                                        # báo camera đang trong giờ ghi mà dừng ghi (khối "dừng ghi")
ALERT_TICK = 30           # giây mỗi vòng
DOWN_SHOW = 60            # path không sẵn sàng liên tục chừng này giây mới coi là mất (MediaMTX khởi động lại, camera nối lại nhanh)
PEOPLE_EVERY = 60         # giây giữa 2 lần đọc kết quả quét
PEOPLE_MAX_AGE = 2 * 3600 # lần có người cũ hơn chừng này (worker quét bù sau khi nghỉ vì nóng) thì không báo
TG_API = "https://api.telegram.org"
TG_TIMEOUT = 15
TG_TRIES = 3              # mỗi tin thử tối đa 3 lần (lỗi mạng / Telegram 429, 5xx); lỗi 4xx khác (sai token, sai chat) thì thôi
TG_QMAX = 30              # hàng đợi tối đa; đầy thì bỏ tin mới (ghi log)
TG_TOKEN_RE = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,60}$")
TG_CHAT_RE = re.compile(r"^(-?\d{1,20}|@[A-Za-z0-9_]{5,32})$")
HOURS_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-4]):[0-5]\d$")
alert_lock = threading.Lock()
ALERT_ST = None           # {"down": {id: {"since", "logged", "sent"}}, "people": {"seen": {"cam/ngày": {đoạn: n}}, "sent": {cam: [giây epoch]}}}
_PEOPLE_MT = {}           # "cam/ngày" -> mtime file kết quả đã đọc (không đọc lại file chưa đổi)
_PEOPLE_T = [0.0]
TG_Q = None               # queue.Queue các tin chờ gửi (tạo khi gửi tin đầu tiên)


# ----- Ngôn ngữ: khoá là câu tiếng Việt, bản dịch ở static/lang-<mã>.json (cùng cách khớp với static/i18n.js) -----
_lang = {}   # mã -> (mtime, câu cố định, [(regex, số thứ tự các chỗ trống, bản dịch)])


def langs():
    """{mã: tên} các ngôn ngữ có file dịch (chưa kể tiếng Việt, là chữ gốc)."""
    out = {}
    d = os.path.join(APP, "static")
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        m = re.match(r"^lang-([a-z]{2,3})\.json$", f)
        if m:
            out[m.group(1)] = str(load(os.path.join(d, f), {}).get("_name") or m.group(1))
    return out


def lang_table(code):
    p = os.path.join(APP, "static", f"lang-{code}.json")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return {}, []
    if code not in _lang or _lang[code][0] != mt:
        fixed, pats = {}, []
        for k, v in load(p, {}).items():
            if k.startswith("_") or not v:
                continue
            ids = re.findall(r"\{(\d)\}", k)
            if ids:
                parts = re.split(r"\{\d\}", k)
                pats.append((len("".join(parts)), re.compile(r"((?:(?! · ).)*?)".join(map(re.escape, parts)), re.S), ids, v))
            else:
                fixed[k] = v
        _lang[code] = (mt, fixed, [x[1:] for x in sorted(pats, key=lambda x: -x[0])])
    return _lang[code][1:]


def tr(text, code=None, names=(), depth=0):
    """Dịch chữ gửi ra ngoài trình duyệt (Telegram). Không có bản dịch thì giữ nguyên tiếng Việt."""
    code = code or settings().get("lang") or "vi"
    if code == "vi" or not text or text in names:
        return text
    if "\n" in text:
        return "\n".join(tr(x, code, names, depth) for x in text.split("\n"))
    fixed, pats = lang_table(code)
    m = re.match(r"^([\s·:(⚠✅⏸🚶\ufe0f]*)(.*?)([\s·:]*)$", text, re.S)
    a, s, z = m.groups()
    cands = ((text.strip(), "", ""), (s, a, z), (s.rstrip(")"), a, ")" * (len(s) - len(s.rstrip(")"))) + z))
    for cand, pre, post in cands:
        if cand in fixed:
            return pre + fixed[cand] + post
    for cand, pre, post in cands:
        for rx, ids, v in pats:
            g = rx.fullmatch(cand)
            if g:
                got = {i: tr(x, code, names, depth + 1) if depth < 4 else x for i, x in zip(ids, g.groups())}
                return pre + re.sub(r"\{(\d)\}", lambda q: got.get(q.group(1), ""), v) + post
    return " · ".join(tr(x, code, names, depth + 1) for x in text.split(" · ")) if " · " in text and depth < 4 else text


def i18n_html(page):
    """Điền danh sách ngôn ngữ vào trang (static/i18n.js đọc thẻ meta này)."""
    ls = langs()
    d = os.path.join(APP, "static")
    v = max([int(os.path.getmtime(os.path.join(d, f"lang-{k}.json"))) for k in ls] or [0])
    conf = json.dumps({"default": settings().get("lang") or "", "langs": ls, "v": v}, ensure_ascii=False)
    return page.replace('<meta name="pnvr-i18n" content="{}">', f'<meta name="pnvr-i18n" content="{html.escape(conf)}">', 1)


def alert_conf():
    a = dict(ALERT_DEF)
    a.update({k: v for k, v in load(ALERT_F, {}).items() if k in ALERT_DEF})
    return a


def alert_state():
    global ALERT_ST
    if ALERT_ST is None:
        st = load(ALERT_ST_F, {})
        ALERT_ST = {"down": st.get("down") or {}, "people": st.get("people") or {}, "live": st.get("live") or {}, "rec": st.get("rec") or {}}
    return ALERT_ST


def alert_state_save():
    try:
        save(ALERT_ST_F, alert_state())
    except OSError as e:
        log(f"cảnh báo: không lưu được trạng thái: {e}")


def tg_ini():
    """token/chat_id/topic_id trong mục [telegram] của telegram.ini (đọc lúc chạy, không in ra)."""
    import configparser
    cp = configparser.ConfigParser(inline_comment_prefixes=("#", ";"), interpolation=None)
    try:
        cp.read(TG_INI, encoding="utf-8")
    except (configparser.Error, OSError, UnicodeDecodeError):
        return {}
    if not cp.has_section("telegram"):
        return {}
    return {k: cp.get("telegram", s, fallback="").strip() for k, s in (("tg_token", "token"), ("tg_chat", "chat_id"), ("tg_topic", "topic_id"))}


def tg_conf(a=None):
    """(token, chat_id, topic_id) dùng để gửi: ô nào cctv ghi đè thì lấy của cctv, còn lại lấy của telegram.ini."""
    a = a or alert_conf()
    d = tg_ini()
    return tuple(str(a.get(k) or d.get(k) or "").strip() for k in ("tg_token", "tg_chat", "tg_topic"))


def tg_err(e):
    """Mô tả lỗi Telegram KHÔNG kèm URL (URL có token)."""
    if isinstance(e, urllib.error.HTTPError):
        try:
            desc = json.loads(e.read() or b"{}").get("description") or ""
        except (ValueError, OSError):
            desc = ""
        return f"HTTP {e.code}" + (f": {desc[:120]}" if desc else "")
    if isinstance(e, urllib.error.URLError):
        return f"mạng: {str(getattr(e, 'reason', '') or type(e).__name__)[:120]}"
    return type(e).__name__ + (f": {str(e)[:120]}" if not isinstance(e, OSError) else "")


def tg_call(method, fields, photo=None, conf=None):
    """Gọi Bot API (sendMessage / sendPhoto multipart). Trả về JSON trả lời; lỗi thì ném ngoại lệ."""
    tok, chat, topic = conf or tg_conf()
    if not (tok and chat):
        raise ValueError("chưa có token hoặc chat_id Telegram")
    fields = dict(fields, chat_id=chat)
    if topic:
        fields["message_thread_id"] = topic
    url = f"{TG_API}/bot{tok}/{method}"
    if photo is None:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode())
    else:
        b = secrets.token_hex(16)
        parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
        with open(photo, "rb") as f:
            parts.append(f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="cctv.jpg"\r\n'
                         f'Content-Type: image/jpeg\r\n\r\n'.encode() + f.read() + b"\r\n")
        parts.append(f"--{b}--\r\n".encode())
        req = urllib.request.Request(url, data=b"".join(parts), headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=TG_TIMEOUT) as r:
        res = json.loads(r.read() or b"{}")
    if not res.get("ok"):
        raise ValueError(str(res.get("description") or "Telegram trả lời lỗi")[:150])
    return res


def tg_retryable(e):
    return not isinstance(e, (urllib.error.HTTPError, ValueError)) or (isinstance(e, urllib.error.HTTPError) and (e.code == 429 or e.code >= 500))


def tg_send_now(text, photo=None, tries=TG_TRIES, wait=10):
    """Gửi một tin (chạy trong luồng gửi). Ảnh không còn thì gửi chữ. Trả về True nếu gửi được."""
    text = tr(text, names={c.get("name") for c in cams()})
    for k in range(tries):
        try:
            if photo and os.path.exists(photo):
                tg_call("sendPhoto", {"caption": text}, photo=photo)
            else:
                tg_call("sendMessage", {"text": text})
            return True
        except Exception as e:  # noqa
            log(f"Telegram lỗi (lần {k + 1}/{tries}): {tg_err(e)}")
            if not tg_retryable(e) or k == tries - 1:
                return False
            time.sleep(wait * (k + 1))
    return False


def tg_worker():
    while True:
        text, photo = TG_Q.get()
        try:
            tg_send_now(text, photo)
        except Exception as e:  # noqa
            log(f"Telegram lỗi: {tg_err(e)}")


def tg_send(text, photo=None):
    """Xếp tin vào hàng đợi gửi nền (không chặn luồng gọi)."""
    global TG_Q
    import queue
    with alert_lock:
        if TG_Q is None:
            TG_Q = queue.Queue(TG_QMAX)
            threading.Thread(target=tg_worker, daemon=True).start()
    try:
        TG_Q.put_nowait((text, photo))
        return True
    except queue.Full:
        log("Telegram: hàng đợi đầy, bỏ tin: " + text.splitlines()[0][:80])
        return False


DISK_ALERT_GAP = 6 * 3600   # cùng một loại báo bộ nhớ: tối đa 1 tin / 6 giờ
_disk_alert_t = {}


def disk_alert(kind, text):
    """Báo bộ nhớ PhoneNVR qua Telegram (nếu bật disk_on). kind: wait (dùng vùng đệm), lost (xoá bản chưa lên Drive), low (dưới sàn)."""
    try:
        if not alert_conf()["disk_on"]:
            return False
        now = time.time()
        if now - _disk_alert_t.get(kind, 0) < DISK_ALERT_GAP:
            return False
        _disk_alert_t[kind] = now
        return tg_send(text)
    except Exception as e:  # noqa
        log(f"lỗi báo bộ nhớ: {e}")
        return False


def fmt_dur(s):
    s = int(s)
    if s < 3600:
        return f"{max(1, s // 60)} phút"
    h, m = divmod(s // 60, 60)
    return f"{h} giờ" + (f" {m} phút" if m else "") if h < 48 else f"{h // 24} ngày"


# ----- camera mất kết nối -----
def down_should(c):
    """Camera "nên online": đang bật và MediaMTX luôn kéo luồng ghi của nó (không phải camera chỉ xem).
    Camera chỉ xem (sourceOnDemand) và path <id>_alt chỉ kéo khi có người xem, không sẵn sàng là bình thường.
    Camera ghi theo lịch mà ngoài giờ ghi vẫn được kéo (record: false, sourceOnDemand: false) nên vẫn tính."""
    return c.get("enabled", True) is not False and not view_only(c)


def down_check(now=None):
    """Một vòng theo dõi camera mất kết nối. MediaMTX không trả lời thì không kết luận gì."""
    now = now or time.time()
    r = mtx("GET", "/v3/paths/list")
    if "error" in r:
        return
    ready = {p.get("name"): bool(p.get("ready")) for p in r.get("items") or []}
    a, st, ch = alert_conf(), alert_state(), False
    dn = st["down"]
    cs = {c["id"]: c for c in cams() if down_should(c)}
    for cid in [x for x in dn if x not in cs]:      # camera đã xoá / tắt / chuyển sang chỉ xem: thôi theo dõi
        dn.pop(cid); ch = True
    for cid, c in cs.items():
        d = dn.get(cid)
        if ready.get(cid):
            if d:
                if d.get("logged"):
                    log(f"{c['name']}: có kết nối lại (mất {fmt_dur(now - d['since'])})")
                if d.get("sent") and a["down_on"]:
                    tg_send(f"✅ {c['name']}: đã có kết nối lại lúc {datetime.fromtimestamp(now):%H:%M %d/%m} (mất {fmt_dur(now - d['since'])})")
                dn.pop(cid); ch = True
            continue
        if not d:
            d = dn[cid] = {"since": now}; ch = True
        if now - d["since"] >= DOWN_SHOW and not d.get("logged"):
            d["logged"] = True; ch = True
            log(f"{c['name']}: mất kết nối từ {datetime.fromtimestamp(d['since']):%H:%M:%S}")
        if a["down_on"] and not d.get("sent") and now - d["since"] >= int(a["down_min"]) * 60:
            d["sent"] = True; ch = True
            tg_send(f"⚠️ {c['name']}: mất kết nối từ {datetime.fromtimestamp(d['since']):%H:%M %d/%m} ({fmt_dur(now - d['since'])})")
    if ch:
        alert_state_save()


def down_since(cid, now=None):
    """Lúc camera bắt đầu mất kết nối (giây epoch), 0 = đang kết nối / chưa đủ DOWN_SHOW giây."""
    d = alert_state()["down"].get(cid)
    return int(d["since"]) if d and (now or time.time()) - d["since"] >= DOWN_SHOW else 0


def alert_status(out):
    """Thêm down_since vào từng camera trong /api/status (người xem chỉ nhận camera được xem: status_for lọc sẵn)."""
    for c in out:
        c["down_since"] = down_since(c["id"])
        c["rec_stall"] = rec_stall_since(c["id"])     # camera dừng ghi từ lúc nào (khối "dừng ghi")


def down_list(user):
    """/api/down: camera đang mất kết nối mà người dùng được xem (nhẹ, web hỏi mỗi phút)."""
    out = []
    for c in cams():
        s = down_since(c["id"])
        if s and down_should(c) and cam_allowed(user, c["id"]):
            out.append({"id": c["id"], "name": c["name"], "since": s})
    return {"down": out, "now": int(time.time())}


# ----- camera ghi hình bị dừng ghi  -----
# Camera đang trong giờ ghi (want_record, không phải chỉ xem), path MediaMTX vẫn sẵn sàng (có tín hiệu), mà quá REC_STALL_S
# không có đoạn ghi mới hoặc đoạn đang ghi không lớn thêm -> sự cố "dừng ghi": log, dải cảnh báo trên web (rec_stall trong
# /api/status, chỉ quản trị thấy), Telegram nếu bật rec_on (1 tin mỗi sự cố, 1 tin khi ghi lại được). Mất kết nối (đã có cảnh
# báo riêng), ngoài giờ ghi, chế độ chỉ xem: không theo dõi (sự cố đang mở thì đóng lặng lẽ).
# Tiến triển = mtime đoạn MỚI NHẤT (bản gọn chỉ thay đoạn cũ, không đụng đoạn đang ghi) hoặc lúc thấy (tên, cỡ) của nó đổi.
# Bắt đầu theo dõi (khởi động, vào giờ ghi, có kết nối lại) thì được ân hạn REC_STALL_S.
REC_STALL_S = 20 * 60
_rec_seen = {}            # id -> {"f": (tên, cỡ) đoạn mới nhất, "chg": lúc thấy đổi, "since": lúc bắt đầu theo dõi}


def rec_newest(cid, now=None):
    """(tên, cỡ, mtime) của đoạn mới nhất trong bộ nhớ trong (hôm nay, chưa có thì hôm qua); None nếu không có."""
    t = datetime.fromtimestamp(now or time.time()).date()
    for day in (t.isoformat(), (t - timedelta(days=1)).isoformat()):
        d = os.path.join(REC, cid, day)
        try:
            names = [n for n in os.listdir(d) if SEG_RE.match(n)]
        except OSError:
            continue
        for n in sorted(names, reverse=True):
            try:
                s = os.stat(os.path.join(d, n))
            except OSError:
                continue
            return n, s.st_size, s.st_mtime
    return None


def rec_stall_since(cid):
    """Lúc camera bắt đầu dừng ghi (giây epoch, = lần cuối còn ghi được), 0 = bình thường."""
    return int((alert_state().get("rec") or {}).get(cid, {}).get("since") or 0)


def rec_check(now=None):
    """Một vòng theo dõi dừng ghi. MediaMTX không trả lời thì không kết luận gì."""
    now = now or time.time()
    r = mtx("GET", "/v3/paths/list")
    if "error" in r:
        return
    ready = {p.get("name"): bool(p.get("ready")) for p in r.get("items") or []}
    a, st, ch = alert_conf(), alert_state(), False
    rs = st.setdefault("rec", {})
    cs = {c["id"]: c for c in cams()}
    for cid in [x for x in list(rs) + list(_rec_seen) if x not in cs]:     # camera đã xoá
        rs.pop(cid, None); _rec_seen.pop(cid, None); ch = True
    for cid, c in cs.items():
        if not (want_record(c) and not view_only(c) and ready.get(cid)):
            _rec_seen.pop(cid, None)
            d = rs.pop(cid, None)
            if d:
                ch = True
                why = "mất kết nối" if want_record(c) and not view_only(c) else "ngoài giờ ghi / không ghi"
                log(f"{c['name']}: thôi theo dõi dừng ghi ({why})")
            continue
        f = rec_newest(cid, now)
        key = (f[0], f[1]) if f else None
        sn = _rec_seen.get(cid)
        if sn is None:
            sn = _rec_seen[cid] = {"f": key, "chg": 0, "since": now}
        elif key != sn["f"]:
            sn.update(f=key, chg=now)
        prog = max(f[2] if f else 0, sn["chg"])                # lần cuối thấy ghi thêm được
        d = rs.get(cid)
        if d:
            if prog > d["since"] + 1:                          # ghi lại được
                rs.pop(cid); ch = True
                log(f"{c['name']}: ghi hình lại (dừng {fmt_dur(now - d['since'])})")
                if d.get("sent") and a["rec_on"]:
                    tg_send(f"✅ {c['name']}: đã ghi hình lại lúc {datetime.fromtimestamp(now):%H:%M %d/%m} (dừng {fmt_dur(now - d['since'])})")
                continue
        else:
            last = max(prog, sn["since"])
            if now - last < REC_STALL_S:
                continue
            d = rs[cid] = {"since": int(last)}; ch = True
            log(f"{c['name']}: dừng ghi hình từ {datetime.fromtimestamp(last):%H:%M:%S} (quá {REC_STALL_S // 60} phút không có dữ liệu ghi mới dù camera vẫn kết nối)")
        if a["rec_on"] and not d.get("sent"):                  # tối đa 1 tin mỗi sự cố (bật công tắc giữa chừng cũng báo)
            d["sent"] = True; ch = True
            tg_send(f"⏸️ {c['name']}: dừng ghi hình từ {datetime.fromtimestamp(d['since']):%H:%M %d/%m} ({fmt_dur(now - d['since'])}) dù camera vẫn kết nối")
    if ch:
        alert_state_save()


# ----- có người (kết quả quét của worker) -----
def seg_start(day, name):
    m = SEG_RE.match(name)
    try:
        return datetime.strptime(f"{day} {m.group(1)}:{m.group(2)}:{m.group(3)}", "%Y-%m-%d %H:%M:%S") if m else None
    except ValueError:
        return None


def people_events(cam, day, name, v, start=0):
    """Các lần có người thứ k >= start của một đoạn: [(k, giờ thật datetime, ảnh hoặc None)]."""
    t0 = seg_start(day, name)
    ppl = v.get("people") or []
    if not t0:
        return []
    shots = v.get("shots") or []
    out = []
    for k in range(start, len(ppl)):
        s = shots[k] if k < len(shots) else None
        sec = s if s is not None else (ppl[k][0] if ppl[k] else 0)
        img = os.path.join(META, cam, day, f"{name[:-4]}-s{k}.jpg") if s is not None else None
        out.append((k, t0 + timedelta(seconds=float(sec or 0)), img))
    return out


def people_check(now=None):
    """Một vòng: đoạn mới quét xong có lần có người mới -> gửi Telegram (theo camera, khung giờ, thời gian chờ).
    Lần đầu bật (chưa có trạng thái): chỉ ghi nhận những gì đã có, KHÔNG gửi dồn sự kiện cũ."""
    now = now or time.time()
    a, st = alert_conf(), alert_state()
    if not a["people_on"]:
        if st["people"]:
            st["people"] = {}; _PEOPLE_MT.clear(); alert_state_save()
        return
    p = st["people"]
    first = "seen" not in p
    seen, sent = p.setdefault("seen", {}), p.setdefault("sent", {})
    today = datetime.fromtimestamp(now).date()
    want_days = {(today - timedelta(days=i)).isoformat() for i in (0, 1)}
    gap, sel, ch = max(0, int(a["people_gap"])) * 60, a["people_cams"], first
    byid = {c["id"]: c for c in cams()}
    for key in [k for k in seen if k.split("/")[-1] not in want_days]:
        seen.pop(key); _PEOPLE_MT.pop(key, None); ch = True
    for cid, c in byid.items():
        for day in sorted(want_days):
            key, f = f"{cid}/{day}", os.path.join(META, cid, day + ".json")
            try:
                mt = os.path.getmtime(f)
            except OSError:
                continue                          # chưa có file: khi có, mọi đoạn trong đó là mới (trừ lần đầu bật)
            if _PEOPLE_MT.get(key) == mt and key in seen:
                continue
            m = load(f, {})
            _PEOPLE_MT[key] = mt
            old = seen.get(key)
            cur = seen[key] = {}
            ch = True
            for name, v in sorted(m.items()):
                if not SEG_RE.match(name) or not isinstance(v, dict):
                    continue
                n = len(v.get("people") or [])
                cur[name] = n
                start = (old or {}).get(name, 0)    # đoạn mới: 0; quét lại có thêm lần có người: từ lần thứ n cũ
                if first or n <= start:
                    continue
                if c.get("enabled", True) is False or (sel is not None and cid not in sel):
                    continue
                for k, t, img in people_events(cid, day, name, v, start):
                    te = t.timestamp()
                    if now - te > PEOPLE_MAX_AGE or not in_schedule(a["people_hours"], t):
                        continue
                    lst = sent.setdefault(cid, [])
                    if any(abs(te - x) < gap for x in lst):
                        continue
                    lst.append(te)
                    tg_send(f"🚶 Có người: {c['name']}\n{t:%H:%M:%S} {t:%d/%m/%Y}", img)
    for cid in list(sent):                         # chỉ nhớ 1 ngày tin đã gửi
        sent[cid] = [x for x in sent[cid] if now - x < 86400]
        if not sent[cid]:
            sent.pop(cid)
    if ch:
        alert_state_save()


def live_people_check(now=None):
    """Ảnh có người mới của livedet.py (index ảnh chuyển động, mục có "p") -> Telegram ngay (vòng ALERT_TICK).
    Cùng cài đặt với thông báo có người: bật/tắt, camera, khung giờ, thời gian chờ. Lần đầu: chỉ ghi nhận."""
    now = now or time.time()
    a, st = alert_conf(), alert_state()
    lv = st.setdefault("live", {})
    if not a["people_on"]:
        if lv:
            st["live"] = {}; alert_state_save()
        return
    first = "seen" not in lv
    seen, sent = lv.setdefault("seen", {}), st["people"].setdefault("sent", {})
    day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    gap, sel, ch = max(0, int(a["people_gap"])) * 60, a["people_cams"], first
    for key in [k for k in seen if not k.endswith("/" + day)]:
        seen.pop(key); ch = True
    for c in cams():
        if not live_on(c):
            continue
        key = f"{c['id']}/{day}"
        idx = snap_index(c["id"], day)
        start = seen.get(key, 0 if not first else len(idx))
        if len(idx) != seen.get(key):
            seen[key] = len(idx); ch = True
        if first or (sel is not None and c["id"] not in sel):
            continue
        for e in idx[start:]:
            if not e.get("p") or now - float(e.get("t") or 0) > PEOPLE_MAX_AGE:
                continue
            t = datetime.fromtimestamp(float(e["t"]))
            if not in_schedule(a["people_hours"], t):
                continue
            lst = sent.setdefault(c["id"], [])
            if any(abs(e["t"] - x) < gap for x in lst):
                continue
            lst.append(e["t"])
            img = os.path.join(SNAPS, c["id"], day, str(e.get("f") or ""))
            tg_send(f"🚶 Có người: {c['name']}\n{t:%H:%M:%S} {t:%d/%m/%Y}", img if SNAP_F_RE.match(str(e.get("f") or "")) and os.path.exists(img) else None)
    if ch:
        alert_state_save()


def alerts_loop():
    while True:
        try:
            down_check()
        except Exception as e:  # noqa
            log(f"lỗi theo dõi camera mất kết nối: {e}")
        try:
            if time.time() - _PEOPLE_T[0] >= PEOPLE_EVERY:
                _PEOPLE_T[0] = time.time()
                people_check()
        except Exception as e:  # noqa
            log(f"lỗi thông báo có người: {e}")
        try:
            live_people_check()
        except Exception as e:  # noqa
            log(f"lỗi thông báo có người (trực tiếp): {e}")
        try:
            rec_check()
        except Exception as e:  # noqa
            log(f"lỗi theo dõi dừng ghi: {e}")
        time.sleep(ALERT_TICK)


# ----- API cài đặt cảnh báo -----
def alert_pub(a=None):
    """Cài đặt trả về giao diện: KHÔNG có token (chỉ cho biết đã đặt chưa, lấy từ đâu)."""
    a = a or alert_conf()
    d = tg_ini()
    tok, chat, _ = tg_conf(a)
    return {k: v for k, v in a.items() if k != "tg_token"} | {
        "tg_token_set": bool(a["tg_token"]), "tg_default": bool(d.get("tg_token") and d.get("tg_chat")),
        "tg_default_chat": bool(d.get("tg_chat")), "tg_default_topic": d.get("tg_topic", ""),
        "tg_ready": bool(tok and chat), "tg_src": "cctv" if a["tg_token"] else "file" if d.get("tg_token") else ""}


def alert_save(d):
    """Lưu cài đặt cảnh báo (chỉ quản trị). Token: gửi chuỗi mới để đặt, tg_token_clear=true để bỏ ghi đè."""
    if not isinstance(d, dict):
        return {"error": "dữ liệu sai"}, 400
    a = alert_conf()
    for k in ("down_on", "people_on", "disk_on", "rec_on"):
        if k in d:
            a[k] = d[k] is True or str(d[k]).lower() in ("1", "true")
    for k, lo, hi, lab in (("down_min", 1, 1440, "Số phút mất kết nối"), ("people_gap", 0, 1440, "Thời gian chờ giữa hai tin")):
        if k in d:
            try:
                v = int(d[k])
            except (TypeError, ValueError):
                v = None
            if v is None or not lo <= v <= hi:
                return {"error": f"{lab}: từ {lo} đến {hi}"}, 400
            a[k] = v
    if "people_hours" in d:
        h = re.sub(r"\s+", "", str(d["people_hours"] or ""))
        if h and not HOURS_RE.match(h):
            return {"error": "Khung giờ: dạng 22:00-06:00, để trống = cả ngày"}, 400
        a["people_hours"] = h
    if "people_cams" in d:
        pc = d["people_cams"]
        if pc is not None:
            ids = {c["id"] for c in cams()}
            if not isinstance(pc, list):
                return {"error": "Danh sách camera sai"}, 400
            pc = [x for x in pc if isinstance(x, str) and x in ids]
        a["people_cams"] = pc
    if "tg_chat" in d:
        v = str(d["tg_chat"] or "").strip()
        if v and not TG_CHAT_RE.match(v):
            return {"error": "chat_id Telegram: số (nhóm thường bắt đầu bằng -100) hoặc @tên_kênh"}, 400
        a["tg_chat"] = v
    if "tg_topic" in d:
        v = str(d["tg_topic"] or "").strip()
        if v and not v.isdigit():
            return {"error": "topic_id Telegram: chỉ gồm chữ số"}, 400
        a["tg_topic"] = v
    if d.get("tg_token_clear"):
        a["tg_token"] = ""
    elif str(d.get("tg_token") or "").strip():
        v = str(d["tg_token"]).strip()
        if not TG_TOKEN_RE.match(v):
            return {"error": "Token bot Telegram không đúng dạng (vd. 123456789:AA…)"}, 400
        a["tg_token"] = v
    with alert_lock:
        old = alert_conf()
        save(ALERT_F, a)
    for k, lab in (("down_on", "báo camera mất kết nối"), ("people_on", "thông báo có người"), ("disk_on", "báo bộ nhớ PhoneNVR"), ("rec_on", "báo camera dừng ghi")):
        if a[k] != old[k]:
            log("Cảnh báo: " + ("BẬT " if a[k] else "TẮT ") + lab)
    if a["tg_token"] != old["tg_token"]:
        log("Cảnh báo: " + ("đặt token Telegram riêng" if a["tg_token"] else "bỏ token Telegram riêng (dùng của telegram.ini)"))
    return alert_pub(a), 200


def alert_test():
    """Nút "Gửi thử": gửi ngay một tin chữ (không qua hàng đợi) để báo lỗi cho người bấm."""
    try:
        tg_call("sendMessage", {"text": tr(f"PhoneNVR: tin thử lúc {datetime.now():%H:%M:%S %d/%m/%Y}")})
    except Exception as e:  # noqa
        why = tg_err(e)                           # đọc thân trả lời HTTPError một lần
        log(f"Telegram gửi thử lỗi: {why}")
        return {"error": "Gửi thử lỗi: " + why}, 502
    log("Telegram: đã gửi tin thử")
    return {"ok": True}, 200


def alerts_get(path, user):
    if path == "/api/down":
        return down_list(user), 200
    if user["role"] != "admin":
        return {"error": "Tài khoản này chỉ được xem"}, 403
    if path == "/api/alerts":
        return alert_pub(), 200
    return {"error": "không có"}, 404


def alerts_post(path, d):
    if path == "/api/alerts":
        return alert_save(d)
    if path == "/api/alerts/test":
        return alert_test()
    return {"error": "không có"}, 404


# ---------------- Lưu trữ ----------------
def free_gb(p):
    try:
        st = os.statvfs(p)
        return st.f_bavail * st.f_frsize / 1e9
    except OSError:
        return None


def total_gb(p):
    try:
        st = os.statvfs(p)
        return st.f_blocks * st.f_frsize / 1e9
    except OSError:
        return None


def sd_present():
    return os.path.exists(SD_DEV)


def sd_on():
    """Cài đặt "Dùng thẻ nhớ". Tắt thì mọi chỗ coi như không có thẻ (không chuyển, không đọc, không xem lại từ thẻ)."""
    return bool(settings().get("sd_on", True))


def sd_mounted():
    if not sd_on():
        return False
    try:
        return any(l.split()[1] == SD_MNT for l in open("/proc/mounts"))
    except OSError:
        return False


def sd_mount():
    if sd_mounted():
        return True
    if not sd_on() or not sd_present():
        return False
    os.makedirs(SD_MNT, exist_ok=True)
    r = subprocess.run(["mount", "-t", "exfat", "-o", "noatime", SD_DEV, SD_MNT], capture_output=True, text=True)
    if r.returncode != 0:
        log(f"không gắn được thẻ nhớ: {r.stderr.strip()}")
        return False
    os.makedirs(SD_DIR, exist_ok=True)
    return True


def segments_on_disk(root, cam, day):
    """Đọc danh sách đoạn từ thư mục: [(start datetime, path, size)]."""
    d = os.path.join(root, cam, day)
    out = []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    for n in names:
        m = SEG_RE.match(n)
        if not m:
            continue
        h, mi, s, frac = m.groups()
        start = datetime.strptime(f"{day} {h}:{mi}:{s}", "%Y-%m-%d %H:%M:%S") + timedelta(microseconds=int(frac[:6].ljust(6, "0")))
        p = os.path.join(d, n)
        out.append((start, p, os.path.getsize(p)))
    return out


def mtx_list(cam, start=None, end=None):
    q = {"path": cam}
    if start:
        q["start"] = start
    if end:
        q["end"] = end
    try:
        with urllib.request.urlopen("http://127.0.0.1:9996/list?" + urllib.parse.urlencode(q), timeout=10) as r:
            return json.loads(r.read())
    except Exception:  # noqa
        return []


DUR_BAD = 1.0   # giây: thời lượng nhỏ hơn coi là ghi sai


def durations_for(cam, day):
    """Thời lượng từng file trong một ngày. Trả về {tên file: giây}.
    File đã thay bằng bản gọn: lấy index.json (ghi lúc làm bản gọn); còn lại tính theo MediaMTX."""
    segs = segments_on_disk(REC, cam, day)
    known = {k: v for k, v in load(os.path.join(REC, cam, day, "index.json"), {}).items() if isinstance(v, (int, float)) and v > 0}
    lst = mtx_list(cam, f"{day}T00:00:00+07:00", (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%dT00:00:00+07:00"))
    # MediaMTX gộp các file liền nhau; tính lại theo file: dựa vào thời điểm file sau
    spans = []
    for it in lst:
        st = datetime.fromisoformat(it["start"]).replace(tzinfo=None)
        spans.append((st, st + timedelta(seconds=it["duration"])))
    out = {}
    for i, (st, p, _) in enumerate(segs):
        # các khoảng MediaMTX chồng nhau vài chục ms ở chỗ nối file: khoảng trước kết thúc ngay sau lúc file này
        # bắt đầu. Lấy khoảng kéo dài nhất chứa lúc bắt đầu, không lấy khoảng đầu tiên khớp (từng ra 0,02 giây)
        ends = [b for a, b in spans if a - timedelta(seconds=2) <= st < b]
        end = max(ends) if ends else None
        if i + 1 < len(segs):
            nxt = segs[i + 1][0]
            end = min(end, nxt) if end else nxt
        out[os.path.basename(p)] = max(0.0, (end - st).total_seconds()) if end else 0.0
    out.update({k: v for k, v in known.items() if k in out and v >= DUR_BAD})
    # index.json ghi sai từ bản cũ (< 1 giây cho đoạn 15 phút): đo lại bằng ffprobe, sửa luôn index.json
    fix = {}
    for i, (st, p, _) in enumerate(segs[:-1]):
        n = os.path.basename(p)
        if n in known and known[n] < DUR_BAD:
            d = probe_dur(p)
            if d >= DUR_BAD or d > known[n]:
                fix[n] = out[n] = d
    if fix:
        try:
            write_index(os.path.join(REC, cam, day), fix)
            log(f"sửa thời lượng sai trong index.json {cam}/{day}: {len(fix)} đoạn")
        except OSError:
            pass
    return out


def probe_dur(p):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                           capture_output=True, text=True, timeout=20)
        return float(r.stdout.strip())
    except (subprocess.SubprocessError, ValueError, OSError):
        return 0.0


def write_index(dest_dir, durs):
    idx_f = os.path.join(dest_dir, "index.json")
    idx = load(idx_f, {})
    idx.update(durs)
    with open(idx_f, "w") as f:
        json.dump(idx, f)


def sha256_file(p, drop_cache=False):
    """Băm file. drop_cache=True: bỏ bản trong RAM trước, buộc đọc lại từ thẻ (nếu không thì
    so sánh chỉ đọc lại page cache vừa ghi, thẻ ghi hỏng cũng không phát hiện được)."""
    h = hashlib.sha256()
    with open(p, "rb") as f:
        if drop_cache:
            try:
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            except (AttributeError, OSError):
                pass
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


COPY_TRIES = 3   # thẻ hiện tại (SDABC 32 GB) thỉnh thoảng ghi sai một khối 192 KB: chép lại thường là đúng


def copy_verified(src, dst, label=None, tries=COPY_TRIES, keep_bad=False):
    """Chép src -> dst qua file .part: fsync, bỏ cache, đọc lại từ thẻ để so băm, đúng mới đổi tên.
    Đọc lại không khớp thì chép lại (tối đa tries lần). True nếu dst là bản sao đúng từng byte.
    keep_bad=True (bộ nhớ trong sắp đầy, bản trong máy sẽ bị xoá): hết lượt vẫn sai thì vẫn giữ bản trên thẻ
    (thường chỉ sai vài trăm KB, còn hơn mất cả đoạn) và trả True. Lỗi thì dọn .part, không động tới src."""
    tmp = dst + ".part"
    label = label or src
    try:
        want = sha256_file(src)
        for i in range(1, tries + 1):
            with open(src, "rb") as fi, open(tmp, "wb") as fo:
                shutil.copyfileobj(fi, fo, 1 << 20)
                fo.flush()
                os.fsync(fo.fileno())
            same_size = os.path.getsize(tmp) == os.path.getsize(src)
            if same_size and sha256_file(tmp, drop_cache=True) == want:
                os.replace(tmp, dst)
                if i > 1:
                    log(f"chép lại lần {i} thì đúng: {label}")
                return True
            log(f"chép sai {label} (lần {i}/{tries}, đọc lại từ thẻ không khớp)")
        if keep_bad and same_size:
            os.replace(tmp, dst)
            log(f"bộ nhớ trong sắp đầy: giữ bản trên thẻ của {label} dù chép sai (còn hơn xoá)")
            return True
        log(f"chép sai {label} sau {tries} lần, giữ lại bản trong máy")
        os.remove(tmp)
        return False
    except OSError as e:
        log(f"lỗi chép {label} sang thẻ: {e}, giữ lại bản trong máy")
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


SLIM_SD = True   # lưu thẻ bản gọn: hình giữ nguyên, tiếng PCM 128 kbps -> AAC 32 kbps


def _probe(src, sel, entry):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", sel, "-show_entries", entry, "-of", "csv=p=0", src],
                           capture_output=True, text=True, timeout=120)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _vpackets(src):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                            "stream=nb_read_packets", "-of", "csv=p=0", src], capture_output=True, text=True, timeout=300)
        v = r.stdout.strip().split(",")[0] if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        v = None
    return int(v) if v and v.isdigit() else None


def _vpackets_from_key(src):
    """Số gói hình kể từ khung khoá đầu tiên = số khung xem được. Đoạn MediaMTX bắt đầu sau khi mất kết nối
    có thể mở đầu bằng nửa GOP không có khung khoá (vd shopcam 14/12: 29 gói ~1,9 s): chính file gốc cũng không
    giải mã được các khung đó, và ffmpeg -c copy bỏ chúng. None nếu lỗi, 0 nếu không có khung khoá nào."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=flags",
                            "-of", "csv=p=0", src], capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    fl = r.stdout.split()
    k = next((i for i, f in enumerate(fl) if "K" in f), None)
    return 0 if k is None else len(fl) - k


def slim_copy(src):
    """Bản gọn của một đoạn để lưu thẻ: hình chép nguyên (không mã hoá lại, không giảm chất lượng),
    tiếng PCM của MediaMTX (128 kbps) đổi thành AAC 32 kbps - lấy bản .m4a worker đã làm nếu có, không thì mã hoá
    (8 kHz một kênh, rất nhẹ). MP4 thường, moov ở đầu, H.265 gắn hvc1.
    Trả về đường dẫn file tạm (người gọi xoá) hoặc None: không có tiếng PCM / lỗi / không nhỏ hơn -> chép file gốc."""
    ac = _probe(src, "a:0", "stream=codec_name")
    if not ac or not ac.startswith("pcm_"):
        return None
    aud = audio_of(src)
    os.makedirs(CACHE, exist_ok=True)
    for f in os.listdir(CACHE):    # file tạm sót lại khi máy tắt giữa chừng
        if f.endswith(".slim.part") and time.time() - os.path.getmtime(os.path.join(CACHE, f)) > 3600:
            try:
                os.remove(os.path.join(CACHE, f))
            except OSError:
                pass
    tmp =os.path.join(CACHE, "slim-" + os.path.basename(os.path.dirname(os.path.dirname(src))) + "-" + os.path.basename(src)[:-4] + ".slim.part")   # không đuôi .mp4: clip_lock_cleanup không dọn nhầm
    cmd = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-y", "-i", src]
    cmd += ["-i", aud, "-map", "0:v:0", "-map", "1:a:0", "-c", "copy"] if aud else \
           ["-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-c:a", "aac", "-aac_coder", "fast", "-b:a", "32k"]
    if vcodec(src) == "hevc":
        cmd += ["-tag:v", "hvc1"]
    try:
        r = subprocess.run(cmd + ["-movflags", "+faststart", "-f", "mp4", tmp], capture_output=True, text=True, timeout=900)
        ok = r.returncode == 0 and os.path.exists(tmp)
        why = r.stderr.strip()[:150]
        if ok:
            a, b = _vpackets_from_key(src), _vpackets(tmp)   # hình phải đủ từng khung xem được
            ok = bool(a) and a == b and os.path.getsize(tmp) < os.path.getsize(src)
            why = "đoạn không có khung khoá nào" if a == 0 else f"số khung hình {a} -> {b}"
    except (OSError, subprocess.SubprocessError) as e:
        ok, why = False, str(e)
    if not ok:
        log(f"không làm được bản gọn {src} ({why}), chép file gốc")
        try:
            os.remove(tmp)
        except OSError:
            pass
        return None
    return tmp


def move_file(cam, day, src, durs, keep_bad=False):
    """Chép một file sang thẻ, kiểm tra, rồi xoá bản trong máy. True nếu thành công.
    False thì bản trong máy vẫn còn nguyên: người gọi quyết định có xoá hay không."""
    dest_dir = os.path.join(SD_DIR, cam, day)
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except OSError as e:
        log(f"không tạo được thư mục trên thẻ: {e}")
        return False
    dst = os.path.join(dest_dir, os.path.basename(src))
    need = os.path.getsize(src) / 1e9 + settings()["sd_min_free_gb"]
    while (free_gb(SD_MNT) or 0) < need:
        if not sd_drop_oldest(keep_day=(cam, day)):
            log("thẻ nhớ đầy, không còn ngày cũ để xoá")
            return False
    slim = slim_copy(src) if SLIM_SD else None
    try:
        ok = copy_verified(slim or src, dst, label=src, keep_bad=keep_bad)
    finally:
        if slim:
            try:
                os.remove(slim)
            except OSError:
                pass
    if not ok:
        return False
    try:
        write_index(dest_dir, {os.path.basename(src): durs.get(os.path.basename(src), 0)})
    except OSError as e:
        log(f"không ghi được index.json trên thẻ: {e}")   # file đã chép đúng, chỉ thiếu thời lượng
    os.remove(src)
    return True


def drop_day_if_empty(d):
    """Thư mục ngày không còn đoạn nào: xoá index.json rồi xoá thư mục."""
    try:
        if os.path.isdir(d) and not any(SEG_RE.match(x) for x in os.listdir(d)):
            try:
                os.remove(os.path.join(d, "index.json"))
            except OSError:
                pass
            if not os.listdir(d):
                os.rmdir(d)
    except OSError:
        pass


SLIM_MIN_AGE = 180          # giây: đoạn chưa đổi trong 3 phút mới coi là ghi xong
SLIM_UNSCANNED_H = 3        # worker chưa quét sau 3 giờ (máy nóng, tắt quét…) thì vẫn làm gọn
SLIM_BATCH = 6              # tối đa mỗi phút (mỗi đoạn ~1-2 giây trên PhoneNVR)


def slim_pass():
    """Thay các đoạn đã ghi xong trên bộ nhớ trong bằng bản gọn (MỌI camera có ghi): hình giữ nguyên từng khung,
    tiếng PCM -> AAC. Chờ worker quét xong (worker dựa vào tiếng gốc để làm .m4a). Thời lượng ghi vào index.json
    của ngày TRƯỚC khi thay, nên Xem lại không phụ thuộc MediaMTX đọc bản gọn. index.json cũng đánh dấu đoạn đã xét."""
    if not SLIM_SD:
        return 0
    now, n_done = time.time(), 0
    days_ = internal_days()
    newest = {}
    for d, cam in days_:                        # đoạn mới nhất mỗi camera có thể đang ghi: không đụng
        segs = segments_on_disk(REC, cam, d)
        if segs:
            newest[cam] = segs[-1][1]
    for d, cam in days_:
        dd = os.path.join(REC, cam, d)
        idx = load(os.path.join(dd, "index.json"), {})
        meta = load(os.path.join(META, cam, d + ".json"), {})
        durs = None
        for _, p, _ in segments_on_disk(REC, cam, d):
            n = os.path.basename(p)
            if n in idx or p == newest.get(cam):
                continue
            try:
                age = now - os.path.getmtime(p)
            except OSError:
                continue
            if age < SLIM_MIN_AGE or (n not in meta and age < SLIM_UNSCANNED_H * 3600):
                continue
            if durs is None:
                durs = durations_for(cam, d)
            write_index(dd, {n: durs.get(n, 0)})
            s = slim_copy(p)
            if s:
                try:
                    before = os.path.getsize(p)
                    shutil.move(s, p)            # cùng ổ: đổi tên tức thì
                    state["slim"] = state.get("slim", 0) + before - os.path.getsize(p)
                except OSError as e:
                    log(f"không thay được bản gọn {p}: {e}")
                    try:
                        os.remove(s)
                    except OSError:
                        pass
            n_done += 1
            if n_done >= SLIM_BATCH:
                return n_done
    return n_done


def sd_drop_oldest(keep_day=None):
    days = []
    for cam in os.listdir(SD_DIR) if os.path.isdir(SD_DIR) else []:
        for d in os.listdir(os.path.join(SD_DIR, cam)):
            days.append((d, cam))
    days.sort()
    for d, cam in days:
        if keep_day and (cam, d) == keep_day:
            continue
        miss = drive_missing(cam, [p for _, p, _ in segments_on_disk(SD_DIR, cam, d)])
        shutil.rmtree(os.path.join(SD_DIR, cam, d), ignore_errors=True)
        if miss:
            drive_st["lost"] += len(miss)
        log(f"thẻ nhớ: xoá ngày cũ {cam}/{d}" + (f" ({len(miss)} file chưa kịp lên Drive)" if miss else ""))
        return True
    return False


def cam_by_id():
    return {c["id"]: c for c in cams()}


def internal_days():
    out = []
    if not os.path.isdir(REC):
        return out
    for cam in os.listdir(REC):
        for d in os.listdir(os.path.join(REC, cam)):
            if re.match(r"\d{4}-\d\d-\d\d$", d):
                out.append((d, cam))
    return sorted(out)


def evict(cam, day, files, reason, force=False):
    """Đẩy file ra khỏi bộ nhớ trong.
    - Camera tắt "lưu thẻ": xoá (đúng chính sách giữ N ngày).
    - Camera bật "lưu thẻ": chuyển sang thẻ; chuyển không được (thiếu thẻ, thẻ đầy, chép sai) thì GIỮ LẠI,
      trừ khi force=True (bộ nhớ trong sắp đầy, phải xoá để camera còn ghi được).
    Trả về số file còn giữ lại."""
    c = cam_by_id().get(cam, {})
    wants_sd = c.get("archive", True) and sd_on()       # tắt dùng thẻ: như camera không lưu thẻ (lên Drive rồi xoá)
    to_sd = wants_sd and sd_mount()
    durs = durations_for(cam, day) if to_sd else {}
    moved = deleted = kept = lost = 0
    t_up = time.time()
    for p in files:
        if to_sd and move_file(cam, day, p, durs, keep_bad=force):
            moved += 1
        elif (force or not wants_sd) and drive_missing(cam, [p]) and (force or time.time() - t_up > DRIVE_EVICT_MAX or not drive_upload(cam, day, p)):
            if force:                      # bộ nhớ sắp đầy: không chờ tải, xoá luôn
                lost += 1
                try:
                    os.remove(p)
                except FileNotFoundError:
                    pass
                deleted += 1
            else:
                kept += 1                  # chưa lên được Drive: giữ lại, lượt sau thử tiếp
        elif force or not wants_sd:
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
            deleted += 1
        else:
            kept += 1
    d = os.path.join(REC, cam, day)
    drop_day_if_empty(d)
    why = "" if to_sd or not wants_sd else " (không gắn được thẻ)"
    if lost:
        drive_st["lost"] += lost
        why += f", {lost} file chưa kịp lên Drive"
    log(f"{reason}: {cam}/{day} chuyển thẻ {moved} file, xoá {deleted} file, giữ lại {kept} file{why}")
    return kept


def archive():
    if not store_lock.acquire(blocking=False):
        return
    try:
        state["archive"] = f"đang chạy từ {datetime.now():%H:%M}"
        byid = cam_by_id()
        kept = 0
        for d, cam in internal_days():
            keep = keep_of(byid[cam]) if cam in byid else int(settings()["keep_days"])
            cutoff = (date.today() - timedelta(days=keep - 1)).isoformat()
            if d < cutoff:
                kept += evict(cam, d, [p for _, p, _ in segments_on_disk(REC, cam, d)], "chuyển ngày cũ")
        state["archive"] = f"xong lúc {datetime.now():%d/%m %H:%M}" + (f", còn {kept} file chưa chuyển được (giữ trong máy)" if kept else "")
    except Exception as e:  # noqa
        state["archive"] = f"lỗi: {e}"
        log(f"lỗi khi chuyển sang thẻ: {e}")
    finally:
        store_lock.release()


# ----- Bảo vệ ổ : 3 mức trống của bộ nhớ trong -----
# - min_free_gb (15): mức lý tưởng. Dưới mức này xoá giờ ghi cũ nhất ĐÃ CÓ trên Drive (hoặc camera không dùng Drive).
# - vùng đệm guard_buffer_gb (2): còn lại toàn file chưa lên Drive (Drive chậm/mất kết nối) thì CHỜ tải lên,
#   cho ổ xuống tới (min_free_gb - đệm) = 13 GB; dưới đó mới xoá cả file chưa lên Drive (cũ nhất trước, ghi log + báo).
# - GUARD_FLOOR_GB (10): sàn bắt buộc, không cài đặt nào được thấp hơn; xuất video không được kéo ổ xuống dưới mức xoá ép.
# Không đụng file mới nhất của mỗi camera (đang ghi); xoá file đang được đọc (phát lại / tải lên) vẫn an toàn trên Linux.
GUARD_FLOOR_GB = max(2, int(os.environ.get("PNVR_FLOOR_GB", "10")))   # máy ít bộ nhớ: đặt nhỏ hơn trong /etc/phonenvr.env
guard_st = {"wait": False, "lost": 0, "low": False}


def guard_levels(s=None):
    """(mức lý tưởng, mức bắt đầu xoá cả file chưa lên Drive), luôn trên sàn GUARD_FLOOR_GB."""
    s = s or settings()
    soft = max(float(s.get("min_free_gb") or 15), GUARD_FLOOR_GB + 1)
    buf = max(0.0, float(s.get("guard_buffer_gb") or 0))
    return soft, max(soft - buf, GUARD_FLOOR_GB + 1)


def guard_pending(cam, p, byid):
    """File camera cần có trên Drive (trong N ngày giữ) mà chưa tải lên – kể cả khi Drive đang mất kết nối."""
    c = byid.get(cam)
    if not drive_days_of(c):
        return False
    day = os.path.basename(os.path.dirname(p))
    return day >= drive_window(c) and not drive_has(cam, day, p)


def guard_segs():
    """Đoạn ghi trong bộ nhớ trong, cũ trước, trừ file mới nhất mỗi camera (có thể đang ghi): [(giờ, cam, ngày, đường dẫn)]."""
    segs = []
    for d, cam in internal_days():
        for st, p, _ in segments_on_disk(REC, cam, d):
            segs.append((st, cam, d, p))
    segs.sort()
    newest = {}
    for x in segs:
        newest[x[1]] = x[3]
    return [x for x in segs if newest[x[1]] != x[3]]


def guard_hour(segs, x):
    """Cả giờ cũ nhất của camera đó (trong danh sách segs) tính từ đoạn x."""
    return [y[3] for y in segs if y[1] == x[1] and y[2] == x[2] and y[0] < x[0] + timedelta(hours=1)]


def guard():
    """Giữ bộ nhớ trong ở mức lý tưởng; Drive chưa tải kịp thì dùng vùng đệm; không bao giờ để dưới sàn."""
    soft, force_at = guard_levels()
    free = free_gb(REC)
    if free is None:
        return
    byid = cam_by_id()
    for _ in range(50):
        free = free_gb(REC) or 999
        if free >= soft:
            break
        segs = guard_segs()
        if not segs:
            break
        safe = [x for x in segs if not guard_pending(x[1], x[3], byid)]
        if safe:                                    # còn bản ghi đã có trên Drive: xoá cái cũ nhất
            x = safe[0]
            evict(x[1], x[2], guard_hour(safe, x), f"giữ trống {soft:g} GB", force=True)
            enc_mark_pressure()
            state["guard"] = f"{datetime.now():%d/%m %H:%M} xoá {x[1]}/{x[2]} (đã có trên Drive)"
            continue
        if free >= force_at:                        # chỉ còn file chưa lên Drive: chờ trong vùng đệm
            if not guard_st["wait"]:
                guard_st["wait"] = True
                log(f"bộ nhớ trong còn {free:.1f} GB: chờ Drive tải lên, dùng vùng đệm (xoá ép khi dưới {force_at:g} GB)")
                disk_alert("wait", f"💾 PhoneNVR còn {free:.1f} GB trống, Drive chưa tải lên kịp: đang dùng vùng đệm "
                                   f"(dưới {force_at:g} GB sẽ phải xoá bản ghi cũ nhất chưa lên Drive)")
            state["guard"] = f"{datetime.now():%d/%m %H:%M} chờ Drive tải lên (còn {free:.1f} GB, xoá ép khi dưới {force_at:g} GB)"
            return
        x = segs[0]                                 # hết vùng đệm: xoá ép giờ cũ nhất dù chưa lên Drive
        batch = guard_hour(segs, x)
        guard_st["lost"] += len(batch)
        evict(x[1], x[2], batch, f"hết vùng đệm ({free:.1f} GB < {force_at:g} GB)", force=True)
        enc_mark_pressure()
        state["guard"] = f"{datetime.now():%d/%m %H:%M} hết vùng đệm: xoá {x[1]}/{x[2]} chưa kịp lên Drive"
        disk_alert("lost", f"⚠️ PhoneNVR hết vùng đệm ({free:.1f} GB trống): đã xoá {len(batch)} đoạn {x[1]}/{x[2]} chưa kịp lên Drive")
    free = free_gb(REC) or 999
    if free >= soft and guard_st["wait"]:
        guard_st["wait"] = False
        log(f"bộ nhớ trong về lại {free:.1f} GB trống")
    low = free < GUARD_FLOOR_GB
    if low and not guard_st["low"]:
        log(f"CẢNH BÁO: bộ nhớ trong còn {free:.1f} GB, dưới sàn {GUARD_FLOOR_GB} GB (không còn gì để xoá)")
        disk_alert("low", f"🚨 PhoneNVR chỉ còn {free:.1f} GB trống, dưới mức bắt buộc {GUARD_FLOOR_GB} GB")
    guard_st["low"] = low


def guard_public():
    soft, force_at = guard_levels()
    return {"soft": soft, "force_at": force_at, "floor": GUARD_FLOOR_GB, "wait": guard_st["wait"], "low": guard_st["low"]}


# ---------------- Dự phòng lên Google Drive (rclone) ----------------
# Song song với thẻ nhớ: camera bật drive_days = N > 0 thì MỌI đoạn đã ghi xong (bộ nhớ trong đã làm bản gọn, hoặc trên thẻ)
# của N ngày gần nhất được tải lên Drive, cũ trước; kèm _meta (dữ liệu "có người" + ảnh sự kiện/ảnh dòng thời gian).
# Drive giữ N ngày gần nhất theo ngày ghi rồi xoá hẳn (không qua Thùng rác). Quá drive_max_gb: xoá ngày cũ nhất.
# Xem lại: ngày/đoạn không còn trên PhoneNVR (hoặc thẻ đọc lỗi) phát từ Drive qua `rclone serve http` (chạy khi cần).
# Token Google ở rclone.conf (quyền 600, KHÔNG commit, không in ra). Quyền drive.file: chỉ thấy file do rclone tạo.
RCLONE_CONF = os.path.join(APP, "rclone.conf")
DRIVE_F = os.path.join(APP, "drive_state.json")      # {"up": {"cam/ngày": {tên file: cỡ}}, "dur": {"cam/ngày": {tên: giây}}, "meta": {"cam/ngày": {"m": mtime, "t": lúc tải}}, "n": {"cam/ngày": N}}
DRIVE_REMOTE = "gdrive"
DRIVE_ROOT = "PhoneNVR"    # thư mục mặc định ở gốc "Drive của tôi"; đổi trong Cài đặt (drive_root)
DRIVE_ROOT_BAD = re.compile(r'[\\:*?"<>|\x00-\x1f]')


def drive_root():
    return str(settings().get("drive_root") or DRIVE_ROOT).strip("/") or DRIVE_ROOT


def drive_root_check(v):
    """Tên thư mục trên Drive (có thể lồng: "Camera/PhoneNVR"). Trả tên đã chuẩn hoá, sai thì ValueError."""
    v = re.sub(r"\s*/\s*", "/", str(v or "").strip()).strip("/")
    parts = v.split("/") if v else []
    if not parts or len(v) > 120 or any(x in ("", ".", "..") or DRIVE_ROOT_BAD.search(x) for x in parts):
        raise ValueError("tên thư mục không hợp lệ (không dùng \\ : * ? \" < > |, tối đa 120 ký tự)")
    return v


def drive_rename(old, new):
    """Đổi thư mục trên Drive: chuyển nguyên thư mục cũ sang tên mới (trên máy chủ Google, không tải lại)."""
    if old == new or not drive_ready():
        return None
    if not drive_run.acquire(timeout=5):
        return "PhoneNVR đang tải lên Drive, thử lại sau ít phút"
    try:
        rc, out, err = rclone(["lsf", "--dirs-only", f"{DRIVE_REMOTE}:{new}"], timeout=120)
        if rc == 0 and out.strip():
            return f"Trên Drive đã có thư mục “{new}” do PhoneNVR tạo, chọn tên khác"
        rc, _, err = rclone(["lsf", "--dirs-only", f"{DRIVE_REMOTE}:{old}"], timeout=120)
        if rc != 0:
            return None                      # thư mục cũ chưa có gì: chỉ đổi tên trong cài đặt
        rc, _, err = rclone(["moveto", f"{DRIVE_REMOTE}:{old}", f"{DRIVE_REMOTE}:{new}"], timeout=3600)
        if rc != 0:
            return "Không đổi được thư mục trên Drive: " + (err.splitlines()[-1] if err else str(rc))[-200:]
        rclone(["rmdirs", f"{DRIVE_REMOTE}:{old}"], timeout=600)
        log(f"Drive: đổi thư mục {old} -> {new}")
        drive_st["used_t"] = 0
        return None
    finally:
        drive_run.release()
DRIVE_LEAD = 1            # số ngày cũ nhất mỗi camera được tải trước
DRIVE_SIZE_EVERY = 6 * 3600
DRIVE_EVICT_MAX = 600     # lúc xoá hẳn: tải bù tối đa 10 phút (không giữ khoá lưu trữ quá lâu), còn lại giữ trong máy
DRIVE_PASS_MAX = 50 * 60  # mỗi lượt tải tối đa ~50 phút rồi nhường vòng sau (xét lại xoá/trần)
drive_lock = threading.Lock()
drive_run = threading.Lock()
drive_st = {"busy": "", "err": "", "err_t": "", "used": None, "used_t": 0, "last": "", "lost": 0,
            "cur": None,     # file đang tải: {"file", "bytes", "total", "speed", "eta"}
            "q": None,       # lượt đang chạy: {"files", "bytes", "done_files", "done_bytes", "t0"}
            "sync_t": 0}     # lần đối chiếu state với Drive thật gần nhất (0 = đối chiếu ở lượt tới)
DRIVE_SYNC_EVERY = 6 * 3600
DRIVE_META_EVERY = 1800   # ngày đang ghi: đồng bộ _meta lên Drive tối đa 30 phút/lần
drive_bad = {}            # đường dẫn -> (số lần lỗi, lần cuối): file đọc không được (thẻ hỏng) thì bỏ qua một thời gian
DRIVE_BAD_SKIP = 6 * 3600
DRIVE_MIN_BPS = 150_000   # tải chậm hơn mức này (byte/giây) coi như kẹt (vd. thẻ nhớ đọc lỗi), dừng file đó
DRIVE_STALL = 120         # số byte đã tải đứng yên quá chừng này giây (thẻ nhớ đọc treo) -> dừng file đó ngay


def drive_days_of(c):
    try:
        return max(0, min(30, int((c or {}).get("drive_days") or 0)))
    except (TypeError, ValueError):
        return 0


def drive_ready():
    return os.path.exists(RCLONE_CONF) and bool(shutil.which("rclone"))


def rclone(args, timeout=3600):
    bw = int(settings().get("drive_bw") or 0)
    cmd = ["nice", "-n", "10", "rclone", "--config", RCLONE_CONF, "--drive-use-trash=false", "--retries", "3",
           "--low-level-retries", "10", "--drive-chunk-size", "8M", "--stats", "0"] + (["--bwlimit", f"{bw / 8:.2f}M"] if bw > 0 else []) + args
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or ""), (r.stderr or "").strip()
    except subprocess.TimeoutExpired:
        return -1, "", "quá thời gian chờ"
    except OSError as e:
        return -1, "", str(e)


def drive_dir(cam, day=""):
    return f"{DRIVE_REMOTE}:{drive_root()}/{cam}" + (f"/{day}" if day else "")


def drive_err(msg):
    drive_st["err"] = msg[-300:]
    drive_st["err_t"] = f"{datetime.now():%d/%m %H:%M}"
    log(f"Drive: {msg[-300:]}")


def drive_load():
    st = load(DRIVE_F, None)
    if not isinstance(st, dict):
        st = {}
    for k in ("up", "gone", "dur", "meta", "n", "thin"):
        st.setdefault(k, {})
    return st


def drive_has(cam, day, p):
    try:
        size = os.path.getsize(p)
    except OSError:
        return False
    with drive_lock:
        st = drive_load()
    k, n = f"{cam}/{day}", os.path.basename(p)
    return st["up"].get(k, {}).get(n) == size or n in (st["thin"].get(k) or {}).get("drop", {})   # dọn thưa: cố ý không giữ trên Drive


def drive_mark(cam, day, name, size, dur=None, n=None):
    with drive_lock:
        st = drive_load()
        k = f"{cam}/{day}"
        st["up"].setdefault(k, {})[name] = size
        st["gone"].pop(k, None)
        if dur:
            st["dur"].setdefault(k, {})[name] = round(float(dur), 3)
        if n:
            st["n"][k] = n
        save(DRIVE_F, st)


def local_dur(cam, day, p):
    """Thời lượng đoạn (giây) để ghi kèm khi tải lên Drive (Xem lại từ Drive cần biết)."""
    n = os.path.basename(p)
    if p.startswith(SD_DIR + "/"):
        v = load(os.path.join(SD_DIR, cam, day, "index.json"), {}).get(n)
        if isinstance(v, (int, float)) and v >= DUR_BAD:
            return v
    try:
        v = durations_for(cam, day).get(n) or 0
    except Exception:  # noqa
        v = 0
    return v if v >= DUR_BAD else (probe_dur(p) or 0)


def rclone_progress(args, timeout, cur):
    """Chạy rclone có thống kê JSON mỗi giây -> cập nhật cur (bytes/total/speed/eta). Trả (mã, lỗi)."""
    bw = int(settings().get("drive_bw") or 0)
    cmd = ["nice", "-n", "10", "rclone", "--config", RCLONE_CONF, "--drive-use-trash=false", "--retries", "3",
           "--low-level-retries", "10", "--drive-chunk-size", "8M", "--stats", "1s", "--stats-log-level", "NOTICE",
           "--use-json-log"] + (["--bwlimit", f"{bw / 8:.2f}M"] if bw > 0 else []) + args
    errs = []
    try:
        pr = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    except OSError as e:
        return -1, str(e)

    def rd():
        for line in pr.stderr:
            line = line.strip()
            try:
                j = json.loads(line)
            except ValueError:
                if line:
                    errs.append(line)
                continue
            stt = j.get("stats") if isinstance(j, dict) else None
            if isinstance(stt, dict):
                cur.update(bytes=int(stt.get("bytes") or 0), total=int(stt.get("totalBytes") or cur.get("total") or 0),
                           speed=float(stt.get("speed") or 0), eta=stt.get("eta"))
            elif isinstance(j, dict) and j.get("level") in ("error", "critical", "fatal"):
                errs.append(str(j.get("msg") or "").strip())
    th = threading.Thread(target=rd, daemon=True); th.start()
    t0 = mv = time.time(); last = -1
    while True:
        try:
            rc = pr.wait(2)
            break
        except subprocess.TimeoutExpired:
            pass
        now = time.time()
        b = cur.get("bytes") or 0
        if b != last:
            last, mv = b, now
        why = ("quá thời gian chờ (tải quá chậm hoặc đọc file lỗi)" if now - t0 > timeout else
               f"đứng {DRIVE_STALL} giây không tải thêm được byte nào (đọc file treo)"
               if now - mv > DRIVE_STALL and b < (cur.get("total") or 0) else "")
        if why:
            pr.kill()
            try:
                pr.wait(10)               # thẻ đọc treo: tiến trình có thể kẹt trong nhân, không chờ mãi
            except subprocess.TimeoutExpired:
                pass
            th.join(2)
            return -1, why
    th.join(5)
    return rc, (errs[-1] if errs else "")


def drive_upload(cam, day, p):
    """Tải 1 đoạn lên Drive (rclone tự so md5 sau khi tải). Đúng thì ghi nhận."""
    try:
        size = os.path.getsize(p)
    except OSError:
        return False
    n = os.path.basename(p)
    drive_st["busy"] = f"{cam}/{day}/{n}"
    cur = drive_st["cur"] = {"file": f"{cam}/{day}/{n}", "bytes": 0, "total": size, "speed": 0, "eta": None}
    try:
        rc, err = rclone_progress(["copyto", p, f"{drive_dir(cam, day)}/{n}"], max(600, size / DRIVE_MIN_BPS), cur)
    finally:
        drive_st["busy"] = ""; drive_st["cur"] = None
    if rc != 0 or not os.path.exists(p):
        if os.path.exists(p):
            k = drive_bad.get(p, (0, 0))[0] + 1
            sd = p.startswith(SD_DIR + "/")
            if sd and err.startswith("đứng"):
                k = max(k, 2)             # thẻ đọc treo: bỏ qua ngay 6 giờ, không mất thêm 2 phút thử lại
            drive_bad[p] = (k, time.time())
            where = "thẻ nhớ" if sd else "bộ nhớ trong"
            drive_err(f"tải {cam}/{day}/{n} ({where}) lỗi lần {k}: " + ((err.splitlines() or [""])[-1][-200:] if err else str(rc)))
        return False
    drive_bad.pop(p, None)
    drive_mark(cam, day, n, size, local_dur(cam, day, p), drive_days_of(cam_by_id().get(cam)) or None)
    drive_st["last"] = f"{datetime.now():%d/%m %H:%M} {cam}/{day}/{n}"
    return True


def drive_meta(cam, day, now=None):
    """Đồng bộ _meta (json "có người" + ảnh .jpg) của 1 ngày lên Drive khi json đổi; ngày đang ghi tối đa 30 phút/lần."""
    now = now or time.time()
    mj = os.path.join(META, cam, day + ".json")
    try:
        mt = os.path.getmtime(mj)
    except OSError:
        return False
    k = f"{cam}/{day}"
    with drive_lock:
        last = drive_load()["meta"].get(k) or {}
    if last.get("m", 0) >= mt or (day >= date.today().isoformat() and now - last.get("t", 0) < DRIVE_META_EVERY):
        return False
    ok = rclone(["copyto", mj, f"{drive_dir(cam, day)}/_meta/{day}.json"], timeout=600)[0] == 0
    md = os.path.join(META, cam, day)
    if ok and os.path.isdir(md):
        ok = rclone(["copy", md, f"{drive_dir(cam, day)}/_meta", "--include", "*.jpg"], timeout=1800)[0] == 0
    if ok:
        with drive_lock:
            st = drive_load(); st["meta"][k] = {"m": mt, "t": now}; save(DRIVE_F, st)
    return ok


def local_files(cam, day):
    """Các đoạn của 1 ngày đang có trên PhoneNVR (bộ nhớ trong + thẻ)."""
    out = [(st, p) for st, p, _ in segments_on_disk(REC, cam, day)]
    if sd_mounted():
        try:
            out += [(st, p) for st, p, _ in segments_on_disk(SD_DIR, cam, day)]
        except OSError:
            pass                          # thẻ đọc lỗi: vẫn tải phần trong bộ nhớ trong
    return sorted(out)


def local_days():
    """{cam: [ngày…]} còn ít nhất 1 đoạn trên PhoneNVR."""
    res = {}
    for root in [REC] + ([SD_DIR] if sd_mounted() else []):
        try:
            cams_ = os.listdir(root)
        except OSError:                   # không có / thẻ đọc lỗi ("Input/output error"): bỏ qua nơi này
            continue
        for cam in cams_:
            cd = os.path.join(root, cam)
            try:
                ds = os.listdir(cd) if os.path.isdir(cd) else []
            except OSError:
                continue
            for d in ds:
                try:
                    if DAY_RE.match(d) and segments_on_disk(root, cam, d):
                        res.setdefault(cam, set()).add(d)
                except OSError:
                    continue
    return {k: sorted(v) for k, v in res.items()}


def drive_purge(key):
    cam, day = key.split("/", 1)
    rc, _, err = rclone(["purge", drive_dir(cam, day)], timeout=1800)
    if rc != 0 and "not found" not in err.lower():
        drive_err(f"xoá {key} trên Drive lỗi: {err or rc}")
        return False
    with drive_lock:
        st = drive_load()
        for f in ("up", "gone", "dur", "meta", "n", "thin"):
            st[f].pop(key, None)
        save(DRIVE_F, st)
    drive_st["used_t"] = 0
    return True


def drive_window(c, today=None, n=None):
    """Ngày cũ nhất còn giữ trên Drive (chuỗi YYYY-MM-DD) cho camera giữ N ngày gần nhất."""
    n = n or drive_days_of(c)
    return ((today or date.today()) - timedelta(days=max(1, n) - 1)).isoformat()


def drive_housekeep(byid, present=None, today=None):
    """Drive giữ N ngày gần nhất (theo ngày ghi) mỗi camera; quá trần thì xoá ngày cũ nhất."""
    today = today or date.today()
    with drive_lock:
        st = drive_load()
    for key in sorted(set(st["up"]) | set(st["meta"])):
        cam, day = key.split("/", 1)
        n = drive_days_of(byid.get(cam)) or int(st["n"].get(key) or 0)
        if n and day < drive_window(None, today, n) and drive_purge(key):
            log(f"Drive: xoá {key} (giữ {n} ngày gần nhất)")
    if time.time() - drive_st["used_t"] > DRIVE_SIZE_EVERY:
        rc, out, err = rclone(["size", "--json", f"{DRIVE_REMOTE}:{drive_root()}"], timeout=600)
        if rc == 0:
            try:
                drive_st["used"] = int(json.loads(out).get("bytes") or 0); drive_st["used_t"] = time.time()
            except ValueError:
                pass
        elif "not found" in err.lower():
            drive_st["used"] = 0; drive_st["used_t"] = time.time()
    maxb = float(settings().get("drive_max_gb") or 300) * 1e9
    while drive_st["used"] is not None and drive_st["used"] > maxb:
        with drive_lock:
            st = drive_load()
            olds = sorted(set(st["up"]) | set(st["meta"]), key=lambda k: (k.split("/", 1)[1], k))
        if not olds:
            break
        key = olds[0]
        if not drive_purge(key):
            break
        log(f"Drive: vượt {maxb / 1e9:.0f} GB, xoá ngày cũ nhất {key}")
        rc, out, _ = rclone(["size", "--json", f"{DRIVE_REMOTE}:{drive_root()}"], timeout=600)
        try:
            drive_st["used"] = int(json.loads(out).get("bytes") or 0) if rc == 0 else None
        except ValueError:
            drive_st["used"] = None
        drive_st["used_t"] = time.time()


def drive_queue(byid, present, now=None):
    """Đoạn cần tải: mọi đoạn ĐÃ GHI XONG của N ngày gần nhất (camera bật Drive). Bộ nhớ trong trước (đọc nhanh, đầy thì bị
    xoá hẳn khi thẻ không nhận), rồi thẻ nhớ; trong mỗi nơi cũ trước."""
    now = now or time.time()
    q = []
    for cam, ds in present.items():
        c = byid.get(cam)
        if not drive_days_of(c):
            continue
        lo = drive_window(c)
        for day in [d for d in ds if d >= lo]:
            idx = load(os.path.join(REC, cam, day, "index.json"), {})
            for st, p in local_files(cam, day):
                n = os.path.basename(p)
                try:
                    age = now - os.path.getmtime(p)
                except OSError:
                    continue
                # bộ nhớ trong: chờ làm bản gọn (nhỏ hơn) – trừ khi worker chưa quét quá lâu
                if age < SLIM_MIN_AGE or (p.startswith(REC + "/") and n not in idx and age < (SLIM_UNSCANNED_H + 1) * 3600):
                    continue
                b = drive_bad.get(p)
                if b and b[0] >= 2 and now - b[1] < DRIVE_BAD_SKIP:
                    continue                      # lỗi 2 lần (thường là thẻ đọc hỏng): để sau
                if not drive_has(cam, day, p):
                    q.append((st, cam, day, p))
    return sorted(q, key=lambda x: (x[3].startswith(SD_DIR + "/"), x))


def drive_pass():
    if not drive_ready() or not drive_run.acquire(blocking=False):
        return 0
    try:
        byid = cam_by_id()
        if not any(drive_days_of(c) for c in byid.values()):
            return 0
        if time.time() - drive_st["sync_t"] > DRIVE_SYNC_EVERY and drive_reconcile() is not None:
            drive_st["sync_t"] = time.time()
        present = local_days()
        drive_thin(byid, present)         # ngày cũ: chỉ giữ đoạn có người (khối "Drive giữ lâu hơn")
        drive_housekeep(byid, present)
        t0, n, fails = time.time(), 0, 0
        q = drive_queue(byid, present)
        sizes = {}
        for _, _, _, p in q:
            try:
                sizes[p] = os.path.getsize(p)
            except OSError:
                sizes[p] = 0
        prog = drive_st["q"] = {"files": len(q), "bytes": sum(sizes.values()), "done_files": 0, "done_bytes": 0, "t0": t0}
        for _, cam, day, p in q:
            if time.time() - t0 > DRIVE_PASS_MAX:
                break
            if drive_upload(cam, day, p):
                n += 1; fails = 0
                prog["done_files"] += 1; prog["done_bytes"] += sizes.get(p, 0)
            else:
                fails += 1
                if fails >= 3 or not p.startswith(SD_DIR + "/"):
                    break                 # lỗi mạng/Drive: để vòng sau; file thẻ lỗi lẻ tẻ: bỏ qua, tải file khác
        drive_st["q"] = None
        for cam, ds in sorted(present.items()):
            c = byid.get(cam)
            if drive_days_of(c):
                for day in ds:
                    if day >= drive_window(c) and f"{cam}/{day}" in drive_load()["up"]:
                        drive_meta(cam, day)
        if n:
            log(f"Drive: tải lên {n} đoạn")
            drive_st["err"] = ""
        return n
    finally:
        drive_run.release()


def drive_progress():
    return {"busy": drive_st["busy"], "cur": drive_st["cur"], "q": drive_st["q"], "last": drive_st["last"],
            "err": drive_st["err"], "err_t": drive_st["err_t"], "used": drive_st["used"]}


# ----- Xem lại từ Drive -----
DRIVE_SERVE_PORT = 53691
DRIVE_SERVE_IDLE = 900
drive_srv = {"p": None, "t": 0, "root": None}
drive_srv_lock = threading.Lock()
DRIVE_META_C = {}         # "cam/ngày" -> (lúc lấy, dict) _meta json tải từ Drive


def drive_serve():
    """Bật `rclone serve http` (chỉ đọc, 127.0.0.1) khi cần xem từ Drive; trả True nếu sẵn sàng."""
    if not drive_ready():
        return False
    with drive_srv_lock:
        drive_srv["t"] = time.time()
        p = drive_srv["p"]
        if p and p.poll() is None and drive_srv["root"] == drive_root():
            return True
        if p and p.poll() is None:
            p.kill(); p.wait(5)
        try:
            p = subprocess.Popen(["rclone", "--config", RCLONE_CONF, "serve", "http", f"{DRIVE_REMOTE}:{drive_root()}",
                                  "--addr", f"127.0.0.1:{DRIVE_SERVE_PORT}", "--read-only", "--dir-cache-time", "1m"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return False
        drive_srv.update(p=p, root=drive_root())
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", DRIVE_SERVE_PORT), 0.3).close()
                break
            except OSError:
                if p.poll() is not None:
                    return False
                time.sleep(0.1)
        else:
            return False

        def idle():
            while drive_srv["p"] is p and p.poll() is None:
                time.sleep(60)
                if time.time() - drive_srv["t"] > DRIVE_SERVE_IDLE:
                    with drive_srv_lock:
                        if drive_srv["p"] is p:
                            p.kill(); drive_srv["p"] = None
        threading.Thread(target=idle, daemon=True).start()
        return True


def drive_open(path, rng=None):
    """GET tới rclone serve http: trả (resp, conn) hoặc None. path = "<cam>/<ngày>/<file>"."""
    import http.client
    if not drive_serve():
        return None
    c = http.client.HTTPConnection("127.0.0.1", DRIVE_SERVE_PORT, timeout=60)
    try:
        c.request("GET", "/" + urllib.parse.quote(path), headers={"Range": rng} if rng else {})
        r = c.getresponse()
    except OSError:
        c.close()
        return None
    drive_srv["t"] = time.time()
    return r, c


def drive_meta_get(cam, day):
    """_meta json của ngày đã rời PhoneNVR (tải từ Drive, giữ 10 phút)."""
    k = f"{cam}/{day}"
    h = DRIVE_META_C.get(k)
    if h and time.time() - h[0] < 600:
        return h[1]
    v = {}
    o = drive_open(f"{cam}/{day}/_meta/{day}.json")
    if o:
        r, c = o
        try:
            if r.status == 200:
                v = json.loads(r.read() or b"{}")
        except ValueError:
            v = {}
        finally:
            c.close()
    DRIVE_META_C[k] = (time.time(), v if isinstance(v, dict) else {})
    return DRIVE_META_C[k][1]


def drive_thumb(cam, day, name):
    """Ảnh dòng thời gian/ảnh sự kiện của ngày đã rời PhoneNVR: lấy trong _meta trên Drive."""
    st = drive_load() if drive_ready() else None
    if not st or not any(f"{cam}/{day}" in st[k] for k in ("meta", "up")):
        return None
    o = drive_open(f"{cam}/{day}/_meta/{name}")
    if not o:
        return None
    r, c = o
    try:
        return r.read() if r.status == 200 else None
    finally:
        c.close()


def drive_day_files(cam, day):
    """{tên: (cỡ, thời lượng)} các đoạn của ngày đã lên Drive (theo drive_state, không phải gọi Drive)."""
    with drive_lock:
        st = drive_load()
    k = f"{cam}/{day}"
    durs = st["dur"].get(k, {})
    return {n: (sz, durs.get(n, 0)) for n, sz in st["up"].get(k, {}).items() if SEG_RE.match(n)}


def drive_days(cam):
    with drive_lock:
        st = drive_load()
    return sorted({k.split("/", 1)[1] for k, v in st["up"].items() if k.split("/", 1)[0] == cam and any(SEG_RE.match(n) for n in v)})


def drive_reconcile():
    """Đối chiếu danh sách đã tải với Drive thật. Quyền drive.file: mã ứng dụng chỉ thấy file chính nó tạo,
    nên đổi mã (vd. sang mã riêng) thì bản do mã cũ tải lên không đọc được nữa -> bỏ khỏi state để tải lại;
    file có trên Drive mà state không biết (state mất) thì thêm vào. Trả (bỏ, thêm) hoặc None nếu không liệt kê được."""
    rc, out, err = rclone(["lsf", "-R", "--files-only", "--format", "ps", f"{DRIVE_REMOTE}:{drive_root()}"], timeout=600)
    if rc != 0 and "not found" not in err:
        return None
    real, rmeta = {}, set()
    for ln in out.splitlines():
        path, _, size = ln.rpartition(";")
        parts = path.split("/")
        if len(parts) == 3 and parts[2].endswith(".mp4") and size.isdigit():
            real.setdefault(f"{parts[0]}/{parts[1]}", {})[parts[2]] = int(size)
        elif len(parts) == 4 and parts[2] == "_meta" and parts[3] == parts[1] + ".json":
            rmeta.add(f"{parts[0]}/{parts[1]}")
    drop = add = 0
    with drive_lock:
        st = drive_load()
        for key in list(st["up"]):
            have = real.get(key, {})
            for n, sz in list(st["up"][key].items()):
                if have.get(n) != sz:
                    del st["up"][key][n]; st["dur"].get(key, {}).pop(n, None); drop += 1
            if not st["up"][key]:
                for k in ("up", "dur", "n"):
                    st[k].pop(key, None)
        for key, files in real.items():
            for n, sz in files.items():
                if n not in st["up"].get(key, {}):
                    st["up"].setdefault(key, {})[n] = sz; add += 1
        for key in list(st["meta"]):          # _meta: theo Drive thật (không thấy thì đồng bộ lại ở lượt sau)
            if key not in rmeta:
                st["meta"].pop(key)
        for key in rmeta:
            st["meta"].setdefault(key, {"m": 0, "t": 0})
        save(DRIVE_F, st)
    if drop or add:
        log(f"Drive: đối chiếu với Drive: bỏ {drop} đoạn không còn đọc được (vd. do mã ứng dụng cũ tải), thêm {add} đoạn")
    return drop, add


def drive_orphans(proc="/proc"):
    """rclone (tải lên / serve) còn sót từ lần chạy trước (cha đã chết -> PPid 1) dùng rclone.conf này: dừng theo PID."""
    out = []
    for d in os.listdir(proc):
        if not d.isdigit():
            continue
        try:
            cmd = open(f"{proc}/{d}/cmdline", "rb").read().split(b"\0")
            ppid = next((ln.split()[1] for ln in open(f"{proc}/{d}/status").read().splitlines() if ln.startswith("PPid:")), "")
        except (OSError, IndexError):
            continue
        if ppid == "1" and cmd and os.path.basename(cmd[0].decode(errors="ignore")) == "rclone" and RCLONE_CONF.encode() in cmd:
            try:
                os.kill(int(d), 15); out.append(int(d))   # SIGTERM
            except OSError:
                pass
    if out:
        log(f"Drive: dừng rclone còn sót từ lần chạy trước: PID {', '.join(map(str, out))}")
    return out


def drive_loop():
    drive_orphans()
    while True:
        try:
            drive_pass()
        except Exception as e:  # noqa
            drive_err(f"lỗi: {e}")
        time.sleep(300)


def drive_missing(cam, files):
    """Trong các file sắp xoá hẳn, những file của camera bật Drive mà chưa có trên Drive."""
    c = cam_by_id().get(cam)
    if not drive_days_of(c) or not drive_ready():
        return []
    out, lo = [], drive_window(c)
    for p in files:
        day = os.path.basename(os.path.dirname(p))
        if day >= lo and not drive_has(cam, day, p):   # ngoài N ngày gần nhất thì Drive cũng không giữ
            out.append(p)
    return out


def drive_public():
    with drive_lock:
        st = drive_load()
    return {"rclone": bool(shutil.which("rclone")), "conf": os.path.exists(RCLONE_CONF), "used": drive_st["used"], "root": drive_root(), "own_client": bool(drive_client()[0]),
            "days": len(st["up"]), "gone": len(st["gone"]), "busy": drive_st["busy"], "last": drive_st["last"],
            "err": drive_st["err"], "err_t": drive_st["err_t"], "lost": drive_st["lost"],
            "bad": sum(1 for k, t in drive_bad.values() if k >= 2),
            "cur": drive_st["cur"], "q": drive_st["q"],
            "cams": sum(1 for c in cams() if drive_days_of(c)), "thin": thin_public(st)}


# ----- Drive giữ lâu hơn: ngày cũ chỉ giữ đoạn có người ("dọn thưa") -----
# Camera có drive_full_days = F > 0 (và F < drive_days = N): F ngày gần nhất Drive giữ đủ mọi đoạn; các ngày cũ hơn (vẫn trong
# N ngày) chỉ giữ đoạn 15 phút CÓ NGƯỜI theo kết quả quét của worker, cộng đoạn liền trước/sau khi người xuất hiện sát đầu/cuối
# đoạn (drive_pad, mặc định bật) để xem được lúc người đến và đi. Đoạn chưa quét / quét lỗi thì GIỮ. _meta (json, ảnh) giữ nguyên.
# Xoá hẳn (rclone --drive-use-trash=false như drive_purge). Chạy trong drive_pass (đang giữ khoá drive_run: không chồng với tải
# lên), tối đa THIN_PASS_MAX ngày mỗi lượt. F = 0 / trống: giữ đầy đủ như trước. Trần drive_max_gb vẫn áp dụng như cũ.
# drive_state.json: "thin": {"cam/ngày": {"drop": {tên: cỡ}, "keep": M, "wait": K, "sig": "...", "t": lúc xét}}
#   drop = đoạn cố ý không giữ trên Drive: drive_has coi như xong (không tải lên / tải lại; bảo vệ ổ được xoá bản trong máy).
THIN_EDGE_S = 60          # người xuất hiện trong 60 giây đầu/cuối đoạn -> giữ thêm đoạn liền trước/sau
THIN_GAP_S = 20 * 60      # hai đoạn coi là liền nhau khi bắt đầu cách nhau không quá 20 phút
THIN_PASS_MAX = 8         # mỗi lượt Drive xét tối đa 8 (camera, ngày) cần đọc/xoá
THIN_TIME_MAX = 10 * 60   # và tối đa 10 phút, còn lại để lượt sau (nhường tải lên)
THIN_EST_DAYS = 3         # ước lượng tỉ lệ giữ theo kết quả quét của 3 ngày gần nhất đã xong
_thin_pub = {"t": 0, "v": None}


def drive_full_of(c):
    """Số ngày gần nhất giữ ĐẦY ĐỦ trên Drive (0 = luôn đầy đủ, không dọn thưa)."""
    try:
        return max(0, min(30, int((c or {}).get("drive_full_days") or 0)))
    except (TypeError, ValueError):
        return 0


def drive_pad_of(c):
    return (c or {}).get("drive_pad", True) is not False


def thin_on(c):
    f = drive_full_of(c)
    return bool(f) and f < drive_days_of(c)


def thin_from(c, today=None):
    """Ngày cũ nhất còn giữ đầy đủ; ngày trước nó (trong N ngày) chỉ giữ đoạn có người."""
    return ((today or date.today()) - timedelta(days=drive_full_of(c) - 1)).isoformat()


def thin_scanned(v):
    """Worker đã quét xong đoạn này và đọc được hình (không lỗi)."""
    return isinstance(v, dict) and not v.get("error") and isinstance(v.get("people"), list) and (v.get("frames") or 0) > 0


def thin_plan(names, meta, pad=True, durs=None):
    """Chia các đoạn của 1 ngày: (giữ, bỏ, chưa quét). meta = {tên: kết quả quét}; durs = {tên: giây} (thiếu thì 900)."""
    durs = durs or {}
    names = sorted(n for n in names if SEG_RE.match(n))
    secs = []
    for n in names:
        h, mi, sc, _ = SEG_RE.match(n).groups()
        secs.append(int(h) * 3600 + int(mi) * 60 + int(sc))
    keep, wait = set(), set()
    for i, n in enumerate(names):
        v = (meta or {}).get(n)
        if not thin_scanned(v):
            wait.add(n)
            continue
        ppl = [x for x in v["people"] if isinstance(x, (list, tuple)) and len(x) >= 2]
        if not ppl:
            continue
        keep.add(n)
        if not pad:
            continue
        dur = float(durs.get(n) or 900)
        if min(x[0] for x in ppl) < THIN_EDGE_S and i > 0 and secs[i] - secs[i - 1] <= THIN_GAP_S:
            keep.add(names[i - 1])
        if max(x[1] for x in ppl) > dur - THIN_EDGE_S and i + 1 < len(names) and secs[i + 1] - secs[i] <= THIN_GAP_S:
            keep.add(names[i + 1])
    return keep, set(names) - keep - wait, wait - keep


def thin_meta(cam, day, need):
    """Kết quả quét của ngày: bản trong máy nếu đủ; thiếu thì lấy _meta trên Drive (bản lúc ngày còn trên PhoneNVR) rồi đè bản
    trong máy lên. None = không đọc được Drive (để lượt sau)."""
    loc = load(os.path.join(META, cam, day + ".json"), {})
    loc = loc if isinstance(loc, dict) else {}
    if all(n in loc for n in need):
        return loc
    rc, out, err = rclone(["cat", f"{drive_dir(cam, day)}/_meta/{day}.json"], timeout=300)
    if rc != 0:
        if "not found" in (err or "").lower() or "doesn't exist" in (err or "").lower():
            return loc                       # Drive chưa có _meta: đoạn thiếu kết quả coi như chưa quét (giữ)
        return None
    try:
        dm = json.loads(out or "{}")
    except ValueError:
        dm = {}
    return (dm if isinstance(dm, dict) else {}) | loc


def drive_thin_day(cam, day, c, present=(), st=None):
    """Dọn thưa 1 ngày. Trả None nếu không có gì mới để xét (không gọi Drive), số đoạn đã bỏ, hoặc False nếu lỗi.
    st: drive_state đã đọc sẵn (chỉ để xét; ghi thì đọc lại mới)."""
    key = f"{cam}/{day}"
    if st is None:
        with drive_lock:
            st = drive_load()
    up = {n: sz for n, sz in st["up"].get(key, {}).items() if SEG_RE.match(n)}
    th = st["thin"].get(key) or {}
    drop0 = th.get("drop") or {}
    local, onlocal = {}, set()
    if day in present:
        for _, p in local_files(cam, day):
            n = os.path.basename(p)
            onlocal.add(n)
            if n not in up and n not in drop0:
                try:
                    local[n] = os.path.getsize(p)
                except OSError:
                    pass
    names = set(up) | set(drop0) | set(local)
    if not names:
        return None
    try:
        lmt = os.path.getmtime(os.path.join(META, cam, day + ".json"))
    except OSError:
        lmt = 0
    pad = drive_pad_of(c)
    mm = (st["meta"].get(key) or {}).get("m", 0)
    sigf = lambda nup: f"{len(names)}:{max(names)}:{nup}:{mm}:{lmt}:{int(pad)}"   # đổi = có gì mới để xét
    if th.get("sig") == sigf(len(up)):
        return None
    meta = thin_meta(cam, day, set(up) - onlocal)      # đoạn còn trong máy: kết quả quét trong máy là bản mới nhất
    if meta is None:
        return False
    keep, drop, wait = thin_plan(names, meta, pad, st["dur"].get(key))
    gone = sorted(n for n in drop if n in up)                 # đang trên Drive: xoá hẳn
    skip = sorted(n for n in drop if n in local)              # chỉ còn trong máy, chưa tải: khỏi tải lên
    if gone or skip:
        with drive_lock:                                      # ghi nhận TRƯỚC: xoá lỗi giữa chừng cũng không tải lại
            s2 = drive_load()
            s2["thin"].setdefault(key, {}).setdefault("drop", {}).update({n: up.get(n) or local.get(n) or 0 for n in gone + skip})
            save(DRIVE_F, s2)
    if gone:
        import tempfile
        fd, lst = tempfile.mkstemp(prefix="cctv-thin-", suffix=".txt")
        try:
            with os.fdopen(fd, "w") as f:
                f.write("\n".join(gone) + "\n")
            # chỉ xoá đúng các file liệt kê, ngay trong thư mục ngày (không đụng _meta)
            rc, _, err = rclone(["delete", drive_dir(cam, day), "--files-from-raw", lst, "--max-depth", "1"], timeout=1800)
        finally:
            try:
                os.remove(lst)
            except OSError:
                pass
        if rc != 0:
            drive_err(f"dọn thưa {key}: xoá trên Drive lỗi: " + ((err or "").splitlines() or [str(rc)])[-1][-200:])
            drive_st["sync_t"] = 0                            # lượt sau đối chiếu với Drive thật rồi xét lại
            return False
    freed = sum(up[n] for n in gone)
    with drive_lock:
        s2 = drive_load()
        for n in gone:
            s2["up"].get(key, {}).pop(n, None)
            s2["dur"].get(key, {}).pop(n, None)
        t = s2["thin"].setdefault(key, {})
        t.update(sig=sigf(len(up) - len(gone)), keep=len(keep), wait=len(wait), t=int(time.time()))
        t.setdefault("drop", {})
        save(DRIVE_F, s2)
    if freed and drive_st["used"] is not None:
        drive_st["used"] = max(0, drive_st["used"] - freed)
    if gone or skip:
        log(f"Drive: dọn thưa {key}: xoá {len(gone)} đoạn không có người, giữ {len(keep)}"
            + (f" (bớt {freed / 1e9:.1f} GB)" if freed >= 5e7 else "") + (f", {len(skip)} đoạn trong máy khỏi tải lên" if skip else "")
            + (f", {len(wait)} đoạn chưa quét (giữ)" if wait else ""))
    _thin_pub["t"] = 0
    return len(gone) + len(skip)


def drive_thin(byid, present=None, today=None):
    """Dọn thưa các ngày cũ hơn F ngày (trong N ngày giữ) của camera bật drive_full_days. Nhẹ: ngày không đổi gì thì bỏ qua."""
    try:
        today = today or date.today()
        present = present or {}
        with drive_lock:
            st = drive_load()
        keys = set(st["up"]) | {f"{cam}/{d}" for cam, ds in present.items() for d in ds}
        t0, n = time.time(), 0
        for key in sorted(keys, key=lambda k: (k.split("/", 1)[1], k)):
            cam, day = key.split("/", 1)
            c = byid.get(cam)
            if not thin_on(c) or not DAY_RE.match(day) or day >= thin_from(c, today) or day < drive_window(c, today):
                continue
            if n >= THIN_PASS_MAX or time.time() - t0 > THIN_TIME_MAX:
                break
            if drive_thin_day(cam, day, c, present.get(cam, ()), st) is not None:
                n += 1
        return n
    except Exception as e:  # noqa
        drive_err(f"dọn thưa lỗi: {e}")
        return 0


def thin_public(st=None):
    """Cho trang Cài đặt: đã bỏ bao nhiêu, và ước lượng mỗi camera bật Drive (dung lượng 1 ngày đầy đủ, tỉ lệ đoạn phải giữ)."""
    now = time.time()
    if _thin_pub["v"] is not None and now - _thin_pub["t"] < 600:
        return _thin_pub["v"]
    if st is None:
        with drive_lock:
            st = drive_load()
    today = date.today().isoformat()
    drops = [sz for v in st["thin"].values() for sz in (v.get("drop") or {}).values()]
    out = {"saved": sum(x or 0 for x in drops), "drop": len(drops), "cams": []}
    for c in cams():
        n = drive_days_of(c)
        if not n:
            continue
        cid = c["id"]
        full = sorted((k.split("/", 1)[1], sum(v.values())) for k, v in st["up"].items()
                      if k.split("/", 1)[0] == cid and k.split("/", 1)[1] < today and not (st["thin"].get(k) or {}).get("drop"))
        sizes = [b for _, b in full[-THIN_EST_DAYS:] if b]
        kept = seen = 0
        try:
            days_ = sorted(f[:-5] for f in os.listdir(os.path.join(META, cid)) if DAY_RE.match(f[:-5]) and f.endswith(".json") and f[:-5] < today)
        except OSError:
            days_ = []
        for d in days_[-THIN_EST_DAYS:]:
            mj = load(os.path.join(META, cid, d + ".json"), {})
            if not isinstance(mj, dict):
                continue
            k, dr, _ = thin_plan(mj.keys(), mj, drive_pad_of(c))
            kept += len(k); seen += len(k) + len(dr)
        out["cams"].append({"id": cid, "name": c.get("name", cid), "days": n, "full": drive_full_of(c), "on": thin_on(c),
                            "day_b": int(sum(sizes) / len(sizes)) if sizes else None, "keep": round(kept / seen, 3) if seen else None})
    _thin_pub.update(t=now, v=out)
    return out


CLIENT_ID_RE = re.compile(r"^[\w.-]{10,120}\.apps\.googleusercontent\.com$")


def drive_client(d=None):
    """Mã ứng dụng Google riêng (client_id/secret) – mã chung của rclone hay bị Google chặn lượt (403 rateLimitExceeded).
    Lấy từ d (người dùng nhập), không có thì giữ cái đang dùng trong rclone.conf. Trả (id, secret) hoặc ("", ""); sai -> ValueError."""
    d = d or {}
    cid, sec = str(d.get("client_id") or "").strip(), str(d.get("client_secret") or "").strip()
    if cid or sec:
        if not CLIENT_ID_RE.match(cid):
            raise ValueError("Client ID phải có dạng …apps.googleusercontent.com")
        if not sec or len(sec) > 100 or re.search(r"\s", sec):
            raise ValueError("Thiếu hoặc sai Client secret")
        return cid, sec
    try:
        conf = open(RCLONE_CONF).read()
    except OSError:
        return "", ""
    a = re.search(r"^client_id = (.+)$", conf, re.M); b = re.search(r"^client_secret = (.+)$", conf, re.M)
    return (a.group(1).strip(), b.group(1).strip()) if a and b else ("", "")


def drive_auth_arg(cid="", sec=""):
    """Tham số cấu hình cho `rclone authorize drive`: base64 URL không "=" (rclone đòi đúng kiểu này)."""
    cfg = {"scope": "drive.file"} | ({"client_id": cid, "client_secret": sec} if cid else {})
    return base64.urlsafe_b64encode(json.dumps(cfg, separators=(",", ":")).encode()).decode().rstrip("=")


def drive_token_parse(raw):
    """Token từ những gì `rclone authorize` in ra: chuỗi base64 giữa "--->" và "<---End paste" (rclone gọi kèm cấu hình,
    giải mã ra {"token": "{…access_token…}"}) hoặc JSON {"access_token": …} (kiểu cũ). Trả dict hoặc None."""
    raw = str(raw or "")
    m = re.search(r"--->(.*?)<---", raw, re.S)
    seg = (m.group(1) if m else raw).strip()

    def ok(t):
        return isinstance(t, dict) and t.get("access_token") and t.get("refresh_token")
    for j in re.findall(r"\{[^{}]*\"access_token\"[^{}]*\}", seg):
        try:
            t = json.loads(j)
        except ValueError:
            continue
        if ok(t):
            return t
    for b in sorted(re.findall(r"[A-Za-z0-9_\-+/]{40,}={0,2}", seg), key=len, reverse=True):
        try:
            v = json.loads(base64.urlsafe_b64decode(b.replace("+", "-").replace("/", "_").rstrip("=") + "=" * (-len(b.rstrip("=")) % 4)))
            t = json.loads(v["token"]) if isinstance(v, dict) and isinstance(v.get("token"), str) else v
        except (ValueError, KeyError, TypeError):
            continue
        if ok(t):
            return t
    return None


def drive_connect(d):
    """Lưu token Google (đoạn JSON mà lệnh `rclone authorize` in ra) vào rclone.conf rồi thử kết nối."""
    if not shutil.which("rclone"):
        return {"error": "PhoneNVR chưa cài rclone"}, 400
    try:
        cid, sec = drive_client(d)
    except ValueError as e:
        return {"error": str(e)}, 400
    tok = drive_token_parse(d.get("token"))
    if not tok:
        return {"error": "Mã không đúng: dán nguyên đoạn mà lệnh rclone authorize in ra (giữa ---> và <---End paste)"}, 400
    old = None
    if os.path.exists(RCLONE_CONF):
        old = open(RCLONE_CONF).read()
    body = (f"[{DRIVE_REMOTE}]\ntype = drive\nscope = drive.file\n" + (f"client_id = {cid}\nclient_secret = {sec}\n" if cid else "")
            + f"token = {json.dumps(tok, separators=(',', ':'))}\n")
    fd = os.open(RCLONE_CONF + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(body)
    os.replace(RCLONE_CONF + ".tmp", RCLONE_CONF)
    rc, _, err = rclone(["mkdir", f"{DRIVE_REMOTE}:{drive_root()}"], timeout=60)
    if rc != 0:
        if old is None:
            os.remove(RCLONE_CONF)
        else:
            fd = os.open(RCLONE_CONF, os.O_WRONLY | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(old)
        return {"error": "Không kết nối được Google Drive: " + (err.splitlines()[-1] if err else str(rc))[-200:]}, 400
    drive_st["err"] = ""; drive_st["used_t"] = 0; drive_st["sync_t"] = 0   # mã ứng dụng có thể khác: đối chiếu lại
    log("Drive: đã kết nối")
    threading.Thread(target=drive_pass, daemon=True).start()
    return {"ok": True, "drive": drive_public()}, 200


DRIVE_AUTH_ARG0 = DRIVE_AUTH_ARG = "eyJzY29wZSI6ImRyaXZlLmZpbGUifQ"    # base64 {"scope":"drive.file"}; test đổi được
DRIVE_AUTH_PORT = 53682
DRIVE_AUTH_WAIT = 90      # giây chờ rclone đổi mã lấy token (PhoneNVR tải cao có thể chậm)
drive_auth = {"s": None}  # phiên đang mở: {"p", "out", "res", "done"(Event), "code"(đã gửi mã)}


def _drive_auth_stop():
    ss = drive_auth["s"]
    drive_auth["s"] = None
    p = ss and ss["p"]
    if p and p.poll() is None:
        try:
            p.kill(); p.wait(5)
        except (OSError, subprocess.SubprocessError):
            pass


def _drive_auth_result(ss):
    """rclone authorize kết thúc: có token thì lưu + kết nối NGAY (kể cả khi trang đã thôi chờ). Log không chứa token."""
    text = "".join(ss["out"])
    tok = drive_token_parse(text)
    if tok:
        ss["res"] = drive_connect({"token": json.dumps(tok), "client_id": ss["cid"], "client_secret": ss["sec"]})
        if ss["res"][1] != 200:
            log("Drive: có token nhưng kết nối lỗi: " + ss["res"][0].get("error", ""))
    elif ss["code"]:
        tail = [x for x in text.splitlines() if "rror" in x or "ailed" in x]
        msg = tail[-1][-200:] if tail else "rclone dừng mà không có token"
        msg = re.sub(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d ", "", msg)
        ss["res"] = ({"error": "Google không cấp mã: " + msg}, 400)
        log("Drive: kết nối lỗi: " + msg)
    ss["done"].set()


def _local_get(path):
    """GET tới rclone authorize trên PhoneNVR (127.0.0.1), KHÔNG theo chuyển hướng: (mã, Location)."""
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", DRIVE_AUTH_PORT, timeout=30)
    try:
        c.request("GET", path)
        r = c.getresponse(); r.read()
        return r.status, r.getheader("Location") or ""
    finally:
        c.close()


def drive_auth_start(d=None):
    """Kết nối không cần máy tính: PhoneNVR chạy `rclone authorize`, trả link trang đăng nhập Google để mở trên điện thoại."""
    if not shutil.which("rclone"):
        return {"error": "PhoneNVR chưa cài rclone"}, 400
    try:
        cid, sec = drive_client(d)
    except ValueError as e:
        return {"error": str(e)}, 400
    _drive_auth_stop()
    arg = DRIVE_AUTH_ARG if DRIVE_AUTH_ARG != DRIVE_AUTH_ARG0 else drive_auth_arg(cid, sec)
    try:
        p = subprocess.Popen(["rclone", "authorize", "drive", arg, "--auth-no-open-browser"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except OSError as e:
        return {"error": f"không chạy được rclone: {e}"}, 500
    ss = {"p": p, "out": [], "res": None, "done": threading.Event(), "code": False, "cid": cid, "sec": sec}
    drive_auth["s"] = ss

    def rd():
        for line in p.stdout:
            ss["out"].append(line)
        p.wait()
        _drive_auth_result(ss)
    threading.Thread(target=rd, daemon=True).start()
    # bỏ dở quá 15 phút thì dừng
    tm = threading.Timer(900, lambda: drive_auth["s"] is ss and _drive_auth_stop()); tm.daemon = True; tm.start()
    path = None
    for _ in range(150):
        m = re.search(r"http://127\.0\.0\.1:%d(/auth\?state=[\w-]+)" % DRIVE_AUTH_PORT, "".join(ss["out"]))
        if m:
            path = m.group(1); break
        if p.poll() is not None:
            break
        time.sleep(0.1)
    if not path:
        _drive_auth_stop()
        return {"error": "rclone không tạo được link đăng nhập: " + "".join(ss["out"])[-200:]}, 500
    try:
        st, loc = _local_get(path)
    except OSError as e:
        _drive_auth_stop()
        return {"error": f"không đọc được link đăng nhập: {e}"}, 500
    if not loc.startswith("https://accounts.google.com/"):
        _drive_auth_stop()
        return {"error": f"link đăng nhập lạ ({st})"}, 500
    return {"ok": True, "url": loc}, 200


def drive_auth_finish(d):
    """Người dùng dán địa chỉ trình duyệt dừng lại sau khi bấm Cho phép (http://127.0.0.1:53682/?state=…&code=…).
    Chỉ lấy state/code/scope rồi gửi tới rclone trên chính PhoneNVR; rclone đổi code lấy token -> lưu như drive_connect."""
    ss = drive_auth["s"]
    if not ss or ss["p"].poll() is not None:
        if ss and ss["res"]:
            return ss["res"]
        return {"error": "Phiên kết nối đã hết hạn, bấm lại “Mở trang Google”"}, 400
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(str(d.get("url") or "").strip()).query)
    if q.get("error"):
        _drive_auth_stop()
        return {"error": "Google báo: " + q["error"][0]}, 400
    if not q.get("code") or not q.get("state"):
        return {"error": "Chưa đúng: dán nguyên địa chỉ bắt đầu bằng http://127.0.0.1:53682/?state=… (có code=…)"}, 400
    qs = urllib.parse.urlencode({k: q[k][0] for k in ("state", "code", "scope") if q.get(k)})
    ss["code"] = True
    try:
        _local_get("/?" + qs)
    except OSError as e:
        _drive_auth_stop()
        return {"error": f"không gửi được mã cho rclone: {e}"}, 500
    if not ss["done"].wait(DRIVE_AUTH_WAIT):
        log("Drive: rclone chưa nhận được token sau %d giây, vẫn chờ tiếp" % DRIVE_AUTH_WAIT)
        return {"ok": True, "pending": True}, 200          # rclone vẫn chạy: có token sẽ tự kết nối
    if drive_auth["s"] is ss:
        drive_auth["s"] = None
    return ss["res"] or ({"error": "Google không cấp mã, bấm lại “Mở trang Google”"}, 400)


def drive_disconnect():
    try:
        os.remove(RCLONE_CONF)
    except FileNotFoundError:
        pass
    log("Drive: ngắt kết nối (bản trên Drive vẫn giữ)")
    return {"ok": True}, 200


# ---------------- Sao lưu cấu hình lên Drive (mã hoá) ----------------
# Mỗi ngày (mặc định 03:00) gói các file cấu hình (bk_items) thành tar.gz kèm MANIFEST.json (cỡ + sha256 từng file),
# mã hoá bằng openssl enc -aes-256-cbc -pbkdf2 -iter 200000 rồi tải lên <drive_root>/_config/ qua rclone(); Drive giữ
# BK_KEEP bản gần nhất. Bản tar chưa mã hoá chỉ nằm trong RAM. Mật khẩu ở BK_KEY_F (quyền 600, KHÔNG commit, không bao
# giờ trả về giao diện), chỉ đưa cho openssl bằng -pass file: (không nằm trên dòng lệnh, `ps` không thấy).
# Chưa đặt mật khẩu hoặc chưa kết nối Drive thì không sao lưu. Khôi phục trên PhoneNVR mới: ops/restore_config.sh.
# KHÔNG sao lưu: bản ghi video, ảnh sự kiện; rclone.conf (khoá vào chính Drive: mất PhoneNVR thì đằng nào cũng kết nối lại,
# để nó trên Drive là để chìa khoá cạnh ổ khoá); mediamtx.yml (sinh lại từ mediamtx.base.yml + cameras.json);
# setup.json (mã kích hoạt dùng 1 lần); backup_key; trạng thái chạy tạm (alerts_state, ptz_state: tự dò lại);
# ảnh camera tự chụp lại được (zoneimg/, ptzthumb/); static.json của worker (tự học lại sau 15 phút); models/ (hw/get-models.sh).
BK_KEY_F = os.path.join(APP, "backup_key")         # mật khẩu sao lưu (600, KHÔNG commit)
BK_F = os.path.join(APP, "backup.json")             # cài đặt: {"on": bật/tắt, "at": "HH:MM"}
BK_ST_F = os.path.join(APP, "backup_state.json")    # lần sao lưu gần nhất, cỡ, lỗi (không bí mật)
BK_DEF = {"on": True, "at": "03:00"}
BK_FILES = ("cameras.json", "settings.json", "alerts.json", "users.json", "auth.json", "backup.json",
            "nat_state.json", "enc_state.json", "ptz_presets.json", "drive_state.json", "archive_state.json",
            "mediamtx.base.yml")                    # trong APP; thiếu file nào thì bỏ qua
BK_DIR = "_config"                                  # thư mục con trên Drive (id camera chỉ gồm a-z0-9 nên không trùng)
BK_NAME_RE = re.compile(r"^phonenvr-config-\d{8}-\d{6}\.tar\.gz\.enc$")
BK_ENC = ["-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-md", "sha256"]   # ops/restore_config.sh dùng đúng bộ này
BK_KEEP = 14              # số bản giữ trên Drive
BK_KEY_LEN = (10, 200)
BK_AT_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
BK_PART_RE = re.compile(r"^[A-Za-z0-9_-]+$")
BK_TICK = 300             # giây giữa 2 lần xét lịch
BK_RETRY = 3600           # lỗi thì thử lại sau 1 giờ (trong ngày)
BK_MAX_MB = 50            # gói lớn bất thường (vd. thư mục ignore/ phình) thì không tải
bk_run = threading.Lock()
bk_busy = [False]


def bk_conf():
    c = dict(BK_DEF)
    c.update({k: v for k, v in load(BK_F, {}).items() if k in BK_DEF})
    return c


def bk_key_set():
    try:
        return os.path.getsize(BK_KEY_F) > 0
    except OSError:
        return False


def bk_key_write(k):
    tmp = BK_KEY_F + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(k)
    os.chmod(tmp, 0o600)
    os.replace(tmp, BK_KEY_F)


def bk_state():
    st = load(BK_ST_F, {})
    return st if isinstance(st, dict) else {}


def bk_state_put(**kw):
    st = bk_state()
    st.update(kw)
    try:
        save(BK_ST_F, st)
    except OSError as e:
        log(f"Sao lưu cấu hình: không lưu được trạng thái: {e}")
    return st


def bk_why():
    """Lý do chưa sao lưu được ('' = sẵn sàng)."""
    if not bk_key_set():
        return "Chưa đặt mật khẩu sao lưu"
    if not drive_ready():
        return "Chưa kết nối Google Drive"
    if not shutil.which("openssl"):
        return "PhoneNVR thiếu openssl"
    return ""


def bk_items():
    """[(đường dẫn thật, tên trong gói)]: app/<file> = APP/<file>; meta/<cam>/ignore.json + meta/<cam>/ignore/<id>.jpg
    ("Không phải người": worker cần ảnh để nhận lại vật đã đánh dấu)."""
    out = []
    for n in BK_FILES:
        p = os.path.join(APP, n)
        if os.path.isfile(p) and not os.path.islink(p):
            out.append((p, "app/" + n))
    try:
        cs = sorted(os.listdir(META))
    except OSError:
        cs = []
    for cam in cs:
        if not BK_PART_RE.match(cam):
            continue
        p = os.path.join(META, cam, "ignore.json")
        if os.path.isfile(p) and not os.path.islink(p):
            out.append((p, f"meta/{cam}/ignore.json"))
        d = os.path.join(META, cam, "ignore")
        try:
            ns = sorted(os.listdir(d))
        except OSError:
            ns = []
        for n in ns:
            p = os.path.join(d, n)
            if n.endswith(".jpg") and BK_PART_RE.match(n[:-4]) and os.path.isfile(p) and not os.path.islink(p):
                out.append((p, f"meta/{cam}/ignore/{n}"))
    return out


def bk_pack(items, now=None):
    """Gói tar.gz trong RAM (không ghi bản chưa mã hoá ra đĩa). Trả (bytes, số file)."""
    import tarfile, io
    now = int(now or time.time())
    man = {"v": 1, "t": now, "time": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
           "host": socket.gethostname(), "files": {}}
    blobs = []
    for p, arc in items:
        try:
            with open(p, "rb") as f:
                b = f.read()
            st = os.stat(p)
        except OSError:
            continue                      # file vừa bị xoá: bỏ qua
        blobs.append((arc, b, int(st.st_mtime), st.st_mode & 0o777))
        man["files"][arc] = {"size": len(b), "sha256": hashlib.sha256(b).hexdigest(), "mode": "%o" % (st.st_mode & 0o777)}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        def add(name, b, mt, mode):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mtime, ti.mode, ti.uname, ti.gname = len(b), mt, mode, "root", "root"
            tf.addfile(ti, io.BytesIO(b))
        add("MANIFEST.json", json.dumps(man, ensure_ascii=False, indent=1).encode(), now, 0o600)
        for arc, b, mt, mode in blobs:
            add(arc, b, mt, mode)
    return buf.getvalue(), len(blobs)


def bk_openssl(args, data, timeout=120):
    try:
        r = subprocess.run(["openssl", "enc"] + args, input=data, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return -1, b"", "openssl quá thời gian chờ"
    except OSError as e:
        return -1, b"", str(e)
    return r.returncode, r.stdout, (r.stderr or b"").decode("utf-8", "replace").strip()


def bk_encrypt(data, out):
    """Mã hoá data vào file out bằng mật khẩu BK_KEY_F, rồi giải mã thử để chắc bản trên Drive mở lại được."""
    rc, _, err = bk_openssl(BK_ENC + ["-salt", "-pass", "file:" + BK_KEY_F, "-out", out], data)
    if rc != 0:
        raise RuntimeError("mã hoá lỗi: " + ((err.splitlines() or [str(rc)])[-1])[-200:])
    rc, back, err = bk_openssl(["-d"] + BK_ENC + ["-pass", "file:" + BK_KEY_F, "-in", out], b"")
    if rc != 0 or back != data:
        raise RuntimeError("giải mã thử không khớp: " + ((err.splitlines() or ["khác dữ liệu"])[-1])[-200:])


def bk_prune(dst):
    """Drive giữ BK_KEEP bản mới nhất (tên có ngày giờ nên xếp theo tên = theo thời gian). Trả số bản còn lại hoặc None."""
    rc, out, err = rclone(["lsf", "--files-only", dst], timeout=300)
    if rc != 0:
        log(f"Sao lưu cấu hình: không liệt kê được {BK_DIR} trên Drive: {(err.splitlines() or [str(rc)])[-1][-200:]}")
        return None
    names = sorted(x.strip() for x in out.splitlines() if BK_NAME_RE.match(x.strip()))
    left = len(names)
    for n in names[:-BK_KEEP] if len(names) > BK_KEEP else []:
        rc, _, err = rclone(["deletefile", f"{dst}/{n}"], timeout=300)
        if rc == 0:
            left -= 1
            log(f"Sao lưu cấu hình: xoá bản cũ {n} (giữ {BK_KEEP} bản)")
        else:
            log(f"Sao lưu cấu hình: xoá bản cũ {n} lỗi: {(err.splitlines() or [str(rc)])[-1][-200:]}")
    return left


def backup_run(manual=False):
    """Một lần sao lưu. Trả None nếu xong, chuỗi lỗi nếu không."""
    if not bk_run.acquire(blocking=False):
        return "Đang sao lưu"
    import tempfile
    tmpd = None
    bk_busy[0] = True
    try:
        why = bk_why()
        if why:
            raise RuntimeError(why)
        data, n = bk_pack(bk_items())
        if len(data) > BK_MAX_MB * 1e6:
            raise RuntimeError(f"gói cấu hình lớn bất thường ({len(data) / 1e6:.0f} MB), không tải lên")
        tmpd = tempfile.mkdtemp(prefix="cctv-bk-")
        name = datetime.now().strftime("phonenvr-config-%Y%m%d-%H%M%S.tar.gz.enc")
        out = os.path.join(tmpd, name)
        bk_encrypt(data, out)
        size = os.path.getsize(out)
        dst = f"{DRIVE_REMOTE}:{drive_root()}/{BK_DIR}"
        rc, _, err = rclone(["copyto", out, f"{dst}/{name}"], timeout=900)
        if rc != 0:
            raise RuntimeError("tải lên Drive lỗi: " + ((err.splitlines() or [str(rc)])[-1])[-200:])
        left = bk_prune(dst)
        now = int(time.time())
        bk_state_put(day=date.today().isoformat(), last_t=now, name=name, size=size, files=n, count=left, err="", err_t=0, try_t=now)
        log(f"Sao lưu cấu hình{' (bấm tay)' if manual else ''}: đã tải lên {BK_DIR}/{name} ({n} file, {size / 1024:.0f} KB)"
            + (f", Drive giữ {left} bản" if left is not None else ""))
        return None
    except Exception as e:  # noqa
        msg = str(e)[-300:]
        now = int(time.time())
        bk_state_put(err=msg, err_t=now, try_t=now)
        log(f"Sao lưu cấu hình lỗi: {msg}")
        return msg
    finally:
        if tmpd:
            shutil.rmtree(tmpd, ignore_errors=True)
        bk_busy[0] = False
        bk_run.release()


def backup_due(now=None):
    """Đến giờ sao lưu hôm nay mà chưa có bản nào hôm nay (lỗi thì thử lại sau BK_RETRY)."""
    now = now or datetime.now()
    c = bk_conf()
    if not c["on"] or bk_why():
        return False
    st = bk_state()
    if st.get("day") == now.date().isoformat() or now.strftime("%H:%M") < c["at"]:
        return False
    return now.timestamp() - float(st.get("try_t") or 0) >= BK_RETRY


def backup_loop():
    time.sleep(120)
    while True:
        try:
            if backup_due():
                backup_run()
        except Exception as e:  # noqa
            log(f"Sao lưu cấu hình: lỗi lịch: {e}")
        time.sleep(BK_TICK)


def bk_pub():
    """Trạng thái cho giao diện (chỉ quản trị). KHÔNG có mật khẩu: chỉ cho biết đã đặt chưa."""
    c, st = bk_conf(), bk_state()
    return {"on": c["on"], "at": c["at"], "keep": BK_KEEP, "key_set": bk_key_set(), "drive": drive_ready(),
            "busy": bk_busy[0], "why": bk_why(), "dir": f"{drive_root()}/{BK_DIR}",
            "last_t": st.get("last_t") or 0, "name": st.get("name") or "", "size": st.get("size"), "files": st.get("files"),
            "count": st.get("count"), "err": st.get("err") or "", "err_t": st.get("err_t") or 0}


def bk_save(d):
    """Lưu cài đặt sao lưu. key = mật khẩu mới (không trả về), key_clear = bỏ mật khẩu (ngừng sao lưu)."""
    if not isinstance(d, dict):
        return {"error": "dữ liệu sai"}, 400
    c = bk_conf()
    if "on" in d:
        c["on"] = d["on"] is True or str(d["on"]).lower() in ("1", "true")
    if "at" in d:
        v = str(d["at"] or "").strip()
        if not BK_AT_RE.match(v):
            return {"error": "Giờ sao lưu: dạng HH:MM, vd. 03:00"}, 400
        c["at"] = v
    k = d.get("key")
    if k not in (None, "") and not d.get("key_clear"):
        if not isinstance(k, str) or not BK_KEY_LEN[0] <= len(k) <= BK_KEY_LEN[1]:
            return {"error": f"Mật khẩu sao lưu: từ {BK_KEY_LEN[0]} đến {BK_KEY_LEN[1]} ký tự"}, 400
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in k) or k != k.strip():
            return {"error": "Mật khẩu sao lưu: không có dấu cách ở đầu/cuối, không xuống dòng"}, 400
    else:
        k = None
    old = bk_conf()
    save(BK_F, c)
    if c["on"] != old["on"]:
        log("Sao lưu cấu hình: " + ("BẬT" if c["on"] else "TẮT"))
    if d.get("key_clear"):
        try:
            os.remove(BK_KEY_F)
            log("Sao lưu cấu hình: đã bỏ mật khẩu (ngừng sao lưu)")
        except FileNotFoundError:
            pass
    elif k:
        bk_key_write(k)
        bk_state_put(day="", try_t=0)  # bản đầu tiên bằng mật khẩu mới: ngay lượt xét lịch tới (nếu đã qua giờ sao lưu)
        log("Sao lưu cấu hình: đã đặt mật khẩu mới")
    return bk_pub(), 200


def backup_get(path, user):
    if user["role"] != "admin":
        return {"error": "Tài khoản này chỉ được xem"}, 403
    if path == "/api/backup":
        return bk_pub(), 200
    return {"error": "không có"}, 404


def backup_post(path, d):
    if path == "/api/backup":
        return bk_save(d)
    if path == "/api/backup/now":
        why = bk_why()
        if why:
            return {"error": why}, 400
        if bk_busy[0]:
            return {"error": "Đang sao lưu"}, 409
        threading.Thread(target=backup_run, kwargs={"manual": True}, daemon=True).start()
        return bk_pub() | {"busy": True}, 200
    return {"error": "không có"}, 404


# ---------------- Thống kê & xoá chủ động ----------------
STATS_TTL = 20
stats_cache = {"t": 0, "v": None}
SEG_LIVE = 120          # file vừa đổi trong 2 phút: có thể đang ghi, không xoá


def _scan_root(root, cam):
    """Tổng dung lượng / số đoạn / ngày đầu-cuối của một camera ở một nơi lưu."""
    total = files = 0
    days_ = []
    d = os.path.join(root, cam)
    try:
        dl = os.listdir(d)
    except OSError:
        return {"bytes": 0, "files": 0, "first": None, "last": None, "days": 0}
    for day in sorted(dl):
        if not DAY_RE.match(day):
            continue
        n = 0
        try:
            with os.scandir(os.path.join(d, day)) as it:
                for e in it:
                    if SEG_RE.match(e.name):
                        try:
                            total += e.stat().st_size
                            n += 1
                        except OSError:
                            pass
        except OSError:
            continue
        if n:
            files += n
            days_.append(day)
    return {"bytes": total, "files": files, "first": days_[0] if days_ else None, "last": days_[-1] if days_ else None, "days": len(days_)}


def _dir_bytes(p):
    t = 0
    for r, _, fs in os.walk(p):
        for f in fs:
            try:
                t += os.path.getsize(os.path.join(r, f))
            except OSError:
                pass
    return t


def storage_stats(fresh=False):
    if not fresh and stats_cache["v"] and time.time() - stats_cache["t"] < STATS_TTL:
        return stats_cache["v"]
    byid = cam_by_id()
    sd = sd_mounted()
    ids = list(byid)
    for root in (REC, SD_DIR) if sd else (REC,):
        if os.path.isdir(root):
            ids += sorted(x for x in os.listdir(root) if CAM_RE.match(x) and x not in ids)
    out = []
    for cam in ids:
        c = byid.get(cam)
        it = {"id": cam, "name": c["name"] if c else cam, "gone": not c, "mode": (c or {}).get("mode", "record"),
              "int": _scan_root(REC, cam), "sd": _scan_root(SD_DIR, cam) if sd else None,
              "meta": _dir_bytes(os.path.join(META, cam))}
        if c and it["mode"] == "view" and not it["int"]["files"] and not (it["sd"] or {}).get("files"):
            continue
        out.append(it)
    v = {"cams": out, "sd": sd, "disk": {"free": free_gb(REC), "total": total_gb(REC)},
         "sdfree": {"free": free_gb(SD_MNT), "total": total_gb(SD_MNT)} if sd else None, "at": datetime.now().isoformat(timespec="seconds")}
    stats_cache.update(t=time.time(), v=v)
    return v


def _parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s)[:19])
    except ValueError:
        raise ValueError(f"thời gian không hợp lệ: {s}")


def _clip_keys(src, size):
    return [hashlib.sha1(f"{src}|{size}|{CLIP_VER}|{a}".encode()).hexdigest()[:20] for a in ("a", "-")]


def _drop_meta(cam, day, names):
    """Bỏ dữ liệu quét người + ảnh + tiếng của các đoạn đã xoá hẳn (không còn ở máy lẫn thẻ)."""
    gone = [n for n in names if not os.path.exists(os.path.join(REC, cam, day, n)) and not os.path.exists(os.path.join(SD_DIR, cam, day, n))]
    if not gone:
        return
    md = os.path.join(META, cam, day)
    for n in gone:
        stem = n[:-4]
        for f in [os.path.join(md, stem + x) for x in (".m4a", ".jpg", "-bg.png")] + [os.path.join(md, x) for x in (os.listdir(md) if os.path.isdir(md) else []) if x.startswith(stem + "-s") and x.endswith(".jpg")]:
            try:
                os.remove(f)
            except OSError:
                pass
    mf = os.path.join(META, cam, day + ".json")
    m = load(mf, None)
    if isinstance(m, dict):
        keep = {k: v for k, v in m.items() if k not in gone}
        if not keep:
            try:
                os.remove(mf)
            except OSError:
                pass
        elif len(keep) != len(m):
            save(mf, keep)
    try:
        if os.path.isdir(md) and not any(n.endswith((".m4a", ".jpg", ".png")) for n in os.listdir(md)):
            shutil.rmtree(md, ignore_errors=True)
    except OSError:
        pass


def delete_recordings(d):
    """Xoá chủ động. d = {cam, where: int|sd|all, from, to (YYYY-MM-DDTHH:MM, bỏ trống = toàn bộ), dry}.
    Tính theo đoạn (15 phút): xoá đoạn có giờ bắt đầu trong [from, to). Không đụng đoạn đang ghi."""
    cam = str(d.get("cam", ""))
    where = d.get("where", "all")
    if not CAM_RE.match(cam) or where not in ("int", "sd", "all"):
        return {"error": "tham số sai"}, 400
    try:
        t0, t1 = _parse_dt(d.get("from")), _parse_dt(d.get("to"))
    except ValueError as e:
        return {"error": str(e)}, 400
    if t0 and t1 and t1 <= t0:
        return {"error": "thời điểm kết thúc phải sau thời điểm bắt đầu"}, 400
    dry = bool(d.get("dry"))
    roots = []
    if where in ("int", "all"):
        roots.append(("int", REC))
    if where in ("sd", "all"):
        if not sd_mounted() and not sd_mount():
            if where == "sd":
                return {"error": "không có thẻ nhớ"}, 409
        else:
            roots.append(("sd", SD_DIR))
    c = cam_by_id().get(cam)
    if not dry and not store_lock.acquire(timeout=20):
        return {"error": "Đang chuyển bản ghi sang thẻ nhớ, thử lại sau ít phút"}, 409
    try:
        newest = None
        if c and want_record(c):        # đoạn mới nhất trong máy đang được ghi
            allint = [p for day in sorted(os.listdir(os.path.join(REC, cam)) if os.path.isdir(os.path.join(REC, cam)) else []) if DAY_RE.match(day)
                      for _, p, _ in segments_on_disk(REC, cam, day)]
            newest = allint[-1] if allint else None
        now = time.time()
        res = {"files": 0, "bytes": 0, "int": 0, "sd": 0, "skipped": 0, "dry": dry}
        touched = {}
        for src, root in roots:
            base = os.path.join(root, cam)
            if not os.path.isdir(base):
                continue
            for day in sorted(os.listdir(base)):
                if not DAY_RE.match(day):
                    continue
                if t0 and day < t0.date().isoformat() or t1 and day > t1.date().isoformat():
                    continue
                gone = []
                for st, p, size in segments_on_disk(root, cam, day):
                    if (t0 and st < t0) or (t1 and st >= t1):
                        continue
                    if src == "int":
                        try:
                            live = p == newest or now - os.path.getmtime(p) < SEG_LIVE
                        except OSError:
                            live = True
                        if live:
                            res["skipped"] += 1
                            continue
                    if not dry:
                        try:
                            os.remove(p)
                        except FileNotFoundError:
                            pass
                        except OSError as e:
                            log(f"không xoá được {p}: {e}")
                            continue
                        for k in _clip_keys(p, size):
                            try:
                                os.remove(os.path.join(CACHE, k + ".mp4"))
                            except OSError:
                                pass
                    gone.append(os.path.basename(p))
                    res["files"] += 1
                    res["bytes"] += size
                    res[src] += size
                if gone and not dry:
                    dd = os.path.join(root, cam, day)
                    if True:   # index.json: thẻ (thời lượng) và bộ nhớ trong (bản gọn)
                        idx_f = os.path.join(dd, "index.json")
                        idx = load(idx_f, None)
                        if isinstance(idx, dict):
                            idx = {k: v for k, v in idx.items() if k not in gone}
                            try:
                                if idx and any(SEG_RE.match(x) for x in os.listdir(dd)):
                                    save(idx_f, idx)
                                else:
                                    os.remove(idx_f)
                            except OSError:
                                pass
                    try:
                        if not os.listdir(dd):
                            os.rmdir(dd)
                    except OSError:
                        pass
                    touched.setdefault(day, set()).update(gone)
        if not dry:
            for day, names in touched.items():
                try:
                    _drop_meta(cam, day, names)
                except OSError as e:
                    log(f"lỗi dọn dữ liệu quét {cam}/{day}: {e}")
            try:
                if os.path.isdir(os.path.join(REC, cam)) and not os.listdir(os.path.join(REC, cam)) and not c:
                    os.rmdir(os.path.join(REC, cam))
            except OSError:
                pass
            rng = "toàn bộ" if not t0 and not t1 else f"{t0 or '…'} → {t1 or '…'}"
            log(f"xoá chủ động {cam} ({where}, {rng}): {res['files']} đoạn, {res['bytes'] / 1e9:.2f} GB, bỏ qua {res['skipped']} đoạn đang ghi")
            stats_cache["v"] = None
        return res, 200
    finally:
        if not dry:
            store_lock.release()


# ---------------- Bản phát lại ----------------
def audio_of(src):
    """File .m4a (AAC) worker.py đã chuẩn bị cho đoạn này, nếu có."""
    day_dir = os.path.dirname(src)
    a = os.path.join(META, os.path.basename(os.path.dirname(day_dir)), os.path.basename(day_dir), os.path.basename(src)[:-4] + ".m4a")
    return a if os.path.exists(a) else None


_vcodec = {}


def vcodec(src):
    """Mã hoá hình của file (h264/hevc), nhớ lại theo đường dẫn."""
    if src not in _vcodec:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name",
                            "-of", "csv=p=0", src], capture_output=True, text=True, timeout=30)
        if len(_vcodec) > 2000:
            _vcodec.clear()
        _vcodec[src] = r.stdout.strip()
    return _vcodec[src]


def ensure_clip(src, ver=None):
    """Đổi file fMP4 của MediaMTX thành MP4 thường (moov ở đầu) để phát/tua ngay.
    Tiếng: MediaMTX lưu PCM (trình duyệt không phát được trong MP4) nên ghép bản AAC worker.py đã làm sẵn;
    chưa có (đoạn đang ghi / chưa quét tới) thì chỉ có hình.
    Có cache theo kích thước file nên đoạn đang ghi dở sẽ được làm lại khi lớn thêm."""
    st = os.stat(src)
    aud = audio_of(src)
    emb = not aud and _probe(src, "a:0", "stream=codec_name") == "aac"   # bản gọn trên thẻ: tiếng AAC nhúng sẵn
    # ver = kích thước file lúc trang lấy danh sách: giữ cố định để các yêu cầu Range cùng trúng một bản
    key = hashlib.sha1(f"{src}|{ver or st.st_size}|{CLIP_VER}|{'a' if aud else 'e' if emb else '-'}".encode()).hexdigest()[:20]
    out = os.path.join(CACHE, key + ".mp4")
    if os.path.exists(out):
        os.utime(out)
        return out
    with clip_meta:
        lk = clip_locks.setdefault(key, threading.Lock())
    with lk:
        if os.path.exists(out):
            return out
        os.makedirs(CACHE, exist_ok=True)
        tmp = out + ".part"
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", src]
        cmd += ["-i", aud, "-map", "0:v:0", "-map", "1:a:0", "-c", "copy"] if aud else \
            ["-map", "0:v:0", "-map", "0:a:0", "-c", "copy"] if emb else ["-map", "0:v:0", "-c:v", "copy", "-an"]
        if vcodec(src) == "hevc":
            cmd += ["-tag:v", "hvc1"]      # Safari/iPhone chỉ phát H.265 trong MP4 khi gắn nhãn hvc1
        r = subprocess.run(cmd + ["-movflags", "+faststart", "-f", "mp4", tmp], capture_output=True, text=True, timeout=180)
        if r.returncode != 0 or not os.path.exists(tmp):
            log(f"không chuyển được {src}: {r.stderr.strip()[:200]}")
            return src
        os.replace(tmp, out)
    clip_lock_cleanup()
    return out


def clip_lock_cleanup():
    try:
        files = sorted((os.path.join(CACHE, f) for f in os.listdir(CACHE) if f.endswith(".mp4")), key=os.path.getmtime)
        total = sum(os.path.getsize(f) for f in files)
        now = time.time()
        for f in files:
            if total > CACHE_MAX_GB * 1e9 or now - os.path.getmtime(f) > 6 * 3600:
                total -= os.path.getsize(f)
                os.remove(f)
    except OSError:
        pass


# ---------------- Tối ưu mã hoá camera (ONVIF) ----------------
# Mỗi camera có enc_opt: "auto" (mặc định) / "on" / "off".
#  - on:   luôn đặt bitrate/GOP tối ưu cho luồng đang ghi.
#  - auto: chỉ tối ưu khi bộ nhớ không đủ giữ đủ số ngày (guard() phải đẩy bớt bản ghi), trả lại mức gốc
#          sau ENC_RELAX_H giờ không còn thiếu chỗ.
#  - off:  không chỉnh; nếu trước đó hệ thống đã hạ thì trả lại mức gốc.
# Chỉ áp dụng camera đang GHI LUỒNG CHÍNH. Chỉ hạ bitrate (không bao giờ tăng quá mức gốc của camera), GOP = ENC_GOP_S giây.
# Không gắn cứng hãng/camera: tự tìm cấu hình mã hoá ứng với link RTSP đang ghi qua ONVIF (Media2, không có thì Media1).
ENC_F = os.path.join(APP, "enc_state.json")    # {"pressure_t":…, "cams": {id: {orig, applied, text, t, key}}}
ENC_EVERY = 3600
ENC_RATE = {"H265": 350, "H264": 450}          # kbps cho mỗi megapixel ở 15 fps
ENC_GOP_S = 2            # khung khoá 2 giây: mở xem lên hình nhanh (4 giây trước đây: chờ khung khoá tới 4 giây)
ENC_RELAX_H = 72
ENC_MODES = ("auto", "on", "off")
ONVIF_PORTS = [80, 8000, 8080, 2020, 5000, 6688, 8899, 10080]
enc_lock = threading.Lock()
_onvif_cache = {}    # host -> (thời điểm, url device_service hoặc None)

_NS = {"s": "http://www.w3.org/2003/05/soap-envelope", "tt": "http://www.onvif.org/ver10/schema",
       "trt": "http://www.onvif.org/ver10/media/wsdl", "tr2": "http://www.onvif.org/ver20/media/wsdl",
       "tds": "http://www.onvif.org/ver10/device/wsdl", "tev": "http://www.onvif.org/ver10/events/wsdl",
       "wsnt": "http://docs.oasis-open.org/wsn/b-2", "wsa": "http://www.w3.org/2005/08/addressing"}


def enc_mode(c):
    return c.get("enc_opt") if c.get("enc_opt") in ENC_MODES else "auto"


# ---------------- PTZ (quay/nghiêng/zoom, preset) qua ONVIF ----------------
_NS["ptz"] = "http://www.onvif.org/ver20/ptz/wsdl"
PTZ_F = os.path.join(APP, "ptz_state.json")   # {id: {"sig", "t", ok, pan_tilt, …, "_url", "_prof"}}: kết quả dò PTZ đã lưu (không mật khẩu)
_ptz_lock = threading.Lock()
_ptz_cache = {}   # id camera -> (thời điểm, thông tin): có PTZ nhớ 6 giờ, không có nhớ 10 phút, camera không trả lời kịp 1 phút


def onvif_addr(xaddr, dev):
    """Camera sau NAT hay báo XAddr bằng IP:cổng nội bộ -> dùng host:cổng đã với tới device_service."""
    if not xaddr or not dev:
        return xaddr
    a, d = urllib.parse.urlsplit(xaddr), urllib.parse.urlsplit(dev)
    return urllib.parse.urlunsplit((d.scheme, d.netloc, a.path, a.query, ""))


def ptz_info(c, fresh=False):
    """{"ok", "proto", "pan_tilt", "zoom", "home", "max_presets"} + nội bộ ("_url", "_prof", "_u", "_pw"). Chỉ gọi lệnh Get*.
    ptz_proto: auto (ONVIF trước, không có thì thử SDK Hikvision ở sdk_port) | onvif | hik | off."""
    hit = _ptz_cache.get(c["id"])
    if hit and not fresh and time.time() - hit[0] < (6 * 3600 if hit[1].get("ok") else 60 if hit[1].get("_slow") else 600):
        return hit[1]
    proto = ptz_proto_of(c)
    if proto == "off":
        info = {"ok": False, "why": "đã tắt điều khiển quay trong cài đặt camera"}
        _ptz_cache[c["id"]] = (time.time(), info)
        return info
    user, pw, hostport, _ = split_url(c["url"])
    st = None if fresh else ptz_stored(c)
    if st and (st.get("ok") or time.time() - st.get("t", 0) < 3600):   # "không có" chỉ tin trong 1 giờ (lúc lưu có thể camera mất mạng)   # đã dò lúc lưu camera (hoặc lần trước): dùng luôn, không hỏi lại camera
        info = {k: v for k, v in st.items() if k not in ("sig", "t")} | ({"_u": user, "_pw": pw} if st.get("ok") else {})
        if info.get("ok"):
            info.setdefault("proto", "onvif")             # kết quả lưu từ trước khi có SDK
        _ptz_cache[c["id"]] = (time.time(), info)
        return info
    if proto == "hik":
        info = hik_detect(c) or {"ok": False, "why": f"camera không mở cổng SDK {sdk_port_of(c)}"}
    else:
        info = onvif_ptz(c, user, pw, hostport)
        if info.get("ok"):
            info["proto"] = "onvif"
        elif proto == "auto" and not info.get("_slow"):   # không có ONVIF PTZ: thử SDK Hikvision/Ezviz (cổng 8000)
            h = hik_detect(c)
            if h:
                info = h if h.get("ok") else dict(info, why=info.get("why", "") + "; " + h["why"], _slow=h.get("_slow", False))
    _ptz_cache[c["id"]] = (time.time(), info)
    if not info.get("_slow"):
        ptz_store(c, info)
    return info


def onvif_ptz(c, user, pw, hostport):
    """Dò PTZ qua ONVIF (GetCapabilities/GetProfiles/GetNodes)."""
    info = {"ok": False}
    host = urllib.parse.urlsplit("rtsp://" + hostport).hostname
    dev = onvif_find(host, onvif_port_of(c), user=user, pw=pw) if host else None
    if not dev:
        info["why"] = "camera không có ONVIF (hoặc không mở cổng ONVIF)"
    else:
        stc, x = onvif_soap(dev, f'<GetCapabilities xmlns="{_NS["tds"]}"><Category>All</Category></GetCapabilities>', user, pw)
        purl = onvif_addr(_x1(_x1(x, "PTZ") or "", "XAddr"), dev)
        murl = onvif_addr(_x1(_x1(x, "Media") or "", "XAddr"), dev)
        if stc is None:   # camera không trả lời kịp (đang bận phát hình…): thử lại sau 1 phút, không nhớ lâu
            info.update(why="camera chưa trả lời ONVIF, thử lại sau", _slow=True)
        elif not purl or not murl:
            info["why"] = "camera không có PTZ"
        else:
            sty, y = onvif_soap(murl, f'<GetProfiles xmlns="{_NS["trt"]}"/>', user, pw)
            if sty is None:
                info["_slow"] = True
            profs = re.findall(r'<(?:\w+:)?Profiles\b[^>]*token="([^"]+)"(.*?)</(?:\w+:)?Profiles>', y or "", re.S)
            prof = next((t for t, b in profs if re.search(r"PTZConfiguration\b", b)), None)
            stn, n = onvif_soap(purl, f'<GetNodes xmlns="{_NS["ptz"]}"/>', user, pw)
            pt = "ContinuousPanTiltVelocitySpace" in (n or "")
            zm = "ContinuousZoomVelocitySpace" in (n or "")
            maxp = int(_x1(n, "MaximumNumberOfPresets") or 0)
            # Camera cắt ngang GetNodes (Yoosee 38.x/40.x): đã thử 17/12 — nhận ContinuousMove (trả 200) nhưng KHÔNG quay,
            # không có preset; chỉ quay được qua giao thức riêng của app Yoosee -> coi là không có PTZ.
            if stn is None:
                info["why"] = "camera không cho đọc khả năng PTZ qua ONVIF (vd. Yoosee: chỉ quay được bằng app của hãng)"
            elif not prof or not (pt or zm or maxp):
                info["why"] = "camera không báo trục quay/zoom/preset nào"
            else:
                info = {"ok": True, "pan_tilt": pt, "zoom": zm, "home": (_x1(n, "HomeSupported") or "").lower() == "true",
                        "max_presets": maxp, "_url": purl, "_prof": prof, "_u": user, "_pw": pw}
    return info


def _ptz_sig(c):
    """Kết quả đã lưu chỉ dùng khi địa chỉ, cổng ONVIF, tên đăng nhập, kiểu PTZ, cổng SDK của camera không đổi."""
    s = f"v2|{host_of(c) or ''}|{onvif_port_of(c) or ''}|{split_url(c['url'])[0] or ''}"   # v2: bỏ PTZ "cơ bản" (Yoosee)
    proto, sp = ptz_proto_of(c), sdk_port_of(c)
    return s if proto == "auto" and sp == HIK_PORT else s + f"|{proto}|{sp}"   # mặc định: giữ chữ ký cũ (khỏi dò lại mọi camera)


_ptz_file = [None, {}]


def ptz_stored(c):
    try:
        mt = os.path.getmtime(PTZ_F)
    except OSError:
        return None
    if _ptz_file[0] != (PTZ_F, mt):          # đọc lại file chỉ khi đổi (trạng thái hỏi mỗi vài giây)
        _ptz_file[:] = [(PTZ_F, mt), load(PTZ_F, {})]
    d = _ptz_file[1].get(c["id"])
    return d if isinstance(d, dict) and d.get("sig") == _ptz_sig(c) else None


def ptz_store(c, info):
    rec = {k: v for k, v in info.items() if k not in ("_u", "_pw")} | {"sig": _ptz_sig(c), "t": int(time.time())}
    with _ptz_lock:
        d = load(PTZ_F, {})
        d[c["id"]] = rec
        save(PTZ_F, d)


def ptz_presets(i, cid=None):
    if i.get("proto") == "hik":                  # camera SDK không cho đọc danh sách: danh sách giữ trên PhoneNVR
        return hik_presets(cid)
    _, x = onvif_soap(i["_url"], f'<GetPresets xmlns="{_NS["ptz"]}"><ProfileToken>{i["_prof"]}</ProfileToken></GetPresets>', i["_u"], i["_pw"])
    out = []
    for tok, body in re.findall(r'<(?:\w+:)?Preset\b[^>]*token="([^"]+)"[^>]*?(?:/>|>(.*?)</(?:\w+:)?Preset>)', x or "", re.S):
        out.append({"token": tok, "name": html.unescape(_x1(body, "Name") or tok)})
    return out


# ----- Ảnh + tên đặt lại của preset: lưu trên PhoneNVR (ptz_presets.json, ptzthumb/<camera>/), KHÔNG ghi vào camera -----
# Ảnh là khung hình thật của camera: không commit, không sao lưu ra ngoài.
PRESET_F = os.path.join(APP, "ptz_presets.json")
PTHUMB = os.path.join(APP, "ptzthumb")
_preset_lock = threading.Lock()
_grab_busy = set()            # (camera, token) đang chờ chụp ảnh
_ptz_gen = {}                 # camera -> số lần điều khiển bằng tay; việc chụp nền thấy số này đổi thì dừng (người đang quay camera)


def _ptok(tok):
    return hashlib.sha1(str(tok).encode()).hexdigest()[:16]


def preset_thumb_path(cid, tok):
    return os.path.join(PTHUMB, cid, _ptok(tok) + ".jpg")


def preset_meta(cid):
    d = load(PRESET_F, {}).get(cid)
    return d if isinstance(d, dict) else {}


def preset_meta_set(cid, tok, drop=False, **kw):
    """kw: name=... (rỗng = bỏ tên đặt lại). drop: xoá hẳn preset khỏi ghi chú + xoá ảnh."""
    with _preset_lock:
        d = load(PRESET_F, {})
        m = d.setdefault(cid, {})
        if drop:
            m.pop(tok, None)
            try:
                os.remove(preset_thumb_path(cid, tok))
            except OSError:
                pass
        else:
            e = m.setdefault(tok, {})
            for k, v in kw.items():
                if v in (None, ""):
                    e.pop(k, None)
                else:
                    e[k] = v
            if not e:
                m.pop(tok, None)
        if not m:
            d.pop(cid, None)
        save(PRESET_F, d)


def presets_pub(cid, lst):
    """Preset của camera + tên đặt lại (name; cam_name = tên trong camera), ảnh (thumb), đang chụp (busy)."""
    meta, out = preset_meta(cid), []
    for p in lst:
        q = dict(p, cam_name=p["name"])
        if (meta.get(p["token"]) or {}).get("name"):
            q["name"] = meta[p["token"]]["name"]
        try:
            q["thumb"] = f"/api/ptz/{cid}/thumb/{_ptok(p['token'])}.jpg?v={int(os.path.getmtime(preset_thumb_path(cid, p['token'])))}"
        except OSError:
            pass
        if (cid, p["token"]) in _grab_busy:
            q["busy"] = True
        out.append(q)
    return out


def ptz_status(i):
    """Vị trí hiện tại: ([pan, tilt, zoom] dạng chuỗi, đang quay?) — None nếu camera không báo."""
    if i.get("proto") == "hik":                  # SDK: không đọc được vị trí
        return None
    st, x = onvif_soap(i["_url"], f'<GetStatus xmlns="{_NS["ptz"]}"><ProfileToken>{i["_prof"]}</ProfileToken></GetStatus>', i["_u"], i["_pw"], timeout=4)
    if st != 200:
        return None
    pos = re.search(r"<(?:\w+:)?Position\b.*?</(?:\w+:)?Position>", x or "", re.S)
    pos = pos.group(0) if pos else ""
    pt = re.search(r'<(?:\w+:)?PanTilt\b[^>]*\bx="([^"]*)"[^>]*\by="([^"]*)"', pos)
    zm = re.search(r'<(?:\w+:)?Zoom\b[^>]*\bx="([^"]*)"', pos)
    if not pt and not zm:
        return None
    mv = re.search(r"MoveStatus>.*?<(?:\w+:)?PanTilt>\s*(\w+)", x or "", re.S)
    return [*(pt.groups() if pt else ("", "")), zm.group(1) if zm else ""], bool(mv and mv.group(1).upper() == "MOVING")


def ptz_wait_still(i, maxs=15.0, step=0.5):
    """Chờ camera quay tới nơi: vị trí đứng yên 2 lần hỏi liền. Camera không báo vị trí: chờ 4 giây."""
    time.sleep(0.8)
    t0, last, same = time.time(), None, 0
    while time.time() - t0 < maxs:
        r = ptz_status(i)
        if r is None:
            time.sleep(4)
            return
        pos, moving = r
        same = same + 1 if pos == last and not moving else 0
        if same >= 2:
            return
        last = pos
        time.sleep(step)


def grab_frame(c, out):
    """Chụp 1 khung hình (khung khoá kế tiếp) của luồng phụ qua MediaMTX trên PhoneNVR, thu nhỏ 480px. Nhẹ: chỉ giải mã 1 khung."""
    lp = live_paths(c)
    path = lp.get("sub") or lp.get("main")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".tmp.jpg"
    cmd = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-y", "-rtsp_transport", "tcp", "-skip_frame", "nokey",
           "-i", f"rtsp://127.0.0.1:8554/{path}", "-frames:v", "1", "-vsync", "0", "-vf", "scale=480:-2", "-q:v", "5", tmp]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=25)
        if r.returncode == 0 and os.path.getsize(tmp) > 500:
            os.replace(tmp, out)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        os.remove(tmp)
    except OSError:
        pass
    return False


def grab_main(c, out, qv=2):
    """1 khung khoá của luồng chính, giữ nguyên độ phân giải, JPEG -q:v qv (2 ≈ chất lượng 91). Đo trên PhoneNVR (C6N 1080p H.265):
    4–6 giây (mở luồng + chờ khung khoá), CPU ~1 giây, ~140 KB. Ảnh camera tự chụp qua SDK chỉ ~28/100 dù xin chất lượng cao."""
    lp = live_paths(c)
    path = lp.get("main") or lp.get("sub")
    if not path:
        return False
    cmd = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-y", "-rtsp_transport", "tcp", "-skip_frame", "nokey",
           "-i", f"rtsp://127.0.0.1:8554/{path}", "-frames:v", "1", "-vsync", "0", "-q:v", str(qv), "-f", "image2", out]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=20)
        return r.returncode == 0 and os.path.getsize(out) > 1000
    except (OSError, subprocess.SubprocessError):
        return False


def _ptz_bump(cid):
    _ptz_gen[cid] = _ptz_gen.get(cid, 0) + 1
    return _ptz_gen[cid]


def preset_snap_job(c, i, items, gen, back=None):
    """Chạy nền. items: [(token, cách)] — "here": camera đang ở đó (vừa lưu), "wait": vừa gửi lệnh tới, chờ đứng yên,
    "goto": tự quay tới rồi chờ. back: vị trí [pan, tilt, zoom] để quay về khi xong. Người điều khiển camera giữa chừng -> dừng."""
    cid, P, tt, done = c["id"], i.get("_prof"), _NS["tt"], 0
    hik = i.get("proto") == "hik"                # back = số preset tạm (SDK không đọc được vị trí)
    try:
        for tok, how in items:
            if _ptz_gen.get(cid) != gen:
                break
            if how == "goto":
                if not ptz_goto(c, i, tok):
                    _grab_busy.discard((cid, tok))
                    continue
            if how in ("goto", "wait"):
                ptz_wait_still(i)
            if _ptz_gen.get(cid) != gen:
                break
            done += grab_frame(c, preset_thumb_path(cid, tok))
            _grab_busy.discard((cid, tok))
        if hik and back and _ptz_gen.get(cid) == gen:
            hik_req(c, "preset", act="goto", n=back)
            ptz_wait_still(i)                        # tới nơi rồi mới xoá preset tạm
        elif back and _ptz_gen.get(cid) == gen:
            pan, tilt, zoom = back
            pos = (f'<PanTilt xmlns="{tt}" x="{pan}" y="{tilt}"/>' if pan != "" else "") + (f'<Zoom xmlns="{tt}" x="{zoom}"/>' if zoom != "" else "")
            onvif_soap(i["_url"], f'<AbsoluteMove xmlns="{_NS["ptz"]}"><ProfileToken>{P}</ProfileToken><Position>{pos}</Position></AbsoluteMove>', i["_u"], i["_pw"], timeout=5)
    finally:
        for tok, _ in items:
            _grab_busy.discard((cid, tok))
        if hik and back:
            hik_req(c, "preset", act="clear", n=back)
            _hik_tmp.pop(cid, None)
    log(f"PTZ {cid}: chụp ảnh {done}/{len(items)} vị trí" + (" (dừng: có người điều khiển camera)" if done < len(items) and _ptz_gen.get(cid) != gen else ""))


def preset_snap_start(c, i, items, back=None, gen=None):
    items = [(t, h) for t, h in items if (c["id"], t) not in _grab_busy]
    if not items:
        return
    for t, _ in items:
        _grab_busy.add((c["id"], t))
    gen = _ptz_gen.get(c["id"], 0) if gen is None else gen
    threading.Thread(target=preset_snap_job, args=(c, i, items, gen, back), daemon=True).start()


def ptz_public(c):
    i = ptz_info(c)
    if not i.get("ok"):
        return {"ok": False, "why": i.get("why", "")}
    return {k: v for k, v in i.items() if not k.startswith("_")} | {"presets": presets_pub(c["id"], ptz_presets(i, c["id"]))}


def ptz_goto(c, i, tok):
    """Quay tới preset (ONVIF hoặc SDK) -> True nếu camera nhận lệnh."""
    if i.get("proto") == "hik":
        try:
            n = int(tok)
        except ValueError:
            return False
        return bool(hik_req(c, "preset", act="goto", n=n).get("ok"))
    st, _ = onvif_soap(i["_url"], f'<GotoPreset xmlns="{_NS["ptz"]}"><ProfileToken>{i["_prof"]}</ProfileToken><PresetToken>{html.escape(tok, quote=True)}</PresetToken></GotoPreset>',
                       i["_u"], i["_pw"], timeout=5)
    return st == 200


def _clampf(v, lo=-1.0, hi=1.0):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return 0.0


def ptz_cmd(c, d):
    """Lệnh PTZ: move (x, y, z: -1..1, chạy tới khi stop, tối đa 10 giây), stop, goto/remove (token), set (name), home."""
    i = ptz_info(c)
    if not i.get("ok"):
        return {"error": "Camera này không điều khiển được: " + i.get("why", "")}, 400
    act, P, tt = d.get("act"), i.get("_prof"), _NS["tt"]
    hik = i.get("proto") == "hik"
    esc_x = lambda v: html.escape(str(v or ""), quote=True)
    cid, tok = c["id"], str(d.get("token") or "")
    if act == "rename":                                  # tên đặt lại: chỉ lưu trên PhoneNVR (camera giữ tên cũ)
        name = re.sub(r"\s+", " ", str(d.get("name") or "")).strip()[:24]
        lst = ptz_presets(i, cid)
        if not any(p["token"] == tok for p in lst):
            return {"error": "Không còn vị trí này trong camera"}, 404
        if hik:                                          # SDK: tên nằm luôn trong danh sách trên PhoneNVR
            if not name:
                return {"error": "Thiếu tên vị trí"}, 400
            lst = [dict(p, name=name) if p["token"] == tok else p for p in lst]
            hik_presets_save(cid, lst)
            preset_meta_set(cid, tok, name="")
            return {"ok": True, "presets": presets_pub(cid, lst)}, 200
        preset_meta_set(cid, tok, name=name if name and name != next(p["name"] for p in lst if p["token"] == tok) else "")
        return {"ok": True, "presets": presets_pub(cid, lst)}, 200
    if act == "snap":                                    # chụp lại ảnh 1 vị trí: quay tới, chờ đứng yên, chụp
        if not any(p["token"] == tok for p in ptz_presets(i, cid)):
            return {"error": "Không còn vị trí này trong camera"}, 404
        preset_snap_start(c, i, [(tok, "goto")], gen=_ptz_bump(cid))
        return {"ok": True, "presets": presets_pub(cid, ptz_presets(i, cid))}, 200
    if act == "snapall":                                 # chụp ảnh mọi vị trí chưa có ảnh rồi quay về chỗ cũ
        lst = ptz_presets(i, cid)
        todo = [(p["token"], "goto") for p in lst if not os.path.exists(preset_thumb_path(cid, p["token"]))]
        if not todo:
            return {"ok": True, "presets": presets_pub(cid, lst)}, 200
        if hik:                                          # không đọc được vị trí: lưu chỗ đang nhìn vào preset tạm
            back = hik_tmp_set(c, i, lst)
        else:
            r = ptz_status(i)
            back = r[0] if r else None
        preset_snap_start(c, i, todo, back=back, gen=_ptz_bump(cid))
        return {"ok": True, "presets": presets_pub(cid, lst)}, 200
    gen = _ptz_bump(cid)                                 # điều khiển bằng tay: việc chụp nền (nếu có) dừng lại
    if hik:
        return hik_ptz(c, i, d, gen)
    if act == "move":
        x, y, z = _clampf(d.get("x")), _clampf(d.get("y")), _clampf(d.get("z"))
        x_, y_, z_ = x, y, z
        vel = (f'<PanTilt xmlns="{tt}" x="{x:.2f}" y="{y:.2f}"/>' if (x or y) else "") + (f'<Zoom xmlns="{tt}" x="{z:.2f}"/>' if z else "")
        body = f'<ContinuousMove xmlns="{_NS["ptz"]}"><ProfileToken>{P}</ProfileToken><Velocity>{vel}</Velocity><Timeout>PT10S</Timeout></ContinuousMove>'
    elif act == "stop":
        body = f'<Stop xmlns="{_NS["ptz"]}"><ProfileToken>{P}</ProfileToken><PanTilt>true</PanTilt><Zoom>true</Zoom></Stop>'
        # camera không làm lệnh Stop (vd. Yoosee cắt ngang): dừng bằng "quay với tốc độ 0"; nhớ để lần sau gửi thẳng
        stop0 = (f'<ContinuousMove xmlns="{_NS["ptz"]}"><ProfileToken>{P}</ProfileToken><Velocity><PanTilt xmlns="{tt}" x="0.00" y="0.00"/>'
                 + (f'<Zoom xmlns="{tt}" x="0.00"/>' if i.get("zoom") else "") + '</Velocity><Timeout>PT10S</Timeout></ContinuousMove>')
        if i.get("_stop0"):
            body = stop0
        else:
            st, _ = onvif_soap(i["_url"], body, i["_u"], i["_pw"], timeout=5)
            if st == 200:
                return {"ok": True}, 200
            i["_stop0"] = True
            ptz_store(c, i)          # nhớ qua lần khởi động lại: lần sau gửi thẳng tốc độ 0
            body = stop0
    elif act == "goto":
        body = f'<GotoPreset xmlns="{_NS["ptz"]}"><ProfileToken>{P}</ProfileToken><PresetToken>{esc_x(d.get("token"))}</PresetToken></GotoPreset>'
    elif act == "home":
        body = f'<GotoHomePosition xmlns="{_NS["ptz"]}"><ProfileToken>{P}</ProfileToken></GotoHomePosition>'
    elif act == "set":
        name = re.sub(r"\s+", " ", str(d.get("name") or "")).strip()[:24]
        if not name:
            return {"error": "Thiếu tên vị trí"}, 400
        body = f'<SetPreset xmlns="{_NS["ptz"]}"><ProfileToken>{P}</ProfileToken><PresetName>{esc_x(name)}</PresetName></SetPreset>'
    elif act == "remove":
        body = f'<RemovePreset xmlns="{_NS["ptz"]}"><ProfileToken>{P}</ProfileToken><PresetToken>{esc_x(d.get("token"))}</PresetToken></RemovePreset>'
    else:
        return {"error": "lệnh sai"}, 400
    t0 = time.time()
    st, x = onvif_soap(i["_url"], body, i["_u"], i["_pw"], timeout=5)
    if act in ("move", "stop"):   # để biết lệnh từ trang có tới camera không, camera trả lời nhanh/chậm
        log(f"PTZ {c['id']}: {act}" + (f" x={x_:.2f} y={y_:.2f} z={z_:.2f}" if act == "move" else "") + f" -> {st} ({time.time() - t0:.1f}s)")
    if st != 200:
        why = " ".join(_x(x, "Text")).strip() or str(st)
        return {"error": "Camera từ chối lệnh: " + why[:160]}, 502
    if act in ("set", "remove"):
        log(f"PTZ {c['id']}: {'lưu vị trí ' + name if act == 'set' else 'xoá vị trí ' + str(d.get('token'))}")
        lst = ptz_presets(i, cid)
        if act == "remove":
            preset_meta_set(cid, tok, drop=True)
        else:                                            # camera đang nhìn đúng chỗ vừa lưu: chụp ảnh luôn
            nt = _x1(x, "PresetToken") or next((p["token"] for p in reversed(lst) if p["name"] == name), None)
            if nt:
                preset_snap_start(c, i, [(nt, "here")], gen=gen)
        return {"ok": True, "presets": presets_pub(cid, lst)}, 200
    if act == "goto" and not os.path.exists(preset_thumb_path(cid, tok)):   # lần đầu tới vị trí chưa có ảnh: chụp khi tới nơi
        preset_snap_start(c, i, [(tok, "wait")], gen=gen)
    return {"ok": True}, 200


# ---------------- Camera Hikvision/Ezviz qua SDK riêng (hikd, cổng 8000): PTZ + chụp ảnh khi có chuyển động ----------------
# Xem docs/hik-sdk.md. MỘT tiến trình hikd cho mọi camera, JSON từng dòng qua stdin/stdout. Hai bản cùng giao thức:
# - android: HCNetSDK arm64, chạy thẳng phía Android (chroot vào gốc Android), ưu tiên nếu đã cài ở HIK_ADIR;
# - qemu: HCNetSDK x86_64 chạy bằng qemu-x86_64 (HIK_DIR), dùng khi không có bản android hoặc bản android không khởi động được.
# Mật khẩu camera chỉ đi qua stdin: không nằm trong tham số dòng lệnh, không ghi log.
HIK_DIR = "/opt/hiksdk"
HIK_QEMU = "qemu-x86_64"
HIK_AROOT = "/proc/1/root"             # gốc Android của PhoneNVR nhìn từ chroot Ubuntu
HIK_ADIR = "/data/local/phonenvr-hik"      # (đường dẫn phía Android) hikd arm64 + mọi file .so, một thư mục phẳng
HIK_NATIVE_FAILS = 2    # bản android chết/treo trước "ready" chừng này lần liền -> dùng bản qemu tới khi cctv.py khởi động lại
HIK_NATIVE_CRASHES, HIK_CRASH_WIN = 3, 3600    # đã "ready" rồi mới chết (vd lúc đăng nhập): 3 lần trong 1 giờ -> cũng dùng bản qemu
HIK_CMD = None          # None = tự chọn bản (hik_native_cmd() / hik_cmd()); test ghi đè bằng [python, fake_hikd.py]
HIK_CWD = None          # None = HIK_DIR/lib (qemu) hoặc / (android, lệnh tự cd vào HIK_ADIR)
HIK_PORT = 8000         # cổng SDK mặc định
HIK_PRESETS = 16        # số preset tối đa (camera không báo)
HIK_NOPRESET = "Camera này không cho lưu vị trí qua SDK (vd. Ezviz C6N): chỉ quay bằng tay được"
HIK_TIMEOUT = {"login": 15, "snap": 15}   # giây chờ trả lời; lệnh khác 6 giây
HIK_TIMEOUT_DEF = 6
HIK_READY_WAIT = 90     # bản qemu mất 25–45 giây mới "ready" (SDK sinh khoá RSA), bản android ~0,5 giây: lệnh chờ tới lúc đó
HIK_BACK0, HIK_BACKMAX = 5, 300           # hikd chết: chờ 5 giây, gấp đôi mỗi lần, tối đa 5 phút
HIK_RETRY = 60                            # đăng nhập lỗi: thử lại sau 1 phút
HIK_RETRY_PW = 1800                       # sai mật khẩu / tài khoản bị khoá: 30 phút (camera khoá sau vài lần sai)
HIK_TICK = 10                             # vòng kiểm hikd + camera
PTZ_PROTOS = ("auto", "onvif", "hik", "off")
HIK_E_DOWN, HIK_E_TIMEOUT = -100, -101    # mã lỗi phía cctv.py (hikd tự dùng -1..-3)
HIK_ERR = {1: "sai tên đăng nhập hoặc mật khẩu", 7: "không kết nối được camera", 10: "camera không trả lời kịp",
           23: "camera không hỗ trợ lệnh này", 153: "tài khoản bị camera khoá tạm (sai mật khẩu nhiều lần)"}
_hik_last = {}          # camera -> (lệnh, tốc độ) đang quay: stop gửi đúng lệnh đó
_hik_tmp = {}           # camera -> số preset tạm (chụp ảnh mọi vị trí)


def hik_cmd():
    lib = f"{HIK_DIR}/lib:{HIK_DIR}/lib/HCNetSDKCom:{HIK_DIR}/x86libs"
    return [HIK_QEMU, "-L", "/usr/x86_64-linux-gnu", "-E", f"LD_LIBRARY_PATH={lib}", HIK_DIR + "/hikd"]


def hik_native_cmd():
    d = shlex.quote(HIK_ADIR)
    # exec: PID của Popen chính là hikd (dừng/giết theo PID)
    return ["chroot", HIK_AROOT, "/system/bin/sh", "-c", f"cd {d} && LD_LIBRARY_PATH={d} exec ./hikd"]


def hik_native_installed():
    return os.path.exists(HIK_AROOT + HIK_ADIR + "/hikd")


def hik_usable():
    """(True, "") hoặc (False, lý do tiếng Việt)."""
    if HIK_CMD or hik_native_installed():
        return True, ""
    if not os.path.exists(HIK_DIR + "/hikd"):
        return False, f"chưa cài SDK Hikvision ({HIK_AROOT}{HIK_ADIR}/hikd hoặc {HIK_DIR}/hikd)"
    if not shutil.which(HIK_QEMU):
        return False, f"thiếu {HIK_QEMU} (cài gói qemu-user)"
    return True, ""


def ptz_proto_of(c):
    return c.get("ptz_proto") if c.get("ptz_proto") in PTZ_PROTOS else "auto"


def sdk_port_of(c):
    try:
        p = int(c.get("sdk_port") or HIK_PORT)
    except (TypeError, ValueError):
        return HIK_PORT
    return p if 0 < p < 65536 else HIK_PORT


def snap_q_of(c):
    """Chất lượng ảnh chuyển động: 0 cao nhất (mặc định) / 1 tốt: khung luồng chính do PhoneNVR nén (-q:v 2 / 5);
    2 thường: ảnh camera tự chụp qua SDK (nhanh hơn ~3–5 giây nhưng nén mạnh, camera bỏ qua mức chất lượng xin)."""
    q = c.get("snap_q", 0)
    return q if q in (0, 1, 2) and not isinstance(q, bool) else 0


def snap_gap_of(c):
    try:
        return max(3, min(300, int(c.get("snap_gap") or 10)))
    except (TypeError, ValueError):
        return 10


def hik_needed(c):
    """Camera cần hikd: PTZ qua SDK (đặt tay hoặc tự dò ra) hoặc bật chụp ảnh khi có chuyển động."""
    if c.get("enabled", True) is False:
        return False
    p = ptz_proto_of(c)
    return bool(c.get("snap_motion")) or p == "hik" or (p == "auto" and (ptz_stored(c) or {}).get("proto") == "hik")


def hik_sig(c):
    """Đổi link (địa chỉ/tài khoản/mật khẩu) hoặc cổng SDK -> đăng nhập lại. Chỉ giữ băm, không giữ mật khẩu."""
    return hashlib.sha256(f"{c.get('url', '')}|{sdk_port_of(c)}".encode()).hexdigest()[:16]


def hik_err_text(r):
    e = r.get("err")
    if isinstance(e, int) and e < 0:             # lỗi phía hikd/cctv.py (không chạy, không trả lời, thiếu tham số…)
        return str(r.get("msg") or "hikd lỗi")
    t = HIK_ERR.get(e) or str(r.get("msg") or "lỗi không rõ")
    return f"{t} (mã SDK {e})"


class Hik:
    """Giữ tiến trình hikd: bật khi có camera cần, tự bật lại khi chết, đăng nhập/arm từng camera, nhận tin chuyển động."""

    def __init__(self):
        self.lock = threading.RLock()
        self.wlock = threading.Lock()
        self.proc = None
        self.pend = {}          # id yêu cầu -> [Event, trả lời, tiến trình]
        self.nid = 0
        self.devs = {}          # camera -> {"sig", "ok", "why", "info", "online", "armed", "retry"}
        self.dlocks = {}
        self.conf = {}          # camera -> cấu hình (cho tin chuyển động, che mật khẩu trong stderr)
        self.hold = {}          # camera -> hạn: đang dò tự động, đừng đăng xuất
        self.fails = 0
        self.next_start = 0.0
        self.started = 0.0
        self.tmo = 0            # số lần liền hikd không trả lời
        self.nfails = 0         # số lần liền bản android hỏng trước "ready"
        self.ncrash = []        # các lúc bản android chết sau "ready" (trong HIK_CRASH_WIN)
        self.no_native = False  # đã bỏ bản android, dùng qemu
        self.ver = ""
        self.alarm_log = {}

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        with self.lock:
            if self.alive():
                return True, ""
            ok, why = hik_usable()
            if not ok:
                if self.ver != "-" + why:             # ghi log 1 lần
                    self.ver = "-" + why
                    log(f"hikd: không dùng được: {why}")
                return False, why
            wait = self.next_start - time.time()
            if wait > 0:
                return False, f"hikd vừa dừng bất thường, tự bật lại sau {int(wait) + 1} giây"
            native = not HIK_CMD and not self.no_native and hik_native_installed()
            try:
                p = subprocess.Popen(HIK_CMD or (hik_native_cmd() if native else hik_cmd()),
                                     cwd=HIK_CWD or ("/" if native else HIK_DIR + "/lib"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1)
            except OSError as e:
                if native:
                    self._native_failed()
                self._backoff()
                log(f"hikd: không chạy được ({e})")
                return False, f"không chạy được hikd: {e}"
            self.proc, self.started, self.tmo = p, time.time(), 0
            p.rdy = threading.Event()          # hikd này đã báo "ready" (hoặc đã chết): thôi chờ
            p.was_ready, p.native, p.timer = False, native, None
            if native:                          # treo mà không "ready": giết, tính là một lần hỏng
                p.timer = threading.Timer(HIK_READY_WAIT, self._ready_overdue, (p,))
                p.timer.daemon = True
                p.timer.start()
            self.devs.clear()
            threading.Thread(target=self._reader, args=(p,), daemon=True).start()
            threading.Thread(target=self._stderr, args=(p,), daemon=True).start()
            log(f"hikd: bật (pid {p.pid}, bản {'android' if native else 'qemu'})")
            return True, ""

    def _ready_overdue(self, p):
        with self.lock:
            if self.proc is not p or p.was_ready or p.poll() is not None:
                return
            log(f"hikd: bản Android không sẵn sàng sau {HIK_READY_WAIT:g} giây, dừng")
            p.kill()

    def _native_failed(self, was_ready=False):
        """Bản android hỏng (chết/treo trước "ready", hoặc chết bất thường sau "ready"): nhiều lần thì quay về qemu nếu có."""
        if was_ready:
            now = time.time()
            self.ncrash = [t for t in self.ncrash if now - t < HIK_CRASH_WIN] + [now]
            bad, why = len(self.ncrash) >= HIK_NATIVE_CRASHES, f"chết {len(self.ncrash)} lần trong {HIK_CRASH_WIN // 60} phút"
        else:
            self.nfails += 1
            bad, why = self.nfails >= HIK_NATIVE_FAILS, "không chạy được"
        if bad and os.path.exists(HIK_DIR + "/hikd") and shutil.which(HIK_QEMU):
            self.no_native = True
            log(f"hikd: bản Android {why}, quay về bản qemu")

    def _backoff(self):
        if time.time() - self.started > 300:     # chạy ổn lâu rồi mới chết: tính lại từ đầu
            self.fails = 0
        self.fails += 1
        d = min(HIK_BACKMAX, HIK_BACK0 * 2 ** (self.fails - 1))
        self.next_start = time.time() + d
        return d

    def stop(self, why=""):
        with self.lock:
            p = self.proc
            if not p:
                return
            self.proc = None
            self.devs.clear()
        try:
            p.stdin.close()                       # EOF: hikd đăng xuất hết rồi thoát
        except OSError:
            pass
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        log("hikd: tắt" + (f" ({why})" if why else ""))

    def _reader(self, p):
        try:
            for line in p.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if "id" in msg:
                    with self.lock:
                        w = self.pend.pop(msg["id"], None)
                    if w:
                        w[1] = msg
                        w[0].set()
                else:
                    if msg.get("ev") == "ready" and hasattr(p, "rdy"):
                        p.was_ready = True
                        if p.native:
                            self.nfails = 0
                        if p.timer:
                            p.timer.cancel()
                        p.rdy.set()
                    try:
                        self._event(msg)
                    except Exception as e:  # noqa
                        log(f"hikd: lỗi xử lý tin {msg.get('ev')}: {e}")
        except (OSError, ValueError):
            pass
        rc = p.wait()
        if hasattr(p, "rdy"):
            p.rdy.set()                            # lệnh đang chờ "ready" thấy ngay là hikd đã dừng
            if p.timer:
                p.timer.cancel()
        with self.lock:
            for k in [k for k, w in self.pend.items() if w[2] is p]:
                self.pend.pop(k)[0].set()          # trả lời None: "hikd đã dừng"
            if self.proc is not p:                # tắt chủ động (stop) hoặc đã thay tiến trình khác
                return
            self.proc = None
            self.devs.clear()
            ran = time.time() - self.started
            d = self._backoff()
        log(f"hikd: chết (mã {rc}) sau {int(ran)} giây, bật lại sau {d:g} giây")
        if getattr(p, "native", False):
            self._native_failed(p.was_ready)

    def _stderr(self, p):
        n = 0
        try:
            for line in p.stderr:
                line = re.sub(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (?:hikd: )?", "", line.strip())   # hikd tự ghi giờ: bỏ, log() đã có
                if not line or n >= 30:            # tối đa 30 dòng mỗi lần chạy: khỏi đầy log
                    continue
                n += 1
                for c in list(self.conf.values()):  # phòng xa: che mật khẩu nếu lỡ lọt ra stderr
                    pw = split_url(c.get("url", ""))[1]
                    if pw:
                        line = line.replace(pw, "***")
                log("hikd: " + mask(line)[:200])
        except (OSError, ValueError):
            pass

    def req(self, op, timeout=None, **kw):
        """Gửi 1 yêu cầu, chờ trả lời: {"ok": True, ...} hoặc {"ok": False, "err", "msg"} (err < 0: lỗi phía hikd)."""
        if op != "snap" or not getattr(self.proc, "native", False):
            return self._req(op, timeout, **kw)
        # bản android không thấy thư mục của chroot Ubuntu: cho ghi ảnh vào HIK_ADIR rồi chuyển về
        name = f"{HIK_ADIR}/.snap-{secrets.token_hex(6)}.jpg"
        out, stage = kw["out"], HIK_AROOT + name
        try:
            r = self._req(op, timeout, **dict(kw, out=name))
            if r.get("ok"):
                shutil.move(stage, out)
            return r
        except OSError as e:
            return {"ok": False, "err": -3, "msg": f"không lấy được ảnh từ phía Android: {e}"}
        finally:
            for f in (stage, stage + ".part"):
                try:
                    os.remove(f)
                except OSError:
                    pass

    def _req(self, op, timeout=None, **kw):
        with self.lock:
            p = self.proc
            if not p or p.poll() is not None:
                return {"ok": False, "err": HIK_E_DOWN, "msg": "hikd không chạy"}
            self.nid += 1
            rid = self.nid
            rdy = getattr(p, "rdy", None)
        if rdy and not rdy.wait(HIK_READY_WAIT):           # đang khởi động: chưa tính là "không trả lời"
            return {"ok": False, "err": HIK_E_DOWN, "msg": "hikd đang khởi động, thử lại sau ít phút"}
        with self.lock:
            if p.poll() is not None:
                return {"ok": False, "err": HIK_E_DOWN, "msg": "hikd đã dừng"}
            w = [threading.Event(), None, p]
            self.pend[rid] = w
        try:
            with self.wlock:
                p.stdin.write(json.dumps({"id": rid, "op": op, **kw}, ensure_ascii=False) + "\n")
                p.stdin.flush()
        except (OSError, ValueError):
            with self.lock:
                self.pend.pop(rid, None)
            return {"ok": False, "err": HIK_E_DOWN, "msg": "hikd không nhận lệnh"}
        t = timeout or HIK_TIMEOUT.get(op, HIK_TIMEOUT_DEF)
        if not w[0].wait(t):
            with self.lock:
                self.pend.pop(rid, None)
                self.tmo += 1
                hung = self.tmo >= 3 and self.proc is p
            if hung:                               # 3 lần liền không trả lời: coi như treo, giết để bật lại
                log("hikd: không trả lời 3 lần liền, khởi động lại")
                p.kill()
            return {"ok": False, "err": HIK_E_TIMEOUT, "msg": f"hikd không trả lời sau {t:g} giây"}
        self.tmo = 0
        return w[1] or {"ok": False, "err": HIK_E_DOWN, "msg": "hikd đã dừng"}

    def ensure(self, c, force=False, hold=False):
        """Bật hikd nếu cần và đăng nhập camera (nếu chưa, hoặc link/cổng đổi) -> (ok, lý do)."""
        cid = c["id"]
        with self.lock:
            dl = self.dlocks.setdefault(cid, threading.Lock())
            if hold:
                self.hold[cid] = time.time() + 60
        with dl:
            ok, why = self.start()
            if not ok:
                return False, why
            sig = hik_sig(c)
            self.conf[cid] = c
            d = self.devs.get(cid)
            if d and d["sig"] == sig:
                if d["ok"]:
                    return True, ""
                if time.time() < d.get("retry", 0) and not force:
                    return False, d["why"]
            if d and d["sig"] != sig and d["ok"]:
                self.req("logout", dev=cid)
                log(f"SDK {cid}: đổi link/cổng, đăng nhập lại")
            user, pw, _, _ = split_url(c.get("url", ""))
            t0 = time.time()
            r = self.req("login", dev=cid, host=host_of(c) or "", port=sdk_port_of(c), user=user or "admin", pw=pw or "")
            if r.get("ok"):
                info = {k: r.get(k) for k in ("model", "serial", "fw", "chans", "start_chan", "disks")}
                self.devs[cid] = {"sig": sig, "ok": True, "why": "", "info": info, "online": True, "armed": False}
                log(f"SDK {cid}: đăng nhập ok ({info.get('model') or '?'}, fw {info.get('fw') or '?'}, {time.time() - t0:.1f}s)")
                return True, ""
            why = "đăng nhập SDK lỗi: " + hik_err_text(r)
            same = d and d["sig"] == sig and d.get("why") == why
            self.devs[cid] = {"sig": sig, "ok": False, "why": why, "err": r.get("err"),
                              "retry": time.time() + (HIK_RETRY_PW if r.get("err") in (1, 153) else HIK_RETRY)}
            if not same:
                log(f"SDK {cid}: {why}")
            return False, why

    def logout(self, cid, why=""):
        d = self.devs.pop(cid, None)
        self.conf.pop(cid, None)
        if d and d.get("ok") and self.alive():
            self.req("logout", dev=cid)
            log(f"SDK {cid}: đăng xuất" + (f" ({why})" if why else ""))

    def sync(self, lst=None):
        """Khớp hikd với cấu hình: đăng nhập/arm camera cần, đăng xuất camera thôi dùng, tắt hikd khi không còn ai."""
        lst = [c for c in (cams() if lst is None else lst) if hik_needed(c)]
        need = {c["id"]: c for c in lst}
        now = time.time()
        held = {k for k, t in self.hold.items() if t > now}
        for k in [k for k, t in self.hold.items() if t <= now]:
            self.hold.pop(k, None)
        for cid in list(self.devs):
            if cid not in need and cid not in held:
                self.logout(cid, "không còn dùng SDK")
        if not need:
            if self.alive() and not held:
                self.stop("không còn camera nào dùng SDK")
            return
        for c in lst:
            ok, _ = self.ensure(c)
            d = self.devs.get(c["id"])
            want = bool(c.get("snap_motion"))
            if ok and d and d.get("armed") != want and not (now < d.get("arm_retry", 0)):
                r = self.req("arm" if want else "disarm", dev=c["id"])
                if r.get("ok"):
                    d["armed"] = want
                    log(f"SDK {c['id']}: {'bật' if want else 'tắt'} nhận báo chuyển động")
                else:
                    d["arm_retry"] = now + HIK_RETRY
                    log(f"SDK {c['id']}: {'arm' if want else 'disarm'} lỗi: {hik_err_text(r)}")

    def _event(self, msg):
        ev, cid = msg.get("ev"), str(msg.get("dev") or "")
        if ev == "ready":
            self.ver = str(msg.get("ver") or "")
            log(f"hikd: sẵn sàng (SDK {self.ver or '?'})")
        elif ev == "motion":
            c = self.conf.get(cid)
            if c and c.get("snap_motion"):
                snap_motion_ev(c, msg.get("t"))
        elif ev in ("offline", "online"):
            d = self.devs.get(cid)
            if d and d.get("online", True) != (ev == "online"):
                d["online"] = ev == "online"
                log(f"SDK {cid}: camera " + ("có lại kết nối" if ev == "online" else "mất kết nối (SDK tự kết nối lại)"))
        elif ev == "alarm":
            k = (cid, msg.get("type"))
            if time.time() - self.alarm_log.get(k, 0) > 600:   # cùng loại: tối đa 1 dòng/10 phút
                self.alarm_log[k] = time.time()
                log(f"SDK {cid}: báo động loại {msg.get('type')}")

    def public(self, c):
        """Cho /api/status: None nếu camera không dùng SDK, không thì {"ok", "why"} (+ "model")."""
        cid = c["id"]
        d = self.devs.get(cid)
        if not d and not hik_needed(c):
            return None
        ok, why = hik_usable()
        if not ok:
            return {"ok": False, "why": why}
        if not self.alive():
            w = self.next_start - time.time()
            return {"ok": False, "why": f"hikd đang chờ bật lại ({int(w) + 1} giây)" if w > 0 else "hikd chưa chạy"}
        if not d:
            return {"ok": False, "why": "chưa đăng nhập SDK"}
        if not d["ok"]:
            return {"ok": False, "why": d["why"]}
        out = {"ok": bool(d.get("online", True)), "why": "" if d.get("online", True) else "camera mất kết nối (SDK đang tự kết nối lại)"}
        if (d.get("info") or {}).get("model"):
            out["model"] = d["info"]["model"]
        out["hikd"] = "android" if getattr(self.proc, "native", False) else "qemu"
        return out


HIK = Hik()


def hik_req(c, op, **kw):
    """Yêu cầu tới camera qua hikd (tự bật hikd + đăng nhập nếu cần)."""
    ok, why = HIK.ensure(c)
    if not ok:
        return {"ok": False, "err": HIK_E_DOWN, "msg": why}
    r = HIK.req(op, dev=c["id"], **kw)
    if r.get("err") == -2:                       # hikd báo "chưa đăng nhập" (lệch trạng thái): đăng nhập lại, thử 1 lần nữa
        HIK.devs.pop(c["id"], None)
        ok, why = HIK.ensure(c)
        r = HIK.req(op, dev=c["id"], **kw) if ok else {"ok": False, "err": HIK_E_DOWN, "msg": why}
    return r


def hik_detect(c):
    """Dò PTZ qua SDK: None nếu camera không mở cổng SDK; không thì thông tin PTZ (ok hoặc lý do)."""
    host, port = host_of(c), sdk_port_of(c)
    if not host or not port_open(host, port, timeout=1.0):
        return None
    ok, why = HIK.ensure(c, force=True, hold=True)
    if not ok:
        d = HIK.devs.get(c["id"])
        cam_side = bool(d and not d.get("ok") and d.get("err") not in (HIK_E_DOWN, HIK_E_TIMEOUT)) or not hik_usable()[0]
        return {"ok": False, "why": f"SDK cổng {port}: {why}"} | ({} if cam_side else {"_slow": True})   # lỗi phía hikd: thử lại sau 1 phút
    return {"ok": True, "proto": "hik", "pan_tilt": True, "zoom": False, "home": False, "max_presets": HIK_PRESETS}


def hik_presets(cid):
    """Danh sách preset của camera SDK (lưu trên PhoneNVR): [{"token": "<số>", "name"}]."""
    out = []
    for p in preset_meta(cid or "").get("hik") or []:
        if isinstance(p, dict) and str(p.get("token", "")).isdigit():
            out.append({"token": str(p["token"]), "name": str(p.get("name") or p["token"])})
    return out


def hik_presets_save(cid, lst):
    with _preset_lock:
        d = load(PRESET_F, {})
        m = d.setdefault(cid, {})
        if lst:
            m["hik"] = [{"token": p["token"], "name": p["name"]} for p in lst]
        else:
            m.pop("hik", None)
        if not m:
            d.pop(cid, None)
        save(PRESET_F, d)


def hik_tmp_set(c, i, lst):
    """Lưu chỗ camera đang nhìn vào preset tạm (số trống cao nhất) -> số đó, None nếu không được."""
    used = {int(p["token"]) for p in lst}
    n = next((k for k in range(int(i.get("max_presets") or HIK_PRESETS), 0, -1) if k not in used), None)
    if n and hik_req(c, "preset", act="set", n=n).get("ok"):
        _hik_tmp[c["id"]] = n
        return n
    return None


def hik_speed(v):
    return max(1, min(7, 1 + round(abs(v) * 6)))


def hik_dir(x, y, z):
    """x, y, z (-1..1) -> (lệnh, tốc độ 1–7). 8 hướng: trục nhỏ tính khi ≥ 0.3 lần trục lớn. Không quay/zoom -> (None, 0)."""
    m = max(abs(x), abs(y))
    if m >= 0.01:
        h = ("right" if x > 0 else "left") if abs(x) >= 0.3 * m else ""
        v = ("up" if y > 0 else "down") if abs(y) >= 0.3 * m else ""
        return v + h, hik_speed(m)
    if abs(z) >= 0.01:
        return ("zoomin" if z > 0 else "zoomout"), hik_speed(z)
    return None, 0


def hik_ptz(c, i, d, gen):
    """move/stop/goto/home/set/remove cho camera PTZ qua SDK (rename/snap/snapall dùng chung với ONVIF trong ptz_cmd)."""
    cid, act, tok = c["id"], d.get("act"), str(d.get("token") or "")
    fail = lambda r: ({"error": "Camera từ chối lệnh: " + hik_err_text(r)[:160]}, 502)
    res = lambda r: "ok" if r.get("ok") else f"lỗi {r.get('err')}"
    t0 = time.time()
    if act == "move":
        x, y, z = _clampf(d.get("x")), _clampf(d.get("y")), _clampf(d.get("z"))
        cmd, sp = hik_dir(x, y, z)
        if cmd:
            r = hik_req(c, "ptz", cmd=cmd, stop=0, speed=sp)
            if r.get("ok"):
                _hik_last[cid] = (cmd, sp)
            log(f"PTZ {cid}: move x={x:.2f} y={y:.2f} z={z:.2f} ({cmd} {sp}) -> {res(r)} ({time.time() - t0:.1f}s)")
            return ({"ok": True}, 200) if r.get("ok") else fail(r)
        act = "stop"                                  # tốc độ 0: dừng
    if act == "stop":
        cmd, sp = _hik_last.pop(cid, ("up", 1))
        r = hik_req(c, "ptz", cmd=cmd, stop=1, speed=sp)
        log(f"PTZ {cid}: stop ({cmd}) -> {res(r)} ({time.time() - t0:.1f}s)")
        return ({"ok": True}, 200) if r.get("ok") else fail(r)
    if act == "home":
        return {"error": "Camera này không có vị trí gốc"}, 400
    lst = hik_presets(cid)
    if act == "goto":
        if not any(p["token"] == tok for p in lst):
            return {"error": "Không còn vị trí này trong camera"}, 404
        r = hik_req(c, "preset", act="goto", n=int(tok))
        if not r.get("ok"):
            return fail(r)
        if not os.path.exists(preset_thumb_path(cid, tok)):   # lần đầu tới vị trí chưa có ảnh: chụp khi tới nơi
            preset_snap_start(c, i, [(tok, "wait")], gen=gen)
        return {"ok": True}, 200
    if act == "set":
        name = re.sub(r"\s+", " ", str(d.get("name") or "")).strip()[:24]
        if not name:
            return {"error": "Thiếu tên vị trí"}, 400
        if i.get("max_presets") == 0:
            return {"error": HIK_NOPRESET, "max_presets": 0}, 400
        used = {p["token"] for p in lst} | ({str(_hik_tmp[cid])} if cid in _hik_tmp else set())
        mx = int(i.get("max_presets") or HIK_PRESETS)
        n = next((k for k in range(1, mx + 1) if str(k) not in used), None)
        if not n:
            return {"error": f"Đã đủ {mx} vị trí, xoá bớt rồi lưu lại"}, 400
        r = hik_req(c, "preset", act="set", n=n)
        if not r.get("ok") and r.get("err") in (11, 23) and not lst:   # camera không có preset (Ezviz C6N: lỗi 11): nhớ lại, ẩn nút lưu
            i["max_presets"] = 0
            ptz_store(c, i)
            log(f"PTZ {cid}: camera không cho lưu vị trí qua SDK (mã {r.get('err')}), ẩn phần vị trí")
            return {"error": HIK_NOPRESET, "presets": [], "max_presets": 0}, 400
        if not r.get("ok"):
            return fail(r)
        preset_meta_set(cid, str(n), drop=True)       # bỏ ảnh/tên cũ của số này (nếu có)
        lst.append({"token": str(n), "name": name})
        hik_presets_save(cid, lst)
        log(f"PTZ {cid}: lưu vị trí {name} (số {n})")
        preset_snap_start(c, i, [(str(n), "here")], gen=gen)   # camera đang nhìn đúng chỗ vừa lưu: chụp ảnh luôn
        return {"ok": True, "presets": presets_pub(cid, lst)}, 200
    if act == "remove":
        if not any(p["token"] == tok for p in lst):
            return {"error": "Không còn vị trí này trong camera"}, 404
        r = hik_req(c, "preset", act="clear", n=int(tok))
        if not r.get("ok"):
            return fail(r)
        lst = [p for p in lst if p["token"] != tok]
        hik_presets_save(cid, lst)
        preset_meta_set(cid, tok, drop=True)
        log(f"PTZ {cid}: xoá vị trí {tok}")
        return {"ok": True, "presets": presets_pub(cid, lst)}, 200
    return {"error": "lệnh sai"}, 400


def hik_loop():
    """Nền: giữ hikd khớp cấu hình, ghi log gộp ảnh chuyển động, dọn ảnh mỗi giờ."""
    time.sleep(15)
    last_clean = 0
    while True:
        try:
            HIK.sync()
        except Exception as e:  # noqa
            log(f"hikd: lỗi kiểm camera: {e}")
        try:
            snap_flush()
            if time.time() - last_clean > 3600:
                last_clean = time.time()
                snap_clean()
        except Exception as e:  # noqa
            log(f"ảnh chuyển động: lỗi dọn: {e}")
        time.sleep(HIK_TICK)


# ----- Ảnh chuyển động (camera SDK báo chuyển động -> chụp ảnh JPEG từ camera) -----
# /srv/phonenvr-snaps/<id>/<ngày>/<HHMMSS>.jpg + index.json [{"t", "f"}]. Ảnh camera thật: không commit, không sao lưu ra ngoài.
SNAPS = "/srv/phonenvr-snaps"
SNAP_DAY_MAX = 3000          # ảnh/camera/ngày
SNAP_BURST_END = 120         # 2 phút không có ảnh mới: hết một đợt chuyển động (ghi 1 dòng log)
SNAP_ID_RE = re.compile(r"^[a-z0-9_]+$")
SNAP_F_RE = re.compile(r"^\d{6}(?:_\d+)?\.jpg$")
_snap_lock = threading.Lock()
_snap_st = {}                # camera -> {"last", "day", "today", "last_ok", "busy", "full", "burst"}


def snap_index(cid, day):
    x = load(os.path.join(SNAPS, cid, day, "index.json"), [])
    return x if isinstance(x, list) else []


def _snap_day(cid, day):
    """Trạng thái chụp của camera, đếm lại số ảnh khi sang ngày (gọi khi giữ _snap_lock)."""
    st = _snap_st.setdefault(cid, {"last": 0})
    if st.get("day") != day:
        idx = snap_index(cid, day)
        st.update(day=day, today=len(idx), full=False)
        if idx:
            st["last_ok"] = idx[-1].get("t")
    return st


def snap_motion_ev(c, t=None):
    """Tin chuyển động -> chụp nếu đã qua snap_gap từ ảnh trước và chưa đủ ảnh trong ngày. True nếu bắt đầu chụp."""
    cid, now = c["id"], time.time()
    with _snap_lock:
        st = _snap_day(cid, _day_of(now))
        if st.get("busy") or now - st.get("last", 0) < snap_gap_of(c):
            return False
        if st["today"] >= SNAP_DAY_MAX:
            if not st.get("full"):
                st["full"] = True
                log(f"ảnh chuyển động {cid}: đã đủ {SNAP_DAY_MAX} ảnh hôm nay, ngừng chụp tới mai")
            return False
        st["last"], st["busy"] = now, True
    threading.Thread(target=snap_take, args=(c, now), daemon=True).start()
    return True


def snap_take(c, now):
    cid, dt = c["id"], datetime.fromtimestamp(now)
    day = dt.strftime("%Y-%m-%d")
    d = os.path.join(SNAPS, cid, day)
    ok, err = False, ""
    try:
        os.makedirs(d, exist_ok=True)
        base = dt.strftime("%H%M%S")
        f, k = base + ".jpg", 1
        while os.path.exists(os.path.join(d, f)):    # trùng giây: thêm hậu tố
            f, k = f"{base}_{k}.jpg", k + 1
        tmp = os.path.join(d, ".tmp-" + f)
        q = snap_q_of(c)
        if q < 2 and grab_main(c, tmp, 2 if q == 0 else 5):   # cao nhất/tốt: khung luồng chính (nét hơn hẳn ảnh camera tự nén)
            r = {"ok": True}
        else:                                                   # thường, hoặc không lấy được luồng: ảnh camera chụp (nhanh ~1 giây)
            r = HIK.req("snap", dev=cid, out=tmp, q=q)
        if r.get("ok") and os.path.exists(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, os.path.join(d, f))
            with _snap_lock:
                idx = snap_index(cid, day)
                idx.append({"t": int(now), "f": f})
                save(os.path.join(d, "index.json"), idx)   # ghi file tạm rồi rename
                st = _snap_day(cid, day)
                if st.get("day") == day and len(idx) > st["today"]:
                    st["today"] = len(idx)
                st["last_ok"] = int(now)
            ok = True
        else:
            err = hik_err_text(r) if not r.get("ok") else "ảnh rỗng"
            try:
                os.remove(tmp)
            except OSError:
                pass
    except OSError as e:
        err = str(e)
    finally:
        with _snap_lock:
            st = _snap_st.setdefault(cid, {"last": 0})
            st["busy"] = False
            b = st.get("burst") or {"n": 0, "fail": 0, "t0": now, "t1": now, "err": ""}
            b["t1"] = now
            if ok:
                b["n"] += 1
            else:
                b["fail"] += 1
                b["err"] = err
            st["burst"] = b


def snap_flush(force=False):
    """Ghi 1 dòng log cho mỗi đợt chuyển động đã xong (không log từng ảnh)."""
    now = time.time()
    with _snap_lock:
        done = [(cid, st.pop("burst")) for cid, st in _snap_st.items()
                if st.get("burst") and not st.get("busy") and (force or now - st["burst"]["t1"] > SNAP_BURST_END)]
    for cid, b in done:
        t0, t1 = datetime.fromtimestamp(b["t0"]), datetime.fromtimestamp(b["t1"])
        log(f"ảnh chuyển động {cid}: {b['n']} ảnh {t0:%H:%M}–{t1:%H:%M}" + (f", {b['fail']} lần chụp lỗi ({b['err']})" if b["fail"] else ""))


def snap_public(c):
    """Cho /api/status: {"on", "last", "today"}."""
    if live_on(c):                                 # ảnh do livedet.py ghi: đếm thẳng từ index
        idx = snap_index(c["id"], _day_of(time.time()))
        return {"on": True, "live": True, "last": idx[-1].get("t") if idx else None, "today": len(idx)}
    with _snap_lock:
        st = _snap_day(c["id"], _day_of(time.time()))
        return {"on": bool(c.get("snap_motion")), "last": st.get("last_ok"), "today": st.get("today", 0)}


def snap_days(cid):
    """[{"day", "n"}] mới nhất trước."""
    root = os.path.join(SNAPS, cid or "")
    if not SNAP_ID_RE.match(cid or "") or not os.path.isdir(root):
        return []
    out = []
    for x in sorted(os.listdir(root), reverse=True):
        if DAY_RE.match(x) and os.path.isdir(os.path.join(root, x)):
            n = sum(1 for f in os.listdir(os.path.join(root, x)) if SNAP_F_RE.match(f))
            if n:
                out.append({"day": x, "n": n})
    return out


def snap_items(cid, day):
    """[{"t", "url"[, "p": 1]}] mới nhất trước. Ảnh không có trong index.json (index hỏng) lấy giờ theo file.
    "p": 1 = ảnh có người do livedet.py chụp (trang Sự kiện lọc "Có người" / "Chuyển động")."""
    d = os.path.join(SNAPS, cid or "", day or "")
    if not SNAP_ID_RE.match(cid or "") or not DAY_RE.match(day or "") or not os.path.isdir(d):
        return []
    files = {f for f in os.listdir(d) if SNAP_F_RE.match(f)}
    out, seen = [], set()
    for e in snap_index(cid, day):
        f = e.get("f") if isinstance(e, dict) else None
        if f in files and f not in seen:
            seen.add(f)
            out.append({"t": int(e.get("t") or 0), "f": f, "p": 1 if e.get("p") else 0})
    for f in files - seen:
        try:
            out.append({"t": int(os.path.getmtime(os.path.join(d, f))), "f": f})
        except OSError:
            pass
    out.sort(key=lambda x: (x["t"], x["f"]), reverse=True)
    return [{"t": x["t"], "url": f"/snap/{cid}/{day}/{x['f']}", **({"p": 1} if x.get("p") else {})} for x in out]


def snap_delete(d):
    cid, day = str(d.get("cam") or ""), str(d.get("day") or "")
    if not SNAP_ID_RE.match(cid) or not DAY_RE.match(day):
        return {"error": "Camera hoặc ngày không hợp lệ"}, 400
    p = os.path.join(SNAPS, cid, day)
    if not os.path.isdir(p):
        return {"error": "Không có ảnh ngày này"}, 404
    n = sum(1 for f in os.listdir(p) if SNAP_F_RE.match(f))
    shutil.rmtree(p, ignore_errors=True)
    with _snap_lock:
        if (_snap_st.get(cid) or {}).get("day") == day:
            _snap_st[cid]["day"] = None              # đếm lại
    log(f"xoá ảnh chuyển động {cid} ngày {day} ({n} ảnh)")
    return {"ok": True}, 200


def snap_clean(now=None):
    """Giữ snap_days ngày (tính cả hôm nay), tổng không quá snap_max_mb: xoá ngày cũ nhất trước (không xoá hôm nay).
    -> [(camera, ngày)] đã xoá."""
    s = settings()
    keep = max(1, min(60, int(s.get("snap_days") or 7)))
    maxb = max(100, min(20000, int(s.get("snap_max_mb") or 2048))) * 1024 * 1024
    today = datetime.fromtimestamp(now or time.time()).date()
    cut, tday = (today - timedelta(days=keep - 1)).isoformat(), today.isoformat()
    if not os.path.isdir(SNAPS):
        return []
    days_ = []
    for cid in os.listdir(SNAPS):
        root = os.path.join(SNAPS, cid)
        if SNAP_ID_RE.match(cid) and os.path.isdir(root):
            for x in os.listdir(root):
                if DAY_RE.match(x) and os.path.isdir(os.path.join(root, x)):
                    days_.append((x, cid, _dir_bytes(os.path.join(root, x))))
    days_.sort()
    gone, freed, total = [], 0, sum(b for _, _, b in days_)
    for x, cid, b in days_:
        if x < cut or (total > maxb and x < tday):
            shutil.rmtree(os.path.join(SNAPS, cid, x), ignore_errors=True)
            gone.append((cid, x))
            total -= b
            freed += b
    if gone:
        with _snap_lock:
            for cid, x in gone:
                if (_snap_st.get(cid) or {}).get("day") == x:
                    _snap_st[cid]["day"] = None
        log(f"dọn ảnh chuyển động: xoá {len(gone)} ngày-camera ({freed / 1048576:.0f} MB), còn {total / 1048576:.0f} MB")
    return gone


def onvif_soap(url, body, user=None, pw=None, timeout=6, hdr=""):
    """hdr: thêm vào <s:Header> (vd. WS-Addressing cho PullMessages)."""
    sec = ""
    if user is not None:
        nonce = os.urandom(16)
        created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        dig = base64.b64encode(hashlib.sha1(nonce + created.encode() + (pw or "").encode()).digest()).decode()
        esc = lambda s: (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        sec = ('<Security xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
               f'<UsernameToken><Username>{esc(user)}</Username>'
               '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
               f'{dig}</Password><Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-soap-message-security-1.0#Base64Binary">'
               f'{base64.b64encode(nonce).decode()}</Nonce>'
               f'<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{created}</Created>'
               '</UsernameToken></Security>')
    env = f'<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="{_NS["s"]}">{"<s:Header>" + sec + hdr + "</s:Header>" if sec or hdr else ""}<s:Body>{body}</s:Body></s:Envelope>'
    req = urllib.request.Request(url, env.encode(), {"Content-Type": "application/soap+xml; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except Exception as e:  # noqa
        return None, str(e)


def _x(xml, name):
    return re.findall(rf"<(?:\w+:)?{name}\b[^>]*>(.*?)</(?:\w+:)?{name}>", xml or "", re.S)


def _x1(xml, name):
    v = _x(xml, name)
    return v[0].strip() if v else None


ONVIF_SCAN_MAX = 5000


def port_ranges(txt):
    """'33000-34000, 8999' -> danh sách cổng (bỏ trùng). Sai cú pháp / quá ONVIF_SCAN_MAX cổng -> ValueError."""
    out, seen = [], set()
    for part in re.split(r"[,;\s]+", str(txt or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,5})(?:-(\d{1,5}))?", part)
        if not m:
            raise ValueError(f"'{part}' không phải cổng hay dải cổng (vd. 33000-34000)")
        a, b = sorted((int(m.group(1)), int(m.group(2) or m.group(1))))
        if a < 1 or b > 65535:
            raise ValueError(f"'{part}': cổng phải từ 1 đến 65535")
        for p in range(a, b + 1):
            if p not in seen:
                seen.add(p); out.append(p)
        if len(out) > ONVIF_SCAN_MAX:
            raise ValueError(f"nhiều quá {ONVIF_SCAN_MAX} cổng, thu hẹp dải lại")
    return out


def extra_onvif_ports():
    try:
        return port_ranges(settings().get("onvif_ports"))
    except ValueError:
        return []


def onvif_find(host, port=None, fresh=False, user=None, pw=None, extra=None):
    """URL device_service của camera: cổng cài riêng (nếu có) rồi các cổng ONVIF hay gặp; nhớ 6 giờ (kể cả 'không có').
    Hỏi GetSystemDateAndTime không đăng nhập trước (chuẩn ONVIF); có tài khoản thì hỏi thêm GetDeviceInformation kèm đăng nhập,
    vì vài camera (vd. Yoosee cổng 5000, firmware 38.x) cắt ngang lệnh không đăng nhập và không làm GetSystemDateAndTime.
    'Không có' dò không tài khoản không chặn lần dò có tài khoản.
    extra: dải cổng dò thêm (chỉ khi bấm "Tự dò" và các cổng hay gặp không có): mở thử song song, rồi hỏi ONVIF cổng mở."""
    key = f"{host}:{port or ''}"
    auth = bool(user)
    hit = _onvif_cache.get(key)
    if hit and not fresh and time.time() - hit[0] < (6 * 3600 if hit[1] else 600) and (hit[1] or not auth or hit[2]):
        return hit[1]
    found = None

    def probe(p):
        url = f"http://{host}:{p}/onvif/device_service"
        tries = [("GetSystemDateAndTime", None, None)] + ([("GetDeviceInformation", user, pw)] if auth else [])
        for cmd, u, w in tries:
            st, x = onvif_soap(url, f'<{cmd} xmlns="{_NS["tds"]}"/>', u, w, timeout=4)
            if st == 200 and cmd + "Response" in x:
                return url
        return None

    from concurrent.futures import ThreadPoolExecutor
    try:                                      # tra tên miền (ddns) một lần, không tra lại cho từng cổng
        ip = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    except (OSError, IndexError):             # không tra được tên miền: coi như không thấy (nhớ 10 phút như mọi lần "không có")
        _onvif_cache[key] = (time.time(), None, auth)
        return None
    common = ([int(port)] if port else []) + [x for x in ONVIF_PORTS if x != port]
    with ThreadPoolExecutor(max(1, len(common))) as ex:   # mở thử cùng lúc (router bỏ im cổng đóng: chờ song song), hỏi theo thứ tự
        oc = list(ex.map(lambda p: port_open(ip, p, 1.5), common))
    for p, o in zip(common, oc):
        if o and (found := probe(p)):
            break
    if not found and extra:
        cand = [p for p in extra if p not in common]
        with ThreadPoolExecutor(200) as ex:   # mỗi cổng chờ tối đa 1 giây, 200 cổng một lượt
            opened = [p for p, o in zip(cand, ex.map(lambda p: port_open(ip, p, 1.0), cand)) if o]
        for p in opened[:30]:                 # cổng mở nhưng không phải ONVIF (RTSP, web…): hỏi lần lượt
            if (found := probe(p)):
                break
    _onvif_cache[key] = (time.time(), found, auth)
    return found


def onvif_port_of(c):
    try:
        p = int(c.get("onvif_port") or 0)
    except (TypeError, ValueError):
        return None
    return p if 0 < p < 65536 else None


def host_of(c):
    return urllib.parse.urlsplit("rtsp://" + split_url(c.get("url", ""))[2]).hostname


def onvif_known(c):
    """Cổng ONVIF đã dò được (chỉ đọc bộ nhớ đệm, không gọi camera): số cổng, 0 = không có, None = chưa dò."""
    h = host_of(c)
    hit = _onvif_cache.get(f"{h}:{onvif_port_of(c) or ''}") if h else None
    if not hit:
        return None
    return urllib.parse.urlsplit(hit[1]).port or 80 if hit[1] else 0


def onvif_discover(d):
    """Tự dò camera qua ONVIF: hãng/model, các hồ sơ (codec, độ phân giải, fps) và link RTSP của từng hồ sơ.
    Chỉ gọi lệnh Get*. Link trả về đã bỏ tài khoản, host thay bằng địa chỉ người dùng nhập (camera hay báo IP nội bộ)."""
    host = re.sub(r"^\w+://|[/:].*$", "", str(d.get("host") or "").strip())
    if not host:
        return {"error": "Nhập địa chỉ camera (IP hoặc tên miền)"}, 400
    try:
        port = int(d.get("port") or 0) or None
    except (TypeError, ValueError):
        return {"error": "Cổng ONVIF không hợp lệ"}, 400
    with lock:
        lst = cams()
        old = cred_src(d, lst, next((c for c in lst if c["id"] == d.get("id")), None))
    user, pw = creds(d, old)
    rng = "" if port else str(settings().get("onvif_ports") or "").strip()
    dev = onvif_find(host, port, fresh=True, user=user, pw=pw, extra=None if port else extra_onvif_ports())
    if not dev:
        tried = ", ".join(str(x) for x in ([port] if port else []) + [x for x in ONVIF_PORTS if x != port]) + (f" và dải {rng}" if rng else "")
        return {"error": f"Không thấy ONVIF ở {host} (đã thử cổng {tried}). Bật ONVIF trong app camera; camera ở xa thì chuyển cổng ONVIF trên router rồi nhập cổng đó (hoặc thêm dải cổng ở Cài đặt › Ghi hình và thẻ nhớ)."}, 404
    st, x = onvif_soap(dev, f'<GetDeviceInformation xmlns="{_NS["tds"]}"/>', user, pw)
    if st != 200:
        return {"error": "Camera từ chối đăng nhập ONVIF: kiểm tra tên đăng nhập/mật khẩu (một số camera dùng tài khoản ONVIF riêng)."}, 401
    info = " ".join(v for v in (_x1(x, "Manufacturer"), _x1(x, "Model")) if v) or "Camera ONVIF"
    fw = _x1(x, "FirmwareVersion")
    _, cap = onvif_soap(dev, f'<GetCapabilities xmlns="{_NS["tds"]}"><Category>All</Category></GetCapabilities>', user, pw)
    murl = onvif_addr(_x1(_x1(cap, "Media") or "", "XAddr"), dev)
    if not murl:
        return {"error": "Camera không có dịch vụ Media trong ONVIF"}, 502
    _, y = onvif_soap(murl, f'<GetProfiles xmlns="{_NS["trt"]}"/>', user, pw)
    profs = []
    for tok, body in re.findall(r'<(?:\w+:)?Profiles\b[^>]*token="([^"]+)"(.*?)</(?:\w+:)?Profiles>', y or "", re.S):
        ve = (re.search(r"<(?:\w+:)?VideoEncoderConfiguration\b.*?</(?:\w+:)?VideoEncoderConfiguration>", body, re.S) or [None])[0] or ""
        sb = (f'<GetStreamUri xmlns="{_NS["trt"]}"><StreamSetup><Stream xmlns="{_NS["tt"]}">RTP-Unicast</Stream>'
              f'<Transport xmlns="{_NS["tt"]}"><Protocol>RTSP</Protocol></Transport></StreamSetup><ProfileToken>{tok}</ProfileToken></GetStreamUri>')
        _, z = onvif_soap(murl, sb, user, pw)
        uri = html.unescape(_x1(z, "Uri") or "")
        if not uri.startswith("rtsp://"):
            continue
        hp = urllib.parse.urlsplit("rtsp://" + split_url(uri)[2])
        clean = f"rtsp://{host}{':' + str(hp.port) if hp.port and hp.port != 554 else ''}{split_url(uri)[3]}"
        w, h = int(_x1(ve, "Width") or 0), int(_x1(ve, "Height") or 0)
        enc = (_x1(ve, "Encoding") or "").upper().replace("H264", "H.264").replace("H265", "H.265")
        profs.append({"token": tok, "name": _x1(body, "Name") or tok, "codec": enc, "w": w, "h": h,
                      "fps": _x1(_x1(ve, "RateControl") or "", "FrameRateLimit"), "uri": clean, "rtsp_port": hp.port or 554})
    if not profs:
        return {"error": "Camera không trả về link RTSP nào qua ONVIF"}, 502
    seen, uniq = set(), []
    for p_ in profs:                                   # vài camera trả trùng link cho nhiều hồ sơ
        if p_["uri"] not in seen:
            seen.add(p_["uri"]); uniq.append(p_)
    by = sorted(uniq, key=lambda p_: p_["w"] * p_["h"], reverse=True)
    warn = ""
    if not re.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|127\.)", host) and any(p_["rtsp_port"] == 554 for p_ in by):
        warn = "Camera ở xa: link dùng cổng RTSP trong mạng của camera; nếu router chuyển ra cổng khác thì sửa cổng trong link."
    return {"ok": True, "port": urllib.parse.urlsplit(dev).port or 80, "device": info, "firmware": fw or "",
            "profiles": by, "main": by[0]["uri"], "sub": by[-1]["uri"] if len(by) > 1 else "",
            "ptz": bool(_x1(_x1(cap, "PTZ") or "", "XAddr")), "events": bool(_x1(_x1(cap, "Events") or "", "XAddr")), "warn": warn}, 200


# ---------- dò camera trong mạng nhà: WS-Discovery (ONVIF) + quét sâu cổng RTSP/ONVIF ----------
_scan_lock = threading.Lock()
WSD_PROBE = ('<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
             'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
             'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header><w:MessageID>uuid:{mid}</w:MessageID>'
             '<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
             '<w:Action e:mustUnderstand="true">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>'
             '<e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>')


def lan_ip():
    """IP của PhoneNVR trong mạng nhà (đường đi tới nhóm multicast WS-Discovery)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("239.255.255.250", 3702))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def wsd_probe(wait=3.0):
    """Hỏi 'ai là camera ONVIF?' trong mạng (gói multicast chuẩn, chỉ đọc). -> {ip: {"onvif_port", "name", "model"}}"""
    out = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        ip = lan_ip()
        if ip:
            try:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
            except OSError:
                pass
        for _ in range(2):                                        # UDP có thể rơi: gửi 2 lần
            s.sendto(WSD_PROBE.format(mid=secrets.token_hex(16)).encode(), ("239.255.255.250", 3702))
        end = time.time() + wait
        while time.time() < end:
            s.settimeout(max(0.05, end - time.time()))
            try:
                data, (src, _) = s.recvfrom(65535)
            except (socket.timeout, OSError):
                break
            x = data.decode(errors="replace")
            port = None
            for xa in (_x1(x, "XAddrs") or "").split():
                u = urllib.parse.urlsplit(xa)
                if u.hostname == src or port is None:
                    port = u.port or 80
            scopes = urllib.parse.unquote(_x1(x, "Scopes") or "")
            name = (re.search(r"onvif://www\.onvif\.org/name/(\S+)", scopes) or [None, ""])[1].replace("_", " ")
            model = (re.search(r"onvif://www\.onvif\.org/hardware/(\S+)", scopes) or [None, ""])[1]
            out[src] = {"onvif_port": port, "name": name[:40], "model": model[:40]}
    finally:
        s.close()
    return out


def port_open(host, port, timeout=0.4):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def lan_scan(deep=False):
    """Camera trong mạng nhà. deep: thử thêm cổng RTSP/ONVIF trên cả dải /24 (khoảng 10-20 giây)."""
    from concurrent.futures import ThreadPoolExecutor
    if not _scan_lock.acquire(blocking=False):
        return {"error": "Đang dò, chờ chút rồi thử lại"}, 409
    try:
        me = lan_ip()
        found = {ip: v | {"rtsp": None, "via": "onvif"} for ip, v in wsd_probe().items() if ip != me}
        if deep and me:
            net = ipaddress.ip_network(me + "/24", strict=False)
            ports = [554, 8554] + ONVIF_PORTS
            jobs = [(str(h), p) for h in net.hosts() if str(h) != me for p in ports]
            with ThreadPoolExecutor(64) as ex:
                res = list(ex.map(lambda hp: hp if port_open(*hp) else None, jobs))
            byh = {}
            for hp in filter(None, res):
                byh.setdefault(hp[0], []).append(hp[1])
            cand = [h for h, ps in byh.items() if h not in found and any(p in ONVIF_PORTS for p in ps)]
            with ThreadPoolExecutor(16) as ex:
                devs = dict(zip(cand, ex.map(lambda h: onvif_find(h, fresh=True), cand)))
            for h, ps in byh.items():
                rt = next((p for p in (554, 8554) if p in ps), None)
                if h in found:
                    found[h]["rtsp"] = rt
                elif devs.get(h) or rt:
                    found[h] = {"onvif_port": urllib.parse.urlsplit(devs[h]).port or 80 if devs.get(h) else None,
                                "name": "", "model": "", "rtsp": rt, "via": "onvif" if devs.get(h) else "rtsp"}
        added = {host_of(c): c for c in cams()}
        items = [{"host": h} | v | {"added": added[h]["name"] if h in added else "", "added_id": added[h]["id"] if h in added else ""}
                 for h, v in found.items()]
        items.sort(key=lambda i: tuple(int(x) for x in i["host"].split(".")))
        return {"ok": True, "items": items, "me": me, "deep": bool(deep)}, 200
    finally:
        _scan_lock.release()


# ---------- báo chuyển động từ camera (ONVIF PullPoint) ----------
# BƯỚC 1: chỉ nghe và ghi lại để đo độ phủ/độ sót; worker CHƯA dùng. Không đổi cài đặt camera.
# 17/12: đo xong, KHÔNG dùng sự kiện chuyển động ONVIF để lọc worker (shopcam sót ~31% lần có người ở xa/mép khung,
# incam báo gần như liên tục) -> tắt bộ nghe. Code giữ lại; bật lại: MOTION_LISTEN = True.
MOTION = "/srv/phonenvr-motion"          # <id>/<ngày>.json: {"on": [[t0,t1]…], "cov": [[t0,t1]…], "now": {...}} (giây epoch)
MOTION_LISTEN = False
MOTION_TOPIC = re.compile(r"motion", re.I)
MOTION_RETRY = 3600                  # camera không hỗ trợ: thử lại sau 1 giờ
MOTION_GAP = 2.0                     # Tenda trả lời PullMessages ngay (~1 giây) kèm trạng thái: hỏi tối đa 2 giây/lần cho nhẹ máy
_mot = {}                            # id -> {"state", "on", "ok", "since", "retry", "thread"}
_mot_lock = threading.Lock()
EV_PULL = "http://www.onvif.org/ver10/events/wsdl/PullPointSubscription/PullMessagesRequest"
EV_CREATE = "http://www.onvif.org/ver10/events/wsdl/EventPortType/CreatePullPointSubscriptionRequest"
EV_RENEW = "http://docs.oasis-open.org/wsn/bw-2/SubscriptionManager/RenewRequest"
EV_UNSUB = "http://docs.oasis-open.org/wsn/bw-2/SubscriptionManager/UnsubscribeRequest"


def motion_file(cid, day):
    return os.path.join(MOTION, cid, day + ".json")


def _day_of(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def _midnight_after(t):
    d = datetime.fromtimestamp(t).date() + timedelta(days=1)
    return time.mktime(d.timetuple())


class MotionLog:
    """Khoảng có chuyển động ("on") và khoảng đang nghe được camera ("cov" = độ phủ), lưu theo ngày.
    Khoảng đang mở ghi ở "now"; lần sau mở file (vd. sau khi khởi động lại) thì đóng lại ở mốc cuối cùng."""

    def __init__(self, cid):
        self.cid, self.days, self.cov0, self.on0, self.last = cid, {}, None, None, None

    def _day(self, day):
        if day not in self.days:
            d = load(motion_file(self.cid, day), {})
            on, cov, now = d.get("on", []), d.get("cov", []), d.get("now") or {}
            if now.get("cov"):
                cov.append(now["cov"])
            if now.get("on"):
                on.append(now["on"])
            self.days[day] = {"on": on, "cov": cov}
        return self.days[day]

    def _add(self, kind, a, b):
        while b - a > 0.05:                                   # cắt ở nửa đêm: mỗi ngày một file
            m = min(b, _midnight_after(a))
            self._day(_day_of(a))[kind].append([round(a, 1), round(m, 1)])
            a = m

    def ok(self, t):
        if self.cov0 is None:
            self.cov0 = t
        self.last = t

    def motion(self, t, on):
        if on and self.on0 is None:
            self.on0 = t
        elif not on and self.on0 is not None:
            self._add("on", self.on0, t)
            self.on0 = None

    def gap(self):
        """Mất kết nối: đóng các khoảng đang mở ở lần nghe được cuối cùng."""
        if self.cov0 is not None and self.last is not None:
            self._add("cov", self.cov0, self.last)
            if self.on0 is not None:
                self._add("on", self.on0, self.last)
        self.cov0 = self.on0 = None

    def flush(self):
        if self.cov0 is not None and self.last is not None:
            for kind in ("cov", "on"):                        # khoảng đang mở qua nửa đêm: chốt phần của ngày cũ
                a = getattr(self, kind + "0")
                if a is not None and _day_of(a) != _day_of(self.last):
                    m = _midnight_after(a)
                    self._add(kind, a, m)
                    setattr(self, kind + "0", m)
            self._day(_day_of(self.last))
        today = _day_of(self.last or time.time())
        for day, d in list(self.days.items()):
            out = {"on": d["on"], "cov": d["cov"]}
            if day == today and self.cov0 is not None:
                out["now"] = {"cov": [round(self.cov0, 1), round(self.last, 1)],
                              "on": [round(self.on0, 1), round(self.last, 1)] if self.on0 is not None else None}
            os.makedirs(os.path.join(MOTION, self.cid), exist_ok=True)
            save(motion_file(self.cid, day), out)
            if day != today:
                self.days.pop(day)


def _wsa(action, to):
    return (f'<wsa:Action xmlns:wsa="{_NS["wsa"]}">{action}</wsa:Action>'
            f'<wsa:To xmlns:wsa="{_NS["wsa"]}">{html.escape(to)}</wsa:To>')


def motion_items(x):
    """[(khoá nguồn, có chuyển động?)] từ PullMessagesResponse; chỉ chủ đề có chữ 'motion'."""
    out = []
    for m in re.findall(r"<(?:\w+:)?NotificationMessage\b.*?</(?:\w+:)?NotificationMessage>", x or "", re.S):
        topic = re.sub(r"<[^>]+>", "", _x1(m, "Topic") or "").strip()
        if not MOTION_TOPIC.search(topic):
            continue
        src = " ".join(f"{a}={b}" for a, b in re.findall(r'<(?:\w+:)?SimpleItem\s+Name="([^"]*)"\s+Value="([^"]*)"', _x1(m, "Source") or ""))
        data = re.findall(r'<(?:\w+:)?SimpleItem\s+Name="([^"]*)"\s+Value="([^"]*)"', _x1(m, "Data") or "")
        val = next((v for n, v in data if n in ("IsMotion", "State", "Value", "Motion", "LogicalState")), None)
        if val is None and data:
            val = data[0][1]
        if val is not None:
            out.append((topic + "|" + src, val.strip().lower() in ("true", "1", "on")))
    return out


def motion_wanted(c):
    return MOTION_LISTEN and c.get("mode", "record") != "view" and c.get("enabled", True) is not False


def motion_subscribe(c):
    """-> (url PullPoint, user, pw) hoặc (None, lý do)."""
    user, pw, _, _ = split_url(c["url"])
    host = host_of(c)
    dev = onvif_find(host, onvif_port_of(c), user=user, pw=pw) if host else None
    if not dev:
        return None, "không có ONVIF"
    _, x = onvif_soap(dev, f'<GetCapabilities xmlns="{_NS["tds"]}"><Category>Events</Category></GetCapabilities>', user, pw)
    ev = onvif_addr(_x1(_x1(x, "Events") or "", "XAddr"), dev)
    if not ev:
        return None, "camera không có dịch vụ sự kiện"
    st, y = onvif_soap(ev, f'<CreatePullPointSubscription xmlns="{_NS["tev"]}"><InitialTerminationTime>PT120S</InitialTerminationTime>'
                           '</CreatePullPointSubscription>', user, pw, hdr=_wsa(EV_CREATE, ev))
    addr = _x1(_x1(y, "SubscriptionReference") or "", "Address") if st == 200 else None
    if not addr:
        return None, f"camera không cho đăng ký sự kiện ({st})"
    return (onvif_addr(html.unescape(addr), dev), user, pw), ""


def motion_watch(cid):
    st, lg, keys, err_n = _mot[cid], MotionLog(cid), {}, 0
    sub = None
    last_flush = renew_t = 0
    while True:
        c = next((x for x in cams() if x["id"] == cid), None)
        if not c or not motion_wanted(c) or st.get("stop"):
            break
        try:
            if not sub:
                sub, why = motion_subscribe(c)
                if not sub:
                    st.update(state=why, ok=False, retry=time.time() + MOTION_RETRY)
                    break
                keys, renew_t = {}, time.time()
            url, user, pw = sub
            t0 = time.time()
            code, x = onvif_soap(url, f'<PullMessages xmlns="{_NS["tev"]}"><Timeout>PT20S</Timeout><MessageLimit>64</MessageLimit></PullMessages>',
                                 user, pw, timeout=35, hdr=_wsa(EV_PULL, url))
            now = time.time()
            if code != 200:
                raise RuntimeError(f"PullMessages lỗi {code}")
            lg.ok(now)
            for k, v in motion_items(x):
                keys[k] = v
            on = any(keys.values())
            lg.motion(now, on)
            st.update(state="đang nghe", ok=True, on=on, since=st.get("since") or now)
            err_n = 0
            if now - renew_t > 50:
                onvif_soap(url, f'<Renew xmlns="{_NS["wsnt"]}"><TerminationTime>PT120S</TerminationTime></Renew>', user, pw,
                           hdr=_wsa(EV_RENEW, url))
                renew_t = now
            time.sleep(max(0.0, MOTION_GAP - (time.time() - t0)))
        except Exception as e:  # noqa
            lg.gap()
            sub, err_n = None, err_n + 1
            st.update(state=f"mất kết nối: {str(e)[:80]}", ok=False, on=False, since=None)
            time.sleep(min(300, 15 * err_n))
        if time.time() - last_flush > 60:
            lg.flush()
            last_flush = time.time()
    lg.gap()
    lg.flush()
    if sub:
        onvif_soap(sub[0], f'<Unsubscribe xmlns="{_NS["wsnt"]}"/>', sub[1], sub[2], timeout=4, hdr=_wsa(EV_UNSUB, sub[0]))
    st["thread"] = None


def ptz_warm_loop():
    """Dò PTZ ở nền, từng camera một (không dồn lệnh vào camera yếu), lưu vào ptz_state.json: mở xem 1 camera là có nút PTZ
    ngay, khỏi chờ ~6 giây (Yoosee trả lời mỗi lệnh ONVIF 1–2 giây). Lưu camera cũng dò lại ngay (save_cam)."""
    time.sleep(20)
    while True:
        try:
            ptz_warm_once()
        except Exception as e:  # noqa
            log(f"dò sẵn PTZ lỗi: {e}")
        time.sleep(300)


def ptz_warm_once():
    """-> các camera vừa hỏi lại. Chưa có kết quả lưu (hoặc lần trước camera không trả lời kịp): dò ngay;
    có PTZ: kiểm lại sau 7 ngày; không có: mỗi ngày."""
    done = []
    for c in cams():
        if c.get("enabled", True) is False:
            continue
        st = ptz_stored(c)
        age = time.time() - st.get("t", 0) if st else 1e9
        if age > (7 * 86400 if st and st.get("ok") else 86400):
            ptz_info(c, fresh=True)
            done.append(c["id"])
    return done


def motion_loop():
    """Mỗi phút: bật luồng nghe cho camera ghi hình có ONVIF; camera không hỗ trợ thì thử lại sau 1 giờ."""
    while True:
        try:
            for c in cams():
                if not motion_wanted(c):
                    continue
                with _mot_lock:
                    st = _mot.setdefault(c["id"], {"state": "chưa nghe", "ok": False, "on": False})
                    th = st.get("thread")
                    if (th and th.is_alive()) or time.time() < st.get("retry", 0):
                        continue
                    st["thread"] = threading.Thread(target=motion_watch, args=(c["id"],), daemon=True)
                    st["thread"].start()
        except Exception as e:  # noqa
            log(f"motion_loop: {e}")
        time.sleep(60)


def motion_public(cid):
    st = _mot.get(cid)
    return {"ok": bool(st.get("ok")), "on": bool(st.get("on")), "state": st.get("state", "")} if st else None


def onvif_media(dev, u, pw):
    """(url Media1, url Media2) của camera."""
    _, x = onvif_soap(dev, f'<GetCapabilities xmlns="{_NS["tds"]}"><Category>Media</Category></GetCapabilities>', u, pw)
    m1 = _x1(_x1(x, "Media") or "", "XAddr")
    _, y = onvif_soap(dev, f'<GetServices xmlns="{_NS["tds"]}"><IncludeCapability>false</IncludeCapability></GetServices>', u, pw)
    m2 = None
    for svc in _x(y, "Service"):
        if "ver20/media/wsdl" in svc:
            m2 = _x1(svc, "XAddr")
    return m1, m2


def _uri_key(u):
    """So khớp link RTSP theo đường dẫn + query (bỏ user/mật khẩu, host, cổng: camera hay báo IP nội bộ)."""
    s = urllib.parse.urlsplit((u or "").strip())
    return (s.path.rstrip("/") or "/") + ("?" + s.query if s.query else "")


def onvif_encoder_for(m1, m2, u, pw, rtsp):
    """Tìm cấu hình mã hoá ứng với link RTSP đang ghi: ("m2"|"m1", token) hoặc (None, lý do)."""
    want = _uri_key("rtsp://h" + split_url(rtsp)[3])   # split_url: mật khẩu có / # ? @ vẫn tách đúng
    seen = []
    if m2:
        _, x = onvif_soap(m2, f'<GetProfiles xmlns="{_NS["tr2"]}"><Type>All</Type></GetProfiles>', u, pw)
        for pr in re.findall(r"<(?:\w+:)?Profiles\b.*?</(?:\w+:)?Profiles>", x, re.S):
            ptok = re.search(r'token="([^"]+)"', pr)
            ve = re.search(r'<(?:\w+:)?VideoEncoder\b[^>]*token="([^"]+)"', pr)
            if not ptok or not ve:
                continue
            _, y = onvif_soap(m2, f'<GetStreamUri xmlns="{_NS["tr2"]}"><Protocol>RTSP</Protocol><ProfileToken>{ptok.group(1)}</ProfileToken></GetStreamUri>', u, pw)
            uri = _x1(y, "Uri")
            seen.append(_uri_key(uri))
            if uri and _uri_key(uri) == want:
                return "m2", ve.group(1)
    if m1:
        _, x = onvif_soap(m1, f'<GetProfiles xmlns="{_NS["trt"]}"/>', u, pw)
        for pr in re.findall(r"<(?:\w+:)?Profiles\b.*?</(?:\w+:)?Profiles>", x, re.S):
            ptok = re.search(r'token="([^"]+)"', pr)
            ve = re.search(r'<(?:\w+:)?VideoEncoderConfiguration\b[^>]*token="([^"]+)"', pr)
            if not ptok or not ve:
                continue
            body = (f'<GetStreamUri xmlns="{_NS["trt"]}"><StreamSetup><Stream xmlns="{_NS["tt"]}">RTP-Unicast</Stream>'
                    f'<Transport xmlns="{_NS["tt"]}"><Protocol>RTSP</Protocol></Transport></StreamSetup>'
                    f'<ProfileToken>{ptok.group(1)}</ProfileToken></GetStreamUri>')
            _, y = onvif_soap(m1, body, u, pw)
            uri = _x1(y, "Uri")
            seen.append(_uri_key(uri))
            if uri and _uri_key(uri) == want:
                # có Media2 thì đổi qua Media2 (Media1 không biết H.265: đổi qua Media1 có thể biến camera thành H.264)
                if m2 and onvif_get_enc(m1, m2, "m2", ve.group(1), u, pw):
                    return "m2", ve.group(1)
                return "m1", ve.group(1)
    if not seen:
        return None, "camera từ chối đăng nhập ONVIF hoặc không có profile"
    return None, f"không thấy profile ONVIF nào có link {want}"


def onvif_get_enc(m1, m2, kind, token, u, pw):
    """Cấu hình mã hoá: {enc, w, h, fps, bitrate, gop, raw} (raw: XML gốc để gửi lại khi đổi qua Media1)."""
    if kind == "m2":
        _, x = onvif_soap(m2, f'<GetVideoEncoderConfigurations xmlns="{_NS["tr2"]}"><ConfigurationToken>{token}</ConfigurationToken></GetVideoEncoderConfigurations>', u, pw)
        cfg = re.search(r"<(?:\w+:)?Configurations\b.*?</(?:\w+:)?Configurations>", x, re.S)
        gov = re.search(r'GovLength="(\d+)"', cfg.group(0)) if cfg else None
    else:
        _, x = onvif_soap(m1, f'<GetVideoEncoderConfiguration xmlns="{_NS["trt"]}"><ConfigurationToken>{token}</ConfigurationToken></GetVideoEncoderConfiguration>', u, pw)
        cfg = re.search(r"<(?:\w+:)?Configuration\b.*?</(?:\w+:)?Configuration>", x, re.S)
        gov = None
    if not cfg:
        return None
    c = cfg.group(0)
    num = lambda v: float(v) if v and re.match(r"^\d+(\.\d+)?$", v) else None
    out = {"enc": (_x1(c, "Encoding") or "").upper(), "w": num(_x1(c, "Width")), "h": num(_x1(c, "Height")),
           "fps": num(_x1(c, "FrameRateLimit")), "bitrate": num(_x1(c, "BitrateLimit")),
           "gop": num(gov.group(1) if gov else _x1(c, "GovLength")), "raw": x}
    return out if out["w"] and out["h"] and out["bitrate"] else None


def onvif_set_enc(m1, m2, kind, token, u, pw, cur, bitrate, gop):
    """Đổi bitrate/GOP, giữ nguyên mọi trường khác. True nếu đọc lại thấy đúng."""
    if kind == "m2":
        c = re.search(r"<(?:\w+:)?Configurations\b.*?</(?:\w+:)?Configurations>", cur["raw"], re.S).group(0)
        attrs = dict(re.findall(r'\b(\w+)="([^"]*)"', re.match(r"<[^>]*>", c).group(0)))
        g = lambda n: _x1(c, n) or ""
        prof = f' Profile="{attrs["Profile"]}"' if attrs.get("Profile") else ""
        body = (f'<SetVideoEncoderConfiguration xmlns="{_NS["tr2"]}" xmlns:tt="{_NS["tt"]}">'
                f'<Configuration token="{token}" GovLength="{gop}"{prof}><tt:Name>{g("Name")}</tt:Name><tt:UseCount>{g("UseCount") or 1}</tt:UseCount>'
                f'<tt:Encoding>{g("Encoding")}</tt:Encoding><tt:Resolution><tt:Width>{g("Width")}</tt:Width><tt:Height>{g("Height")}</tt:Height></tt:Resolution>'
                f'<tt:RateControl><tt:FrameRateLimit>{g("FrameRateLimit")}</tt:FrameRateLimit><tt:BitrateLimit>{bitrate}</tt:BitrateLimit></tt:RateControl>'
                f'<tt:Quality>{g("Quality") or 100}</tt:Quality></Configuration></SetVideoEncoderConfiguration>')
        st, y = onvif_soap(m2, body, u, pw, timeout=15)
    else:
        m = re.search(r"<(\w+:)?Configuration\b([^>]*)>(.*?)</\1?Configuration>", cur["raw"], re.S)
        attrs, inner = m.group(2), m.group(3)
        for tag_, v in (("BitrateLimit", bitrate), ("GovLength", gop)):
            inner, n = re.subn(rf"(<(?:\w+:)?{tag_}>)[^<]*(<)", rf"\g<1>{v}\2", inner)
            if n != 1:
                return False
        nss = {k: v for k, v in re.findall(r'xmlns:(\w+)="([^"]+)"', cur["raw"]) if k not in ("s", "SOAP-ENV", "env", "soap", "trt")}
        decl = " ".join(f'xmlns:{k}="{v}"' for k, v in nss.items())
        body = (f'<trt:SetVideoEncoderConfiguration xmlns:trt="{_NS["trt"]}" {decl}><trt:Configuration{attrs}>{inner}</trt:Configuration>'
                '<trt:ForcePersistence>true</trt:ForcePersistence></trt:SetVideoEncoderConfiguration>')
        st, y = onvif_soap(m1, body, u, pw, timeout=15)
    if st != 200:
        log(f"camera từ chối đổi mã hoá ({st}): {re.sub(r'<[^>]+>', ' ', y)[:150]}")
        return False
    after = onvif_get_enc(m1, m2, kind, token, u, pw)
    return bool(after) and int(after["bitrate"]) == int(bitrate) and (after["gop"] is None or int(after["gop"]) == int(gop))


def enc_target(o):
    """Mức tối ưu tính từ cấu hình GỐC o: {bitrate, gop}. Chỉ hạ bitrate; GOP chỉ tăng khi camera đếm GOP theo khung."""
    rate = ENC_RATE.get(o["enc"].replace(".", "").replace("HEVC", "H265"))
    if not rate:
        return None
    fps = o["fps"] or 15
    br = max(256, int(rate * (o["w"] * o["h"] / 1e6) * min(fps, 30) / 15) // 64 * 64)
    br = min(br, int(o["bitrate"]))
    gop = int(o["gop"]) if o["gop"] else None
    if gop and gop >= fps:                 # GOP theo số khung (vd 30 = 2 giây): kéo lên ENC_GOP_S giây
        gop = max(gop, int(round(ENC_GOP_S * fps)))
    # GOP < fps: camera đếm theo giây hoặc cấu hình lạ -> giữ nguyên
    return {"bitrate": br, "gop": gop}


def enc_pressure():
    """Bộ nhớ đang thiếu: guard() phải đẩy bớt bản ghi trong ENC_RELAX_H giờ qua."""
    return time.time() - float(load(ENC_F, {}).get("pressure_t") or 0) < ENC_RELAX_H * 3600


def enc_mark_pressure():
    with enc_lock:
        st = load(ENC_F, {})
        first = not enc_pressure()
        st["pressure_t"] = time.time()
        save(ENC_F, st)
    if first:   # vừa chuyển sang thiếu chỗ: camera "Tự động" tối ưu ngay, không chờ vòng giờ
        threading.Thread(target=enc_sync_all, daemon=True).start()


def _enc_text(o, t):
    return f"{int(t['bitrate'])} kbps (gốc {int(o['bitrate'])})" + (f", GOP {t['gop']}" if t.get("gop") and t["gop"] != o.get("gop") else "")


def enc_sync(c, dry=False):
    """Đưa cấu hình mã hoá luồng đang ghi của camera c về đúng chế độ. Trả về dòng trạng thái.
    dry=True: chỉ đọc camera, trả về việc sẽ làm, không đổi gì và không ghi trạng thái."""
    cid, mode = c["id"], enc_mode(c)
    with enc_lock:
        st = load(ENC_F, {})
    me = (st.get("cams") or {}).get(cid, {})

    def done(text, **kw):
        if dry:
            return "[thử] " + text
        with enc_lock:
            s2 = load(ENC_F, {})
            s2.setdefault("cams", {})[cid] = {k: v for k, v in (me | kw | {"text": text, "t": int(time.time())}).items() if v is not None}
            save(ENC_F, s2)
        return text

    applies = c.get("mode", "record") == "record" and c.get("stream", "main") == "main"
    want_opt = applies and (mode == "on" or (mode == "auto" and enc_pressure()))
    if not applies and not me.get("applied"):
        return done("không áp dụng: " + ("camera chỉ xem" if c.get("mode") == "view" else "đang ghi luồng phụ"))
    if mode == "auto" and not want_opt and not me.get("applied"):
        return done("tự động: bộ nhớ đủ, giữ nguyên cài đặt camera")
    if mode == "off" and not me.get("applied"):
        return done("tắt: không chỉnh camera")
    user, pw, hostport, _ = split_url(c["url"])
    host = urllib.parse.urlsplit("rtsp://" + hostport).hostname
    dev = onvif_find(host, onvif_port_of(c), user=user, pw=pw) if host else None
    if not dev:
        return done("không chỉnh được: camera không có ONVIF (hoặc không mở cổng ONVIF)")
    m1, m2 = onvif_media(dev, user, pw)
    if not m1 and not m2:
        return done("không chỉnh được: camera từ chối đăng nhập ONVIF")
    kind, token = onvif_encoder_for(m1, m2, user, pw, c["url"])
    if not kind:
        return done("không chỉnh được: " + token)
    cur = onvif_get_enc(m1, m2, kind, token, user, pw)
    if not cur:
        return done("không chỉnh được: không đọc được cấu hình mã hoá")
    key = f"{host}|{token}|{int(cur['w'])}x{int(cur['h'])}|{cur['enc']}"
    orig = me.get("orig")
    if not orig or me.get("key") != key:                     # lần đầu / đã thay camera, đổi độ phân giải, codec
        orig = {k: cur[k] for k in ("enc", "w", "h", "fps", "bitrate", "gop")}
        me.update({"orig": orig, "key": key, "applied": None})
    applied = me.get("applied")
    if applied and (int(cur["bitrate"]) != int(applied["bitrate"]) or (applied.get("gop") and cur["gop"] and int(cur["gop"]) != int(applied["gop"]))):
        # ai đó đã đổi tay trên app/camera sau khi hệ thống chỉnh: lấy mức hiện tại làm gốc mới, không ghi đè
        orig = {k: cur[k] for k in ("enc", "w", "h", "fps", "bitrate", "gop")}
        me.update({"orig": orig, "applied": None})
        applied = None
        log(f"tối ưu mã hoá {cid}: camera đã được đổi tay ({int(cur['bitrate'])} kbps), lấy làm mức gốc")
    if want_opt:
        t = enc_target(orig)
        if not t:
            return done(f"không chỉnh được: chưa hỗ trợ mã hoá {orig['enc']}")
        gop = t["gop"] or (int(cur["gop"]) if cur["gop"] else 0)
        if int(cur["bitrate"]) == t["bitrate"] and (not t["gop"] or int(cur["gop"] or 0) == t["gop"]):
            return done(("đang tối ưu: " if applied else "đã ở mức tối ưu: ") + _enc_text(orig, t), orig=orig, applied=applied)
        if dry:
            return done(f"sẽ đặt {t['bitrate']} kbps, GOP {gop} (đang {int(cur['bitrate'])} kbps, GOP {cur['gop']}; {kind} {token})")
        if onvif_set_enc(m1, m2, kind, token, user, pw, cur, t["bitrate"], gop):
            log(f"tối ưu mã hoá {cid} ({mode}): {int(cur['bitrate'])} -> {t['bitrate']} kbps, GOP {cur['gop']} -> {gop}")
            return done("đang tối ưu: " + _enc_text(orig, t), orig=orig, applied={"bitrate": t["bitrate"], "gop": gop})
        return done("lỗi: camera không nhận cấu hình mới", orig=orig)
    # không cần tối ưu nữa: trả lại mức gốc nếu chính hệ thống đã hạ
    if applied:
        gop = int(orig["gop"]) if orig.get("gop") else (int(cur["gop"]) if cur["gop"] else 0)
        if dry:
            return done(f"sẽ trả về {int(orig['bitrate'])} kbps, GOP {gop}")
        if onvif_set_enc(m1, m2, kind, token, user, pw, cur, int(orig["bitrate"]), gop):
            log(f"trả mã hoá {cid} về mức gốc: {int(orig['bitrate'])} kbps, GOP {orig.get('gop')}")
            me["applied"] = None
            return done({"auto": "tự động: bộ nhớ đã đủ, đã trả camera về mức gốc", "off": "tắt: đã trả camera về mức gốc"}.get(mode, "đã trả camera về mức gốc")
                        + f" ({int(orig['bitrate'])} kbps)", orig=orig)
        return done("lỗi: không trả được camera về mức gốc", orig=orig)
    return done({"auto": "tự động: bộ nhớ đủ, giữ nguyên cài đặt camera", "off": "tắt: không chỉnh camera"}.get(mode, "giữ nguyên"), orig=orig)


def enc_sync_all():
    for c in cams():
        try:
            enc_sync(c)
        except Exception as e:  # noqa – một camera lỗi không làm hỏng camera khác
            log(f"lỗi tối ưu mã hoá {c.get('id')}: {e}")


def enc_loop():
    time.sleep(90)    # chờ MediaMTX/camera ổn định sau khi khởi động
    while True:
        enc_sync_all()
        time.sleep(ENC_EVERY)


def enc_status(cid):
    return ((load(ENC_F, {}).get("cams") or {}).get(cid) or {}).get("text", "")


# ---------------- Web ----------------
def slug(s):
    s = re.sub(r"[^a-z0-9]+", "", s.lower())
    return s or "cam"


def _read(p):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return ""


def device():
    """Nhiệt độ CPU, pin của PhoneNVR (để cảnh báo nóng máy / đang không sạc)."""
    cpu = []
    for z in os.listdir("/sys/class/thermal") if os.path.isdir("/sys/class/thermal") else []:
        if z.startswith("thermal_zone") and "cpu" in _read(f"/sys/class/thermal/{z}/type").lower():
            t = _read(f"/sys/class/thermal/{z}/temp")
            if t.lstrip("-").isdigit():
                cpu.append(int(t) / 1000)
    b = "/sys/class/power_supply/battery/"
    bt, cap, st = _read(b + "temp"), _read(b + "capacity"), _read(b + "status")
    ps = "/sys/class/power_supply"
    plugged = any(_read(f"{ps}/{n}/online") == "1" for n in (os.listdir(ps) if os.path.isdir(ps) else []) if n != "battery")
    # ACC (Magisk) giữ pin ở một mức: đang cắm nguồn nhưng pin báo Discharging -> vẫn là có điện
    return {"cpu_temp": max(cpu) if cpu else None, "batt_temp": int(bt) / 10 if bt.lstrip("-").isdigit() else None,
            "batt": int(cap) if cap.isdigit() else None, "charging": st in ("Charging", "Full") if st else None,
            "plugged": plugged if os.path.isdir(ps) else None,
            "load": round(os.getloadavg()[0], 1)}


# ----- số đo theo thời gian: lấy mẫu 10 giây/lần, giữ 2 giờ trong RAM (không ghi đĩa) -----
METRIC_EVERY = 10
METRICS = []
METRIC_MAX = 720
_cpu_prev = None


def cpu_pct():
    """% CPU dùng giữa 2 lần đọc /proc/stat."""
    global _cpu_prev
    try:
        v = [int(x) for x in _read("/proc/stat").split("\n", 1)[0].split()[1:]]
    except (ValueError, IndexError):
        return None
    idle, total = v[3] + (v[4] if len(v) > 4 else 0), sum(v)
    prev, _cpu_prev = _cpu_prev, (idle, total)
    if not prev or total <= prev[1]:
        return None
    return round(100 * (1 - (idle - prev[0]) / (total - prev[1])), 1)


def mem_info():
    """RAM tổng / đang dùng (GB = 1024³ byte, như Android báo) và %; None nếu không đọc được."""
    m = {}
    for ln in _read("/proc/meminfo").splitlines():
        k, _, v = ln.partition(":")
        if v.strip().split()[:1] and v.strip().split()[0].isdigit():
            m[k] = int(v.split()[0])
    if not m.get("MemTotal") or "MemAvailable" not in m:
        return None
    tot, used = m["MemTotal"], m["MemTotal"] - m["MemAvailable"]
    return {"total": round(tot / 1048576, 2), "used": round(used / 1048576, 2), "pct": round(100 * used / tot, 1)}


def mem_pct():
    mi = mem_info()
    return mi and mi["pct"]


START = time.time()   # lúc cctv.py (web + bộ lập lịch) khởi động


def uptimes():
    """Số giây máy PhoneNVR đã chạy (/proc/uptime, trong chroot vẫn là của nhân Android) và của cctv.py."""
    try:
        up = int(float(_read("/proc/uptime").split()[0]))
    except (ValueError, IndexError):
        up = None
    return {"uptime": up, "app_uptime": int(time.time() - START)}


def sampler():
    cpu_pct()
    while True:
        time.sleep(METRIC_EVERY)
        try:
            d = device()
            METRICS.append({"t": int(time.time()), "cpu": cpu_pct(), "mem": mem_pct(), "temp": d["cpu_temp"], "btemp": d["batt_temp"],
                            "batt": d["batt"], "plugged": d["plugged"], "load": d["load"], "disk": free_gb(REC)})
            del METRICS[:-METRIC_MAX]
        except Exception as e:   # không để luồng đo chết vì một lần đọc lỗi
            log(f"đo máy lỗi: {e}")


def metrics(since):
    try:
        s = int(float(since or 0))
    except ValueError:
        s = 0
    return {"every": METRIC_EVERY, "points": [x for x in METRICS if x["t"] > s]}


def set_hidden(cid, hidden):
    """Ẩn/hiện camera trên lưới Trực tiếp (vẫn ghi, vẫn xem lại được). Không đụng tới MediaMTX."""
    with lock:
        lst = cams()
        c = next((x for x in lst if x["id"] == cid), None)
        if not c:
            return {"error": "Không có camera này"}, 404
        if hidden:
            c["hidden"] = True
        else:
            c.pop("hidden", None)
        save(CAMS_F, lst)
    log(f"{'ẩn' if hidden else 'hiện lại'} camera {cid} trên lưới trực tiếp")
    return {"ok": True}, 200


def set_order(ids):
    """Sắp lại danh sách camera theo thứ tự trang gửi lên (id lạ bỏ qua, camera thiếu giữ ở cuối)."""
    if not isinstance(ids, list):
        return {"error": "dữ liệu sai"}, 400
    with lock:
        lst = cams()
        pos = {i: k for k, i in enumerate(ids) if isinstance(i, str)}
        lst.sort(key=lambda c: pos.get(c["id"], len(pos)))
        save(CAMS_F, lst)
    return {"ok": True}, 200


CODEC = {}   # path MediaMTX -> codec hình (H264/H265...), nhớ lại khi path tạm tắt


def vcodec_of(path, info):
    for t in info.get("tracks") or []:
        if t not in ("Opus", "G711", "G722", "MPEG-4 Audio", "MPEG-1/2 Audio", "LPCM", "AC-3", "Speex", "Vorbis"):
            CODEC[path] = t
            break
    return CODEC.get(path, "")


def status():
    paths = {p["name"]: p for p in mtx("GET", "/v3/paths/list").get("items", [])}
    out = []
    for c in cams():
        p = paths.get(c["id"], {})
        lp = live_paths(c)
        codecs = {k: vcodec_of(v, paths.get(v, {})) if v else "" for k, v in lp.items()}
        out.append({k: c.get(k) for k in ("id", "name", "schedule", "enabled", "archive", "transport")} | {"mode": c.get("mode", "record"),
            "groups": cam_groups(c), "group": (cam_groups(c) or [""])[0], "views": views_of(c.get("views", 0)), "split": bool(c.get("split")), "hidden": bool(c.get("hidden")),
            "onvif_port": onvif_port_of(c) or 0, "onvif": onvif_known(c), "ptz": (_ptz_cache.get(c["id"]) or (0, ptz_stored(c) or {}))[1].get("ok"),
            "url": mask(c["url"]), "url_sub": mask(c.get("url_sub", "")), "stream": c.get("stream", "main"),
            "keep_days": keep_of(c), "online": bool(p.get("ready")), "recording": want_record(c), "paths": lp, "codecs": codecs,
            "bytes": p.get("bytesReceived", 0), "enc_opt": enc_mode(c), "enc": enc_status(c["id"]),
            "motion": motion_public(c["id"]),
            "ptz_proto": ptz_proto_of(c), "sdk_port": sdk_port_of(c), "snap_motion": bool(c.get("snap_motion")), "snap_gap": snap_gap_of(c), "snap_q": snap_q_of(c),
            "snap": snap_public(c), "sdk": HIK.public(c), "drive_days": drive_days_of(c),
            "drive_full_days": drive_full_of(c), "drive_pad": drive_pad_of(c),
            "live_detect": bool(c.get("live_detect")), "live_hours": c.get("live_hours", ""), "live": live_status(c),
            "zones": zones_of(c)})
    alert_status(out)                    # down_since: camera mất kết nối từ lúc nào (khối "Cảnh báo")
    sd = sd_mounted() or (sd_present() and sd_mount())
    return {"cams": out, "settings": settings(), "archive": state["archive"], "guard": state["guard"], "drive": drive_public(),
            "disk": {"free": free_gb(REC), "total": total_gb(REC)} | guard_public(),
            "sd": {"present": sd_present(), "on": sd_on(), "free": free_gb(SD_MNT) if sd else None, "total": total_gb(SD_MNT) if sd else None},
            "device": device() | {"mem": mem_info()} | uptimes(), "now": datetime.now().isoformat(timespec="seconds"),
            "hls_aac": bool(aac_conf())}


def days(cam):
    res = {}
    if not CAM_RE.match(cam or ""):
        return []
    for root, src in ((REC, "int"),) + (((SD_DIR, "sd"),) if sd_on() else ()):
        try:
            xs = os.listdir(os.path.join(root, cam))
        except OSError:                   # không có / thẻ đọc lỗi: vẫn trả các ngày nơi khác (bộ nhớ trong, Drive)
            continue
        for x in xs:
            if re.match(r"\d{4}-\d\d-\d\d$", x):
                res.setdefault(x, set()).add(src)
    if drive_ready():
        for x in drive_days(cam):
            res.setdefault(x, set()).add("drive")
    return [{"date": k, "where": sorted(v)} for k, v in sorted(res.items(), reverse=True)]


CAM_RE = re.compile(r"^[a-z0-9]+$")
DAY_RE = re.compile(r"^\d{4}-\d\d-\d\d$")


def segments(cam, day):
    out = []
    if not CAM_RE.match(cam or "") or not DAY_RE.match(day or ""):
        return out
    durs = durations_for(cam, day)
    meta = load(os.path.join(META, cam, day + ".json"), {})
    dfiles = drive_day_files(cam, day) if drive_ready() else {}
    if dfiles and not meta:
        meta = drive_meta_get(cam, day)        # ngày đã rời PhoneNVR: dữ liệu "có người" lấy từ Drive

    def alt(n, size):
        """Bản trên Drive (cùng cỡ) – trang dùng khi file trên PhoneNVR phát lỗi (vd. thẻ nhớ hỏng)."""
        d = dfiles.get(n)
        return {"alt": f"/media/drive/{cam}/{day}/{n}?v={size}"} if d and d[0] == size else {}

    def extra(n):
        m = meta.get(n)
        # scanned=False: chưa quét (đoạn đang ghi hoặc đang chờ tới lượt)
        return {"scanned": bool(m), "people": (m or {}).get("people", []), "audio": bool((m or {}).get("audio")),
                "thumb": (m or {}).get("thumb"), "shots": (m or {}).get("shots")} | np_extra(m)
    for st, p, size in segments_on_disk(REC, cam, day):
        n = os.path.basename(p)
        out.append({"start": st.isoformat(), "dur": durs.get(n, 0), "src": "int", "url": f"/media/int/{cam}/{day}/{n}?v={size}", "size": size} | extra(n) | alt(n, size))
    if sd_mounted():
        idx = load(os.path.join(SD_DIR, cam, day, "index.json"), {})
        for st, p, size in segments_on_disk(SD_DIR, cam, day):
            n = os.path.basename(p)
            dv = idx.get(n, 0)
            if not isinstance(dv, (int, float)) or dv < DUR_BAD:   # thẻ: index ghi sai từ bản cũ
                dv = durs.get(n) or 0
            out.append({"start": st.isoformat(), "dur": dv, "src": "sd", "url": f"/media/sd/{cam}/{day}/{n}?v={size}", "size": size} | extra(n) | alt(n, size))
    have = {x["url"].split("?")[0].rsplit("/", 1)[1] for x in out}
    for n, (size, dv) in dfiles.items():          # chỉ còn trên Drive
        if n in have:
            continue
        m = SEG_RE.match(n)
        h, mi, sc, frac = m.groups()
        st = datetime.strptime(f"{day} {h}:{mi}:{sc}", "%Y-%m-%d %H:%M:%S") + timedelta(microseconds=int(frac[:6].ljust(6, "0")))
        out.append({"start": st.isoformat(), "dur": dv or 900, "src": "drive", "url": f"/media/drive/{cam}/{day}/{n}?v={size}", "size": size} | extra(n))
    out.sort(key=lambda x: x["start"])
    # file đang ghi: thời lượng = tới hiện tại
    for x in out:
        if not x["dur"]:
            x["dur"] = max(0, (datetime.now() - datetime.fromisoformat(x["start"])).total_seconds()) if x["start"][:10] == date.today().isoformat() else 900
    return out


# ---------------- "Không phải người": quản trị đánh dấu ảnh sự kiện nhận nhầm ----------------
# Bấm trên ảnh sự kiện -> (1) xoá lần có người đó khỏi META/<cam>/<ngày>.json (people/shots/shot_boxes cùng chỉ số,
# ảnh -s<k>.jpg, các ảnh sau dồn lên 1 số), (2) nếu worker đã lưu ô người của ảnh (shot_boxes) thì nhớ vật đó:
# chép ảnh sang META/<cam>/ignore/<id>.jpg + thêm mục vào META/<cam>/ignore.json. Worker tự tính ảnh mẫu (descriptor)
# từ ảnh đã chép (cctv.py không có OpenCV) và bỏ các phát hiện trùng chỗ + trông giống ở các đoạn quét sau.
NP_ID_RE = re.compile(r"^[0-9a-f]{12}$")
NP_MAX = 100                  # mỗi camera nhớ tối đa 100 vật (bỏ cái cũ nhất)
np_lock = threading.Lock()


def np_extra(m):
    """Trường thêm cho /api/segments: ô người của từng ảnh (có = học được khi bấm "Không phải người") + số lần đã sửa."""
    m = m or {}
    return ({"shot_boxes": m["shot_boxes"]} if m.get("shot_boxes") else {}) | ({"rev": m["rev"]} if m.get("rev") else {})


def np_jpeg_size(b):
    """(rộng, cao) của ảnh JPEG đọc từ đoạn SOF, hoặc None."""
    i = 2
    while i + 9 < len(b) and b[i] == 0xFF:
        mk, ln = b[i + 1], int.from_bytes(b[i + 2:i + 4], "big")
        if 0xC0 <= mk <= 0xCF and mk not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
        i += 2 + ln
    return None


def np_save(path, data):
    """Ghi json gọn như worker (file ngày đọc nhiều lần), qua file tạm."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".nptmp"
    with open(tmp, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(tmp, path)


def np_load(cam):
    st = load(os.path.join(META, cam, "ignore.json"), {})
    return st if isinstance(st, dict) and isinstance(st.get("items"), list) else {"items": []}


def notperson_mark(d):
    """POST /api/notperson {cam, day, seg: tên đoạn .mp4, k: số thứ tự lần có người} -> ({ok, learned, seg}, mã)."""
    cam, day, seg, k = str(d.get("cam") or ""), str(d.get("day") or ""), str(d.get("seg") or ""), d.get("k")
    if not CAM_RE.match(cam) or not DAY_RE.match(day) or not SEG_RE.match(seg) or type(k) is not int or not 0 <= k < 10000:
        return {"error": "dữ liệu sai"}, 400
    if not any(c["id"] == cam for c in cams()):
        return {"error": "không có camera"}, 404
    mf, md = os.path.join(META, cam, day + ".json"), os.path.join(META, cam, day)
    with np_lock:
        m = load(mf, None)
        v = m.get(seg) if isinstance(m, dict) else None
        ppl = v.get("people") if isinstance(v, dict) else None
        if not isinstance(ppl, list) or k >= len(ppl):
            return {"error": "Không thấy sự kiện này trên PhoneNVR (đã bị quét lại, xoá, hoặc ngày đã chuyển hết lên Drive)"}, 404
        shots, sbs = v.get("shots"), v.get("shot_boxes")
        shots = shots if isinstance(shots, list) else None
        sbs = sbs if isinstance(sbs, list) and shots is not None and len(sbs) == len(shots) else None
        stem = seg[:-4]
        img = os.path.join(md, f"{stem}-s{k}.jpg")
        boxes = sbs[k] if sbs and k < len(sbs) else None
        learned = False
        if boxes and isinstance(boxes, list) and shots and k < len(shots) and shots[k] is not None:
            try:
                b = open(img, "rb").read()
            except OSError:
                b = None
            wh = np_jpeg_size(b) if b else None
            if wh:
                iid = secrets.token_hex(6)
                os.makedirs(os.path.join(META, cam, "ignore"), exist_ok=True)
                with open(os.path.join(META, cam, "ignore", iid + ".jpg"), "wb") as f:
                    f.write(b)
                st = np_load(cam)
                st["items"].append({"id": iid, "img": iid, "boxes": [[int(x) for x in bb[:4]] for bb in boxes if isinstance(bb, list) and len(bb) >= 4],
                                    "w": wh[0], "h": wh[1], "fw": 640, "day": day, "seg": seg, "t": shots[k], "at": int(time.time())})
                for old in st["items"][:-NP_MAX]:
                    try:
                        os.remove(os.path.join(META, cam, "ignore", old.get("img", "") + ".jpg"))
                    except OSError:
                        pass
                st["items"] = st["items"][-NP_MAX:]
                np_save(os.path.join(META, cam, "ignore.json"), st)
                learned = True
        # bỏ lần có người thứ k: các mảng song song cùng bỏ phần tử k, ảnh sau dồn lên một số
        ppl.pop(k)
        n = len(shots) if shots is not None else 0
        if shots is not None and k < n:
            shots.pop(k)
            if sbs is not None:
                sbs.pop(k)
        try:
            os.remove(img)
        except OSError:
            pass
        for j in range(k + 1, n):
            src = os.path.join(md, f"{stem}-s{j}.jpg")
            if os.path.exists(src):
                os.replace(src, os.path.join(md, f"{stem}-s{j - 1}.jpg"))
        if shots is not None and not shots:
            v.pop("shots", None)
            v.pop("shot_boxes", None)
        elif sbs is None:
            v.pop("shot_boxes", None)
        v["rev"] = int(v.get("rev") or 0) + 1          # trang đổi địa chỉ ảnh theo rev (ảnh -s<k> giờ là ảnh khác)
        v["np"] = int(v.get("np") or 0) + 1            # số lần quản trị đã đánh dấu "không phải người" ở đoạn này
        np_save(mf, m)
    log(f"Không phải người: {cam}/{day}/{seg} lần {k}" + (" (đã nhớ vật này)" if learned else " (ảnh cũ chưa có ô người: chỉ xoá)"))
    return {"ok": True, "learned": learned, "seg": {"people": v.get("people", []), "shots": v.get("shots"),
                                                   "shot_boxes": v.get("shot_boxes"), "rev": v["rev"]}}, 200


def notperson_list(cam):
    """GET /api/notperson?cam=: các vật đã đánh dấu của camera, mới nhất trước."""
    if not CAM_RE.match(cam or ""):
        return {"error": "dữ liệu sai"}, 400
    out = []
    for e in reversed(np_load(cam)["items"]):
        if isinstance(e, dict) and NP_ID_RE.match(str(e.get("id", ""))):
            out.append({"id": e["id"], "boxes": e.get("boxes") or [], "w": e.get("w"), "h": e.get("h"), "fw": e.get("fw", 640),
                        "day": e.get("day"), "seg": e.get("seg"), "t": e.get("t"), "at": e.get("at"),
                        "img": f"/api/notperson/{cam}/{e.get('img', e['id'])}.jpg"})
    return {"items": out}, 200


def notperson_unmark(cam, iid):
    """POST /api/notperson/<cam>/<id>/delete: bỏ đánh dấu (worker lại báo vật đó như thường ở các đoạn quét sau)."""
    with np_lock:
        st = np_load(cam)
        e = next((x for x in st["items"] if isinstance(x, dict) and x.get("id") == iid), None)
        if not e:
            return {"error": "Không có mục này"}, 404
        st["items"].remove(e)
        img = str(e.get("img") or iid)
        if NP_ID_RE.match(img) and not any(isinstance(x, dict) and x.get("img") == img for x in st["items"]):
            try:
                os.remove(os.path.join(META, cam, "ignore", img + ".jpg"))
            except OSError:
                pass
        np_save(os.path.join(META, cam, "ignore.json"), st)
    log(f"Bỏ đánh dấu không phải người: {cam}/{iid}")
    return {"ok": True}, 200


# ---------------- Tải một đoạn video (trang Xem lại) ----------------
# GET /api/export?cam=&day=&start=<giây trong ngày>&end=<giây>          -> trả file mp4 luôn (tải xong thì xoá)
# GET /api/export?...&prep=1                                              -> làm file, trả JSON {url, name, size}
# GET /api/export?cam=&id=<mã>                                            -> tải file đã làm (giữ EXPORT_KEEP giây, Range được)
# Ghép các đoạn 15 phút bằng ffmpeg concat CHỈ CHÉP LUỒNG hình (không chuyển mã), cắt theo khung khoá gần nhất
# (lệch vài giây). Tiếng AAC thì chép; G711/PCM thì đổi sang AAC 32k mono (rất nhẹ); lỗi tiếng thì bỏ tiếng.
# Đoạn chỉ còn trên Drive: ffmpeg đọc qua `rclone serve http` (127.0.0.1) như lúc phát lại.
EXPORT_DIR = "/tmp/cctv-export"
EXPORT_MAX = 1800          # dài nhất 30 phút
EXPORT_KEEP = 900          # file làm sẵn (prep) giữ 15 phút để tải lại / iPhone hỏi Range
EXPORT_TIMEOUT = 900       # ffmpeg chạy quá chừng này thì dừng
export_sem = threading.BoundedSemaphore(2)   # tối đa 2 lượt xuất cùng lúc (PhoneNVR yếu, đọc đĩa nhiều)
export_jobs = {}           # mã -> {"path", "name", "user", "cam", "t"}
export_lock = threading.Lock()


def export_args(q):
    """Kiểm tham số: trả (cam, day, start, end) hoặc chuỗi lỗi."""
    cam, day = q.get("cam", ""), q.get("day", "")
    if not CAM_RE.match(cam) or not DAY_RE.match(day):
        return "Thiếu hoặc sai camera/ngày"
    try:
        datetime.strptime(day, "%Y-%m-%d")
        a, b = float(q.get("start", "")), float(q.get("end", ""))
    except ValueError:
        return "Sai giờ bắt đầu/kết thúc"
    if not (0 <= a < b <= 86400):
        return "Giờ kết thúc phải sau giờ bắt đầu, trong cùng một ngày"
    if b - a < 1:
        return "Đoạn quá ngắn"
    if b - a > EXPORT_MAX:
        return f"Chỉ tải được tối đa {EXPORT_MAX // 60} phút mỗi lần"
    return cam, day, a, b


def export_plan(cam, day, a, b):
    """Các đoạn ghi phủ [a, b) (giây trong ngày `day`), kèm điểm cắt trong từng đoạn.
    [{"name", "src", "path" (None nếu chỉ còn trên Drive), "rel" (cam/ngày/tên), "in", "out" (None = tới hết), "size", "dur", "bytes" (ước lượng)}]"""
    d0 = datetime.strptime(day, "%Y-%m-%d")
    days_ = [day]
    if a < 1800:                              # đoạn bắt đầu trước 0 giờ (thư mục ngày hôm trước) phủ sang đầu ngày
        days_.insert(0, (d0 - timedelta(days=1)).strftime("%Y-%m-%d"))
    parts, seen = [], set()
    for dd in days_:
        for x in segments(cam, dd):
            n = x["url"].split("?")[0].rsplit("/", 1)[1]
            s0 = (datetime.fromisoformat(x["start"]) - d0).total_seconds()
            s1 = s0 + (x["dur"] or 0)
            if min(b, s1) - max(a, s0) < 0.5 or (dd, n) in seen:   # chỉ chạm mép (tên file lệch vài µs): bỏ
                continue
            seen.add((dd, n))
            root = {"int": REC, "sd": SD_DIR}.get(x["src"])
            path = os.path.join(root, cam, dd, n) if root else None
            i, o = max(0.0, a - s0), (b - s0 if b < s1 else None)
            took = min(b, s1) - max(a, s0)
            parts.append({"name": n, "src": x["src"], "path": path, "rel": f"{cam}/{dd}/{n}", "in": round(i, 3),
                          "out": None if o is None else round(o, 3), "size": x["size"], "dur": x["dur"],
                          "bytes": int(x["size"] * took / max(x["dur"] or 0, 1))})
    parts.sort(key=lambda p: (p["rel"].split("/")[1], p["name"]))
    return parts


def export_slug(s):
    """Tên camera -> chữ không dấu cho tên file (an toàn trên mọi máy)."""
    import unicodedata
    s = unicodedata.normalize("NFD", (s or "").replace("đ", "d").replace("Đ", "D"))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:40] or "camera"


def export_name(cam, day, a):
    c = next((x for x in cams() if x["id"] == cam), None)
    t = int(a)
    return f"{export_slug(c['name'] if c else cam)}_{day}_{t // 3600:02d}-{t % 3600 // 60:02d}-{t % 60:02d}.mp4"


def export_clean(now=None):
    """Xoá file xuất cũ hơn EXPORT_KEEP (và mục trong export_jobs)."""
    now = now or time.time()
    with export_lock:
        for k, j in list(export_jobs.items()):
            if now - j["t"] > EXPORT_KEEP:
                export_jobs.pop(k, None)
    try:
        names = os.listdir(EXPORT_DIR)
    except OSError:
        return
    live = {j["path"] for j in export_jobs.values()}
    for n in names:
        p = os.path.join(EXPORT_DIR, n)
        try:
            if p not in live and now - os.path.getmtime(p) > EXPORT_KEEP:
                os.remove(p)
        except OSError:
            pass


def export_ffmpeg(cmd, use_drive):
    """Chạy ffmpeg (nice), giữ rclone serve còn thức khi đọc từ Drive. Trả (mã thoát, stderr)."""
    try:
        p = subprocess.Popen(["nice", "-n", "10"] + cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    except OSError as e:
        return -1, str(e)
    t0 = time.time()
    while True:
        try:
            _, err = p.communicate(timeout=5)
            return p.returncode, err or ""
        except subprocess.TimeoutExpired:
            if use_drive:
                drive_srv["t"] = time.time()
            if time.time() - t0 > EXPORT_TIMEOUT:
                p.kill(); p.communicate()
                return -1, "quá thời gian"


def export_make(cam, day, a, b):
    """Ghép đoạn [a, b) ra file mp4 trong EXPORT_DIR. Trả {"path", "name", "size", "secs", "audio"} hoặc {"error", "code"}."""
    parts = export_plan(cam, day, a, b)
    if not parts:
        return {"error": "Không có bản ghi trong khoảng này", "code": 404}
    need = sum(p["bytes"] for p in parts) / 1e9 * 1.05 + 0.05
    if (free_gb(EXPORT_DIR if os.path.isdir(EXPORT_DIR) else "/tmp") or 0) - need < guard_levels()[1]:
        return {"error": "Bộ nhớ PhoneNVR đang gần mức tối thiểu, chưa tải đoạn được: chọn ngắn hơn hoặc thử lại sau", "code": 507}
    use_drive = any(p["path"] is None for p in parts)
    if use_drive and not drive_serve():
        return {"error": "Đoạn này chỉ còn trên Google Drive mà PhoneNVR chưa kết nối được Drive", "code": 503}
    srcs = [p["path"] or f"http://127.0.0.1:{DRIVE_SERVE_PORT}/" + urllib.parse.quote(p["rel"]) for p in parts]
    # concat chép luồng cần mọi đoạn cùng kiểu hình (đổi cỡ/mã hoá giữa chừng sẽ hỏng file)
    local = [p["path"] for p in parts if p["path"]]
    kinds = {(vcodec(x), _probe(x, "v:0", "stream=width,height")) for x in local}
    if len(kinds) > 1:
        return {"error": "Camera đổi kiểu hình (độ phân giải/mã hoá) trong khoảng này, hãy chọn ngắn hơn", "code": 409}
    vc = next(iter(kinds))[0] if kinds else ""
    ac = _probe(local[0] if local else srcs[0], "a:0", "stream=codec_name") or ""
    if not vc and not local:
        vc = _probe(srcs[0], "v:0", "stream=codec_name") or ""
    if not vc:
        return {"error": "Không đọc được đoạn ghi", "code": 500}
    os.makedirs(EXPORT_DIR, exist_ok=True)
    export_clean()
    key = secrets.token_hex(8)
    lst, out = os.path.join(EXPORT_DIR, key + ".txt"), os.path.join(EXPORT_DIR, key + ".mp4")
    with open(lst, "w") as f:
        for p, s in zip(parts, srcs):
            f.write("file '" + s.replace("'", "'\\''") + "'\n")
            if p["in"] > 0:
                f.write(f"inpoint {p['in']}\n")
            if p["out"] is not None:
                f.write(f"outpoint {p['out']}\n")
    base = ["ffmpeg", "-v", "error", "-y", "-protocol_whitelist", "file,http,tcp", "-f", "concat", "-safe", "0", "-i", lst,
            "-map", "0:v:0", "-c:v", "copy", "-threads", "2"] + (["-tag:v", "hvc1"] if vc == "hevc" else [])
    tail = ["-movflags", "+faststart", "-f", "mp4", out]
    t0 = time.time()
    aud = []
    if ac:
        aud = ["-map", "0:a:0?"] + (["-c:a", "copy"] if ac == "aac" else ["-c:a", "aac", "-b:a", "32k", "-ac", "1"])
    try:
        rc, err = export_ffmpeg(base + aud + tail, use_drive)
        audio = bool(ac)
        if rc != 0 and aud:                   # tiếng lỗi: làm lại chỉ hình
            log(f"xuất {cam} {day}: lỗi tiếng ({err.strip()[-160:]}), bỏ tiếng")
            rc, err = export_ffmpeg(base + ["-an"] + tail, use_drive)
            audio = False
    finally:
        try:
            os.remove(lst)
        except OSError:
            pass
    if rc != 0 or not os.path.exists(out):
        log(f"xuất {cam} {day} {a:.0f}-{b:.0f}: lỗi {err.strip()[-200:]}")
        try:
            os.remove(out)
        except OSError:
            pass
        return {"error": "Không ghép được đoạn video" + (" (đọc từ Google Drive lỗi)" if use_drive else ""), "code": 500}
    secs = round(time.time() - t0, 1)
    size = os.path.getsize(out)
    log(f"xuất {cam} {day} {a:.0f}-{b:.0f} ({len(parts)} đoạn{', có Drive' if use_drive else ''}): {size // 1048576} MB, {secs} s")
    return {"path": out, "key": key, "name": export_name(cam, day, a), "size": size, "secs": secs, "audio": audio}


def export_send(h, path, name, rng=None):
    """Gửi file mp4 dạng tải về (Content-Disposition: attachment), có Range."""
    try:
        size = os.path.getsize(path)
        f = open(path, "rb")
    except OSError:
        return h.send_error(404)
    with f:
        start, end = 0, size - 1
        m = re.match(r"^bytes=(\d*)-(\d*)$", (rng or "").split(",")[0].strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                h.send_response(416)
                h.send_header("Content-Range", f"bytes */{size}")
                h.end_headers()
                return
            h.send_response(206)
            h.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            h.send_response(200)
        h.send_header("Content-Type", "video/mp4")
        h.send_header("Accept-Ranges", "bytes")
        h.send_header("Content-Length", str(end - start + 1))
        h.send_header("Cache-Control", "no-store")
        h.send_header("Content-Disposition", f'attachment; filename="{name}"')
        h.end_headers()
        f.seek(start)
        left = end - start + 1
        try:
            while left > 0:
                b = f.read(min(262144, left))
                if not b:
                    break
                h.wfile.write(b)
                left -= len(b)
        except (BrokenPipeError, ConnectionResetError):
            pass


def export_http(h, q):
    """Định tuyến /api/export (quyền xem camera đã kiểm ở get_allowed)."""
    me = h.user() or {}
    if q.get("id"):
        with export_lock:
            j = export_jobs.get(q["id"])
        if not j or j["cam"] != q.get("cam") or j["user"] != me.get("id") or not os.path.exists(j["path"]):
            return h.send_json({"error": "File đã hết hạn, hãy tải lại"}, 404)
        return export_send(h, j["path"], j["name"], h.headers.get("Range"))
    r = export_args(q)
    if isinstance(r, str):
        return h.send_json({"error": r}, 400)
    if not export_sem.acquire(blocking=False):
        return h.send_json({"error": "Đang xuất đoạn khác, thử lại sau ít phút"}, 429)
    try:
        res = export_make(*r)
    finally:
        export_sem.release()
    if "error" in res:
        return h.send_json({"error": res["error"]}, res["code"])
    if q.get("prep"):
        with export_lock:
            export_jobs[res["key"]] = {"path": res["path"], "name": res["name"], "user": me.get("id"), "cam": r[0], "t": time.time()}
        t = threading.Timer(EXPORT_KEEP + 30, export_clean)   # không ai xuất tiếp thì vẫn dọn file hết hạn
        t.daemon = True
        t.start()
        return h.send_json({"ok": True, "url": f"/api/export?cam={r[0]}&id={res['key']}", "name": res["name"], "size": res["size"],
                            "secs": res["secs"], "audio": res["audio"]})
    try:
        export_send(h, res["path"], res["name"])
    finally:
        try:
            os.remove(res["path"])
        except OSError:
            pass


# ---------------- Mật khẩu ----------------
def auth():
    return load(AUTH_F, None)


def hash_pw(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()


def set_password():
    print("Đặt mật khẩu cho trang camera (ít nhất 8 ký tự).")
    while True:
        a = getpass.getpass("Mật khẩu mới: ")
        if len(a) < 8:
            print("Ngắn quá, cần ít nhất 8 ký tự."); continue
        if getpass.getpass("Nhập lại: ") != a:
            print("Hai lần không khớp, nhập lại."); continue
        break
    store_password(a)
    print("Đã lưu. Mọi thiết bị đang đăng nhập sẽ phải đăng nhập lại.")


def store_password(pw):
    salt = secrets.token_hex(16)
    save(AUTH_F, {"salt": salt, "hash": hash_pw(pw, salt), "secret": secrets.token_hex(32)})


def new_setup_code(hours=24):
    code = "-".join(secrets.token_hex(2).upper() for _ in range(3))
    save(SETUP_F, {"hash": hashlib.sha256(code.encode()).hexdigest(), "exp": time.time() + hours * 3600})
    return code


def setup_code_ok(code):
    s = load(SETUP_F, None)
    if not s or time.time() > s["exp"]:
        return False
    return hmac.compare_digest(hashlib.sha256(code.strip().upper().encode()).hexdigest(), s["hash"])


def make_token(a):
    ts = str(int(time.time()))
    return ts + "." + hmac.new(bytes.fromhex(a["secret"]), ts.encode(), "sha256").hexdigest()


def token_ok(tok):
    a = auth()
    if not a or not tok or "." not in tok:
        return False
    ts, sig = tok.split(".", 1)
    good = hmac.new(bytes.fromhex(a["secret"]), ts.encode(), "sha256").hexdigest()
    return hmac.compare_digest(sig, good) and ts.isdigit() and time.time() - int(ts) < SESSION_DAYS * 86400


# ---------------- Người xem (nhiều tài khoản) ----------------
# Quản trị: mật khẩu trong auth.json, phiên "ts.sig" như trước. Người xem: users.json, phiên "u.<id>.<ver>.<ts>.<sig>";
# tăng ver (đổi mật khẩu, khoá, cấp mã mới) là mọi thiết bị của người đó bị đăng xuất.
# Người xem chỉ được: Trực tiếp, Xem lại, Sự kiện của các nhóm được cho phép (groups=None: mọi nhóm; "" = Chưa nhóm).
UNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,29}$")
ADMIN = {"id": "admin", "role": "admin", "name": "Quản trị", "groups": None}


def users_db():
    db = load(USERS_F, None) or {}
    if not db.get("secret"):
        db = {"secret": secrets.token_hex(32), "users": db.get("users", [])}
        save(USERS_F, db)
    db.setdefault("users", [])
    return db


def user_pub(u):
    inv = u.get("invite") or {}
    return {"id": u["id"], "name": u["name"], "username": u["username"], "groups": u.get("groups"),
            "disabled": bool(u.get("disabled")), "has_pw": bool(u.get("hash")),
            "invite_exp": inv.get("exp") if inv and time.time() < inv.get("exp", 0) else None,
            "last_login": u.get("last_login"), "last_ip": u.get("last_ip", "")}


def new_invite(u, hours=48):
    code = "-".join(secrets.token_hex(2).upper() for _ in range(3))
    u["invite"] = {"hash": hashlib.sha256(code.encode()).hexdigest(), "exp": time.time() + hours * 3600}
    return code


def cam_groups(c):
    """Các nhóm của camera (một camera thuộc được nhiều nhóm). Dữ liệu cũ: "group" là một chuỗi."""
    g = c.get("groups")
    if g is None:
        g = [c.get("group")] if c.get("group") else []
    return [x for x in g if isinstance(x, str) and x]


def clean_cam_groups(g):
    """Danh sách nhóm gửi lên khi lưu camera: bỏ khoảng trắng thừa, trùng, rỗng; giữ thứ tự; tối đa 12 nhóm × 30 ký tự."""
    if isinstance(g, str):
        g = [g]
    if not isinstance(g, list):
        raise ValueError("Nhóm không hợp lệ")
    out = []
    for x in g:
        x = re.sub(r"\s+", " ", str(x or "")).strip()[:30]
        if x and x.lower() not in (y.lower() for y in out):
            out.append(x)
    if len(out) > 12:
        raise ValueError("Tối đa 12 nhóm cho một camera")
    return out


def clean_groups(g):
    if g is None:
        return None
    if not isinstance(g, list):
        raise ValueError("nhóm sai")
    return sorted({re.sub(r"\s+", " ", str(x)).strip()[:30] for x in g})


def save_user(d):
    """Thêm (trả mã mời) hoặc sửa người xem: tên hiển thị, tên đăng nhập, nhóm được xem."""
    name = re.sub(r"\s+", " ", str(d.get("name") or "")).strip()[:40]
    uname = str(d.get("username") or "").strip().lower()
    if not name:
        return {"error": "Thiếu tên"}, 400
    if not UNAME_RE.match(uname) or uname == "admin":
        return {"error": "Tên đăng nhập 2–30 ký tự: chữ thường không dấu, số, dấu . _ -"}, 400
    try:
        groups = clean_groups(d.get("groups"))
    except ValueError as e:
        return {"error": str(e)}, 400
    with lock:
        db = users_db()
        if any(x["username"] == uname and x["id"] != d.get("id") for x in db["users"]):
            return {"error": "Tên đăng nhập đã có người dùng"}, 400
        u = next((x for x in db["users"] if x["id"] == d.get("id")), None) if d.get("id") else None
        if d.get("id") and not u:
            return {"error": "Không có người dùng này"}, 404
        code = None
        if not u:
            u = {"id": "u" + secrets.token_hex(4), "ver": 1, "created": int(time.time())}
            code = new_invite(u)
            db["users"].append(u)
        u.update({"name": name, "username": uname, "groups": groups})
        save(USERS_F, db)
    log(f"{'thêm' if code else 'sửa'} người xem {uname} (nhóm: {'tất cả' if groups is None else ', '.join(groups) or '—'})")
    return {"ok": True, "user": user_pub(u)} | ({"code": code} if code else {}), 200


def user_action(uid, act, d):
    with lock:
        db = users_db()
        u = next((x for x in db["users"] if x["id"] == uid), None)
        if not u:
            return {"error": "Không có người dùng này"}, 404
        out = {"ok": True}
        if act == "delete":
            db["users"].remove(u)
        elif act == "disable":
            u["disabled"] = bool(d.get("disabled"))
            u["ver"] = u.get("ver", 1) + 1
        elif act == "invite":   # cấp mã mới = đặt lại mật khẩu: bỏ mật khẩu cũ, đăng xuất mọi thiết bị
            u.pop("hash", None); u.pop("salt", None)
            u["ver"] = u.get("ver", 1) + 1
            out["code"] = new_invite(u)
        else:
            return {"error": "thao tác sai"}, 400
        save(USERS_F, db)
    log(f"người xem {u['username']}: {dict(delete='xoá', disable='khoá' if d.get('disabled') else 'mở khoá', invite='cấp mã mời mới')[act]}")
    return out, 200


def make_utoken(db, u):
    ts = str(int(time.time()))
    msg = f"{u['id']}.{u.get('ver', 1)}.{ts}"
    return "u." + msg + "." + hmac.new(bytes.fromhex(db["secret"]), msg.encode(), "sha256").hexdigest()


def session_user(tok):
    """Cookie -> người dùng (ADMIN hoặc người xem) hoặc None."""
    if not tok:
        return None
    if tok.startswith("u."):
        parts = tok.split(".")
        if len(parts) != 5:
            return None
        _, uid, ver, ts, sig = parts
        db = load(USERS_F, None)
        if not db or not db.get("secret"):
            return None
        msg = f"{uid}.{ver}.{ts}"
        if not hmac.compare_digest(sig, hmac.new(bytes.fromhex(db["secret"]), msg.encode(), "sha256").hexdigest()):
            return None
        u = next((x for x in db.get("users", []) if x["id"] == uid), None)
        if not u or u.get("disabled") or not u.get("hash") or str(u.get("ver", 1)) != ver:
            return None
        if not ts.isdigit() or time.time() - int(ts) > SESSION_DAYS * 86400:
            return None
        return {"id": u["id"], "role": "viewer", "name": u["name"], "username": u["username"], "groups": u.get("groups")}
    return ADMIN if token_ok(tok) else None


def cam_allowed(user, cid):
    """Người dùng có được xem camera (hoặc path <id>_alt) này không."""
    if not user:
        return False
    cid = cid[:-len(AAC)] if cid.endswith(AAC) else cid
    cid = cid[:-len(ALT)] if cid.endswith(ALT) else cid
    c = next((x for x in cams() if x["id"] == cid), None)
    if not c:
        return user["role"] == "admin"
    return user["groups"] is None or any(g in user["groups"] for g in (cam_groups(c) or [""]))


_own = {"t": 0.0, "ips": frozenset()}


def own_ips():
    """IP của chính PhoneNVR mà đường hầm SSH dùng (ssh trên PhoneNVR nối vào IP LAN của PhoneNVR). Nhớ 60 giây."""
    if time.time() - _own["t"] > 60:
        ips = set()
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(("192.0.2.1", 9))          # không gửi gói nào, chỉ hỏi bảng định tuyến
                ips.add(s.getsockname()[0])
            finally:
                s.close()
        except OSError:
            pass
        _own.update(t=time.time(), ips=frozenset(ips))
    return _own["ips"]


def relay_on():
    return bool(load(RELAY_F, {}).get("hash"))


def relay_ok(pw):
    h = load(RELAY_F, {}).get("hash")
    return bool(h) and len(pw) >= 32 and hmac.compare_digest(hashlib.sha256(pw.encode()).hexdigest(), h)


def mtx_auth(d):
    """MediaMTX hỏi (authMethod: http) trước mỗi lượt đọc/ghi/API. True = cho phép.
    - Từ chính PhoneNVR (127.0.0.1/::1): đọc, xem lại, API như trước (trang web đi qua cctv.py nên luôn là localhost).
    - Máy khác (LAN/Tailscale trong ALLOWED): CHỈ đọc trực tiếp qua RTSP, mật khẩu = phiên đăng nhập (cookie cctv_s)
      còn hạn, và tài khoản đó được xem camera của path (cả <id>_alt). App Android TV dùng đường này.
    - Đẩy luồng (publish) bị cấm hết: camera do MediaMTX tự kéo về, không ai cần đẩy."""
    if not isinstance(d, dict):
        return False
    try:
        ip = ipaddress.ip_address(str(d.get("ip") or "").replace("::ffff:", ""))
    except ValueError:
        return False
    action, path = d.get("action"), str(d.get("path") or "")
    # MediaMTX trên VPS kéo luồng qua đường hầm SSH: một bản mỗi camera cho mọi người xem từ xa (WebRTC phát từ VPS).
    # Chỉ đọc, chỉ RTSP, chỉ path camera, chỉ từ đường hầm (IP của chính PhoneNVR), đúng mã bí mật. Quyền từng người xem
    # được kiểm ở /api/camauth (nginx hỏi trước mỗi lần mở WebRTC).
    if (d.get("user") == "relay" and action == "read" and d.get("protocol") == "rtsp" and str(ip) in own_ips()
            and re.match(r"^[a-z0-9]+(_alt)?$", path) and relay_ok(str(d.get("password") or ""))):
        return True
    if ip.is_loopback:
        # ffmpeg của path AAC (chạy trên chính PhoneNVR) đẩy luồng đã đổi tiếng vào "<path>_aac"; ngoài ra không ai được đẩy
        return action in ("read", "playback", "api", "metrics") or (action == "publish" and bool(re.match(r"^[a-z0-9]+(_alt)?_aac$", path)))
    if action != "read" or d.get("protocol") != "rtsp" or not any(ip in n for n in ALLOWED):
        return False
    if not re.match(r"^[a-z0-9]+(_alt)?$", path):
        return False
    u = session_user(str(d.get("password") or d.get("token") or ""))
    return bool(u) and cam_allowed(u, path)


def status_for(user):
    s = status()
    s["me"] = {k: user.get(k) for k in ("id", "role", "name", "username")}
    if user["role"] != "admin":
        s["cams"] = [c | {"url": "", "url_sub": "", "enc": "", "enc_opt": "", "motion": None,
                          "ptz_proto": "", "sdk_port": 0, "snap_motion": False, "snap_gap": 0, "snap_q": 0, "sdk": None, "drive_days": 0,
                          "live_detect": False, "live_hours": "", "live": None} for c in s["cams"] if cam_allowed(user, c["id"])]
        s["archive"] = s["guard"] = ""
        s["drive"] = None
    return s


LOGIN_HTML = """<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Đăng nhập – Camera nhà</title><meta name="pnvr-i18n" content="{}"><script src="/static/i18n.js"></script>__HEAD__<style>body{font:16px system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0;background:#12151b;color:#e8ebf1}
form{background:#1b1f27;padding:28px;border-radius:14px;width:min(340px,90vw);border:1px solid #2c323d}h1{font-size:19px;margin:0 0 16px}
input,button{width:100%;font:inherit;padding:11px;border-radius:9px;border:1px solid #2c323d;background:#12151b;color:inherit;box-sizing:border-box}
#l{display:block;margin:16px auto 0;font:14px system-ui,sans-serif;padding:6px;border-radius:8px;border:1px solid #2c323d;background:#12151b;color:#98a0b3}
button{margin-top:12px;background:#5b8cff;border-color:#5b8cff;color:#fff;cursor:pointer}#e{color:#fb923c;font-size:14px;min-height:20px;margin-top:10px}</style></head>
<body><form id=f><h1>📹 Camera nhà</h1>__BODY__<select id=l translate=no aria-label="Ngôn ngữ · Language"></select></form><script>
const f=document.getElementById('f');f.onsubmit=async e=>{e.preventDefault();const setup=!!f.code,inv=!!f.inv;
if(setup&&f.pw.value!==f.pw2.value){document.getElementById('e').textContent='Hai mật khẩu không khớp';return}
const r=await fetch(inv?'/api/invite':setup?'/api/setup':'/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(setup?{code:f.code.value,password:f.pw.value,lang:I18N.lang}:{username:f.un.value,password:f.pw.value})});
const j=await r.json();if(j.ok)location.href='/';else document.getElementById('e').textContent=j.error||'Sai mật khẩu';};
const l=document.getElementById('l');for(const [k,n] of Object.entries(I18N.langs))l.add(new Option(n,k,false,k===I18N.lang));l.onchange=()=>{I18N.set(l.value);location.reload()};</script></body></html>"""
LOGIN_FORM = ('<input name=un autocomplete=username autocapitalize=none autocorrect=off placeholder="Tên đăng nhập (quản trị: để trống)" style="margin-bottom:10px">'
              '<input id=pw name=pw type=password autocomplete=current-password placeholder="Mật khẩu" autofocus required><button>Đăng nhập</button><div id=e></div>'
              '<p style="margin:14px 0 0;font-size:14px;text-align:center"><a href="/?invite=1" style="color:#8fb0ff">Có mã mời? Đặt mật khẩu lần đầu</a></p>')
INVITE_FORM = ('<input type=hidden name=inv value=1><p style="margin:0 0 12px;color:#98a0b3;font-size:14px">Nhập mã mời quản trị gửi cho bạn rồi đặt mật khẩu (ít nhất 8 ký tự).</p>'
               '<input name=code placeholder="Mã mời (VD: 1A2B-3C4D-5E6F)" autocomplete=off autocapitalize=characters required style="margin-bottom:10px">'
               '<input name=pw type=password autocomplete=new-password placeholder="Mật khẩu mới" required style="margin-bottom:10px">'
               '<input name=pw2 type=password autocomplete=new-password placeholder="Nhập lại mật khẩu" required>'
               '<button>Đặt mật khẩu và vào xem</button><div id=e></div>'
               '<p style="margin:14px 0 0;font-size:14px;text-align:center"><a href="/" style="color:#8fb0ff">Quay lại đăng nhập</a></p>')
NO_PW = ('<p style="margin:0 0 12px;color:#98a0b3;font-size:14px">Lần đầu: nhập mã kích hoạt rồi đặt mật khẩu (ít nhất 8 ký tự).</p>'
         '<input name=code placeholder="Mã kích hoạt (VD: 1A2B-3C4D-5E6F)" autocomplete=off required style="margin-bottom:10px">'
         '<input name=pw type=password autocomplete=new-password placeholder="Mật khẩu mới" required style="margin-bottom:10px">'
         '<input name=pw2 type=password autocomplete=new-password placeholder="Nhập lại mật khẩu" required>'
         '<button>Đặt mật khẩu</button><div id=e></div>')


APP_HEAD = """<link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/static/icon-180.png">
<link rel="icon" type="image/png" href="/static/favicon.png"><meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-status-bar-style" content="black">
<meta name="apple-mobile-web-app-title" content="Camera"><meta name="theme-color" content="#12151b">"""
LOGIN_HTML = LOGIN_HTML.replace("__HEAD__", APP_HEAD)
MANIFEST = {"name": "Camera nhà", "short_name": "Camera", "start_url": "/", "scope": "/", "display": "standalone",
            "background_color": "#12151b", "theme_color": "#12151b",
            "icons": [{"src": "/static/icon-180.png", "sizes": "180x180", "type": "image/png"},
                      {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"},
                      {"src": "/static/icon-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]}


class H(BaseHTTPRequestHandler):
    server_version = "PhoneNVR"

    def log_message(self, *a):
        pass

    def allowed(self):
        try:
            ip = ipaddress.ip_address(self.client_address[0].replace("::ffff:", ""))
            return any(ip in n for n in ALLOWED)
        except ValueError:
            return False

    def camauth(self):
        """nginx (auth_request) hỏi trước khi chuyển WHEP sang MediaMTX trên VPS: người này có được xem path này không.
        Path lấy ở X-Original-URI (/api/whep/<path>). 204 = được, 401 = chưa đăng nhập, 403 = không được xem."""
        m = re.match(r"^/api/whep/([a-z0-9]+(?:_alt)?)$", urllib.parse.urlparse(self.headers.get("X-Original-URI") or "").path)
        code = 403 if not m else 401 if not self.authed() else 204 if cam_allowed(self.user(), m.group(1)) else 403
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def rtc_mode(self):
        """True = WebRTC thẳng tới PhoneNVR (trong nhà/Tailscale); "relay" = qua tên miền, WebRTC phát từ VPS;
        False = qua tên miền nhưng chưa có VPS phát WebRTC -> giao diện dùng HLS."""
        return True if not self.proxied() else "relay" if relay_on() else False

    def proxied(self):
        """Yêu cầu đi qua đường hầm SSH ngược từ VPS (ops/tunnel): ssh chạy trên chính PhoneNVR và nối vào IP LAN của PhoneNVR,
        nên IP nguồn = IP đích và không phải loopback. Chỉ khi đó mới tin X-Forwarded-For (nginx trên VPS ghi đè, không nối thêm)."""
        if not hasattr(self, "_px"):
            try:
                peer = ipaddress.ip_address(self.client_address[0].replace("::ffff:", ""))
                me = ipaddress.ip_address(self.connection.getsockname()[0].replace("::ffff:", ""))
                self._px = peer == me and not peer.is_loopback
            except (ValueError, OSError, AttributeError):
                self._px = False
        return self._px

    def cip(self):
        """IP thật để khoá đăng nhập sai và ghi log: qua đường hầm thì lấy ở X-Forwarded-For, còn lại là IP kết nối."""
        if self.proxied():
            xf = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            try:
                return str(ipaddress.ip_address(xf))
            except ValueError:
                return "tên miền"
        return self.client_address[0]

    def user(self):
        if not hasattr(self, "_user"):
            self._user = None
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE:
                    self._user = session_user(v)
                    if self._user:
                        break
            if self._user and self._user["role"] == "admin" and self.proxied() and not PROXY_ADMIN:
                self._user = None          # phiên quản trị không dùng được qua tên miền
        return self._user

    def authed(self):
        return bool(self.user())

    def is_admin(self):
        u = self.user()
        return bool(u) and u["role"] == "admin"

    def send_html(self, html, code=200):
        b = i18n_html(html).encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def login(self, data):
        ip = self.cip()
        now = time.time()
        fails[ip] = [x for x in fails.get(ip, []) if now - x < 300]
        if len(fails[ip]) >= 5:
            return self.send_json({"error": "Sai quá nhiều lần, chờ 5 phút rồi thử lại"}, 429)
        uname = str(data.get("username") or "").strip().lower()
        if uname and uname != "admin":
            return self.login_viewer(uname, str(data.get("password", "")), ip)
        if self.proxied() and not PROXY_ADMIN:
            fails[ip].append(now)
            log(f"từ chối đăng nhập quản trị qua tên miền từ {ip}")
            return self.send_json({"error": "Qua địa chỉ này chỉ tài khoản người xem đăng nhập được (nhập tên đăng nhập). "
                                            "Quản trị vào trong mạng nhà hoặc qua Tailscale."}, 403)
        a = auth()
        if not a:
            return self.send_json({"error": "Chưa đặt mật khẩu"}, 403)
        if not hmac.compare_digest(hash_pw(str(data.get("password", "")), a["salt"]), a["hash"]):
            fails[ip].append(now)
            log(f"đăng nhập sai từ {ip}")
            time.sleep(1)
            return self.send_json({"error": "Sai mật khẩu"}, 401)
        fails.pop(ip, None)
        log(f"đăng nhập từ {ip}")
        self.issue_cookie(a)

    def login_viewer(self, uname, pw, ip):
        with lock:
            db = users_db()
            u = next((x for x in db["users"] if x["username"] == uname), None)
            good = bool(u and u.get("hash") and hmac.compare_digest(hash_pw(pw, u["salt"]), u["hash"]))
            if good and u.get("disabled"):
                return self.send_json({"error": "Tài khoản này đã bị khoá. Hỏi quản trị để mở lại."}, 403)
            if good:
                u["last_login"], u["last_ip"] = int(time.time()), ip
                save(USERS_F, db)
        if not good:
            fails.setdefault(ip, []).append(time.time())
            log(f"đăng nhập sai (người xem {uname}) từ {ip}")
            time.sleep(1)
            return self.send_json({"error": "Sai tên đăng nhập hoặc mật khẩu"}, 401)
        fails.pop(ip, None)
        log(f"người xem {uname} đăng nhập từ {ip}")
        self.issue_cookie(None, make_utoken(db, u))

    def accept_invite(self, data):
        ip = self.cip()
        if self.too_many():
            return self.send_json({"error": "Sai quá nhiều lần, chờ 5 phút rồi thử lại"}, 429)
        pw = str(data.get("password", ""))
        h = hashlib.sha256(str(data.get("code", "")).strip().upper().encode()).hexdigest()
        with lock:
            db = users_db()
            u = next((x for x in db["users"] if (x.get("invite") or {}).get("hash") and hmac.compare_digest(x["invite"]["hash"], h)
                      and time.time() < x["invite"]["exp"]), None)
            if not u:
                fails.setdefault(ip, []).append(time.time())
                time.sleep(1)
                return self.send_json({"error": "Mã mời sai hoặc đã hết hạn. Hỏi quản trị cấp mã mới."}, 401)
            if len(pw) < 8:
                return self.send_json({"error": "Mật khẩu cần ít nhất 8 ký tự"}, 400)
            u["salt"] = secrets.token_hex(16); u["hash"] = hash_pw(pw, u["salt"]); u.pop("invite", None)
            u["ver"] = u.get("ver", 1) + 1; u["last_login"], u["last_ip"] = int(time.time()), ip
            save(USERS_F, db)
        log(f"người xem {u['username']} đặt mật khẩu bằng mã mời từ {ip}")
        self.issue_cookie(None, make_utoken(db, u))

    def change_pw_viewer(self, data):
        me = self.user()
        if self.too_many():
            return self.send_json({"error": "Sai quá nhiều lần, chờ 5 phút rồi thử lại"}, 429)
        pw = str(data.get("password", ""))
        with lock:
            db = users_db()
            u = next((x for x in db["users"] if x["id"] == me["id"]), None)
            if not u or not hmac.compare_digest(hash_pw(str(data.get("old", "")), u["salt"]), u["hash"]):
                fails.setdefault(self.cip(), []).append(time.time())
                return self.send_json({"error": "Mật khẩu hiện tại không đúng"}, 401)
            if len(pw) < 8:
                return self.send_json({"error": "Mật khẩu mới cần ít nhất 8 ký tự"}, 400)
            u["salt"] = secrets.token_hex(16); u["hash"] = hash_pw(pw, u["salt"]); u["ver"] = u.get("ver", 1) + 1
            save(USERS_F, db)
        log(f"người xem {u['username']} đổi mật khẩu (các thiết bị khác bị đăng xuất)")
        self.issue_cookie(None, make_utoken(db, u))

    def rtc_busy(self):
        try:
            return len(mtx("GET", "/v3/webrtcsessions/list").get("items") or []) >= VIEW_RTC_MAX
        except Exception:   # noqa
            return False

    def too_many(self):
        ip = self.cip()
        now = time.time()
        fails[ip] = [x for x in fails.get(ip, []) if now - x < 300]
        return len(fails[ip]) >= 5

    def setup_pw(self, data):
        ip = self.cip()
        if self.proxied() and not PROXY_ADMIN:
            return self.send_json({"error": "Đặt mật khẩu quản trị chỉ làm được trong mạng nhà hoặc qua Tailscale"}, 403)
        if auth():
            return self.send_json({"error": "Mật khẩu đã được đặt rồi"}, 403)
        if self.too_many():
            return self.send_json({"error": "Sai quá nhiều lần, chờ 5 phút rồi thử lại"}, 429)
        if not setup_code_ok(str(data.get("code", ""))):
            fails.setdefault(ip, []).append(time.time())
            log(f"mã kích hoạt sai từ {ip}")
            time.sleep(1)
            return self.send_json({"error": "Mã kích hoạt sai hoặc đã hết hạn"}, 401)
        pw = str(data.get("password", ""))
        if len(pw) < 8:
            return self.send_json({"error": "Mật khẩu cần ít nhất 8 ký tự"}, 400)
        store_password(pw)
        os.remove(SETUP_F)
        if data.get("lang") in ["vi", *langs()]:             # ngôn ngữ lúc cài: dùng cho Telegram và máy khác
            save(SET_F, settings() | {"lang": data["lang"]})
        log(f"đặt mật khẩu lần đầu từ {ip}")
        self.issue_cookie(auth())

    def change_pw(self, data):
        a = auth()
        if self.too_many():
            return self.send_json({"error": "Sai quá nhiều lần, chờ 5 phút rồi thử lại"}, 429)
        if not hmac.compare_digest(hash_pw(str(data.get("old", "")), a["salt"]), a["hash"]):
            fails.setdefault(self.cip(), []).append(time.time())
            return self.send_json({"error": "Mật khẩu hiện tại không đúng"}, 401)
        pw = str(data.get("password", ""))
        if len(pw) < 8:
            return self.send_json({"error": "Mật khẩu mới cần ít nhất 8 ký tự"}, 400)
        store_password(pw)
        log(f"đổi mật khẩu từ {self.cip()} (các thiết bị khác bị đăng xuất)")
        self.issue_cookie(auth())

    def issue_cookie(self, a, tok=None):
        b = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Set-Cookie", f"{COOKIE}={tok or make_token(a)}; Path=/; Max-Age={SESSION_DAYS*86400}; HttpOnly; SameSite=Strict"
                         + ("; Secure" if self.proxied() and self.headers.get("X-Forwarded-Proto") == "https" else ""))
        self.end_headers()
        self.wfile.write(b)

    def whep(self, cam):
        n = int(self.headers.get("Content-Length") or 0)
        offer = self.rfile.read(n)
        if not re.match(r"^[a-z0-9]+(_alt)?$", cam):
            return self.send_error(404)
        req = urllib.request.Request(f"http://127.0.0.1:8889/{cam}/whep", data=offer, method="POST",
                                     headers={"Content-Type": "application/sdp"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                ans = r.read()
        except urllib.error.HTTPError as e:   # lý do thật của MediaMTX (vd. trình duyệt không giải mã được H.265)
            return self.send_json({"error": e.read().decode(errors="replace")[:300]}, 502)
        except Exception as e:  # noqa
            return self.send_json({"error": str(e)}, 502)
        self.send_response(201)
        self.send_header("Content-Type", "application/sdp")
        self.send_header("Content-Length", str(len(ans)))
        self.end_headers()
        self.wfile.write(ans)

    def hls(self, u):
        """Chuyển tiếp HLS của MediaMTX (chỉ đóng gói lại, không chuyển mã): dự phòng cho trình duyệt
        giải mã được H.265 nhưng WebRTC không nhận H.265 (Chrome/Edge trên máy tính)."""
        m = re.match(r"^/api/hls/([a-z0-9]+(?:_alt)?(?:_aac)?)/([A-Za-z0-9_.-]+\.(m3u8|mp4|m4s|ts))$", u.path)
        if not m or ".." in m.group(2):
            return self.send_error(404)
        qs = u.query
        if m.group(2) == "index.m3u8" and "cookieCheck" not in qs:
            # không có cookie thì MediaMTX ghi phiên vào URL con (?session=...), URL tương đối đi qua proxy này
            qs = (qs + "&" if qs else "") + "cookieCheck=1"
        url = f"http://127.0.0.1:8888/{m.group(1)}/{m.group(2)}" + ("?" + qs if qs else "")
        try:
            with urllib.request.urlopen(url, timeout=30) as r:   # LL-HLS có thể chờ phần mới vài giây
                b, ct = r.read(), r.headers.get("Content-Type", "application/octet-stream")
        except urllib.error.HTTPError as e:
            return self.send_error(e.code)
        except Exception:   # noqa
            return self.send_error(502)
        self.send_response(200)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def send_json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/camauth":
            return self.camauth()
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path == "/manifest.webmanifest":
            b = json.dumps(MANIFEST, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            return self.wfile.write(b)
        m = re.match(r"^/static/([a-z0-9-]+(?:\.min)?\.(png|js|json))$", u.path)
        if m:
            try:
                b = open(os.path.join(APP, "static", m.group(1)), "rb").read()
            except OSError:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", {"png": "image/png", "js": "application/javascript", "json": "application/json; charset=utf-8"}[m.group(2)])
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-cache" if m.group(1) == "i18n.js" else "max-age=86400")
            self.end_headers()
            return self.wfile.write(b)
        if not self.authed():
            if u.path.startswith(("/api/", "/media/", "/thumb/", "/snap/")):
                return self.send_json({"error": "Chưa đăng nhập"}, 401)
            return self.send_html(LOGIN_HTML.replace("__BODY__", INVITE_FORM if auth() and q.get("invite") else LOGIN_FORM if auth() else NO_PW))
        if not self.get_allowed(u):
            return self.send_json({"error": "Tài khoản này không được xem mục này"}, 403)
        if u.path in ("/", "/index.html"):
            b = i18n_html(open(os.path.join(APP, "index.html"), encoding="utf-8").read()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")   # web app iPhone hay giữ trang cũ: luôn hỏi lại bản mới
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            return self.wfile.write(b)
        if u.path.startswith("/api/hls/"):
            return self.hls(u)
        if u.path == "/api/status":   # rtc: xem rtc_mode()
            return self.send_json(dict(status_for(self.user()), rtc=self.rtc_mode()))
        if u.path == "/api/down" or u.path.startswith("/api/alerts"):   # cảnh báo (khối "Cảnh báo")
            return self.send_json(*alerts_get(u.path, self.user()))
        if u.path.startswith("/api/backup"):                           # sao lưu cấu hình (khối "Sao lưu cấu hình")
            return self.send_json(*backup_get(u.path, self.user()))
        if u.path == "/api/drive/progress":
            return self.send_json(drive_progress())
        if u.path == "/api/users":
            return self.send_json({"users": [user_pub(x) for x in users_db()["users"]]})
        m = re.match(r"^/api/ptz/([a-z0-9]+)$", u.path)
        if m:
            c = next((x for x in cams() if x["id"] == m.group(1)), None)
            return self.send_json(ptz_public(c) if c else {"ok": False, "why": "không có camera"})
        m = re.match(r"^/api/ptz/([a-z0-9]+)/thumb/([0-9a-f]{16})\.jpg$", u.path)
        if m:
            try:
                b = open(os.path.join(PTHUMB, m.group(1), m.group(2) + ".jpg"), "rb").read()
            except OSError:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "private, max-age=604800")   # ?v=<lúc chụp>: chụp lại là tải ảnh mới
            self.end_headers()
            return self.wfile.write(b)
        if u.path == "/api/notperson":               # "Không phải người": danh sách vật đã đánh dấu (chỉ quản trị: get_allowed)
            return self.send_json(*notperson_list(q.get("cam", "")))
        m = re.match(r"^/api/notperson/([a-z0-9]+)/([0-9a-f]{12})\.jpg$", u.path)
        if m:
            try:
                b = open(os.path.join(META, m.group(1), "ignore", m.group(2) + ".jpg"), "rb").read()
            except OSError:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "private, max-age=2592000, immutable")   # tên ngẫu nhiên, ảnh không đổi
            self.end_headers()
            return self.wfile.write(b)
        if u.path == "/api/snaps":                   # ảnh chuyển động: các ngày, hoặc ảnh của 1 ngày
            cid = q.get("cam", "")
            return self.send_json({"items": snap_items(cid, q["day"])} if q.get("day") else {"days": snap_days(cid)})
        if u.path.startswith("/snap/"):
            m = re.match(r"^/snap/([a-z0-9_]+)/(\d{4}-\d\d-\d\d)/(\d{6}(?:_\d+)?\.jpg)$", u.path)
            p = os.path.realpath(os.path.join(SNAPS, *m.groups())) if m else ""
            if not m or not p.startswith(os.path.realpath(SNAPS) + os.sep):
                return self.send_error(404)
            try:
                b = open(p, "rb").read()
            except OSError:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "private, max-age=2592000, immutable")   # ảnh không bao giờ đổi (tên mới cho ảnh mới)
            self.end_headers()
            return self.wfile.write(b)
        m = re.match(r"^/api/cameras/([a-z0-9]+)/zoneimg\.jpg$", u.path)   # ảnh nền màn vẽ vùng (chỉ quản trị: get_allowed)
        if m:
            zp = zone_image(m.group(1))
            if not zp:
                return self.send_error(404)
            b = open(zp, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(b)
        if u.path == "/api/metrics":
            return self.send_json(metrics(q.get("since")))
        if u.path == "/api/days":
            return self.send_json(days(q.get("cam", "")))
        if u.path == "/api/segments":
            return self.send_json(segments(q.get("cam", ""), q.get("date", "")))
        if u.path == "/api/export":                  # tải một đoạn video (khối "Tải một đoạn video")
            return export_http(self, q)
        if u.path == "/api/storage":
            return self.send_json(storage_stats(fresh=bool(q.get("fresh"))))
        m = re.match(r"^/thumb/([a-z0-9]+)/(\d{4}-\d\d-\d\d)/(\d\d-\d\d-\d\d-\d+(?:-s\d+)?\.jpg)$", u.path)
        if m:
            try:
                b = open(os.path.join(META, m.group(1), m.group(2), m.group(3)), "rb").read()
            except OSError:
                b = drive_thumb(m.group(1), m.group(2), m.group(3))
                if not b:
                    return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "private, max-age=86400")   # trang thêm ?v=<lần quét> nên quét lại là tải ảnh mới
            self.end_headers()
            return self.wfile.write(b)
        m = re.match(r"^/media/drive/([a-z0-9]+)/(\d{4}-\d\d-\d\d)/(\d\d-\d\d-\d\d-\d+\.mp4)$", u.path)
        if m:
            return self.send_drive(f"{m.group(1)}/{m.group(2)}/{m.group(3)}", m.group(3) if q.get("dl") else None)
        m = re.match(r"^/media/(int|sd)/([a-z0-9]+)/(\d{4}-\d\d-\d\d)/(\d\d-\d\d-\d\d-\d+\.mp4)$", u.path)
        if m:
            if m.group(1) == "sd" and not sd_on():
                return self.send_error(404)
            root = REC if m.group(1) == "int" else SD_DIR
            src = os.path.join(root, m.group(2), m.group(3), m.group(4))
            if not os.path.exists(src):
                return self.send_error(404)
            if q.get("dl"):   # tải về: file gốc (có tiếng)
                return self.send_file(src, True)
            v = q.get("v")
            return self.send_file(ensure_clip(src, v if v and v.isdigit() else None), dl_name=None)
        self.send_error(404)

    def get_allowed(self, u):
        """Quản trị: mọi thứ. Người xem: trang, trạng thái, HLS/ngày/đoạn/ảnh/video của camera được phép (không tải file gốc)."""
        if self.is_admin():
            return True
        me, q = self.user(), dict(urllib.parse.parse_qsl(u.query))
        if u.path in ("/", "/index.html", "/api/status", "/api/down"):
            return True
        if u.path in ("/api/days", "/api/segments", "/api/snaps"):
            return cam_allowed(me, q.get("cam", ""))
        m = re.match(r"^/(?:api/hls|thumb|snap)/([a-z0-9_]+)/", u.path) or re.match(r"^/media/(?:int|sd|drive)/([a-z0-9]+)/", u.path)
        if m:
            return cam_allowed(me, m.group(1)) and not (u.path.startswith("/media/") and q.get("dl"))
        return False

    def send_drive(self, path, dl_name=None):
        """Phát/tải đoạn từ Drive qua rclone serve http (chuyển tiếp Range để tua được)."""
        o = drive_open(path, self.headers.get("Range"))
        if not o:
            return self.send_error(503, "Không kết nối được Google Drive")
        r, c = o
        try:
            if r.status not in (200, 206):
                return self.send_error(404 if r.status == 404 else 502)
            self.send_response(r.status)
            for h in ("Content-Length", "Content-Range", "Accept-Ranges", "Last-Modified"):
                if r.getheader(h):
                    self.send_header(h, r.getheader(h))
            self.send_header("Content-Type", "video/mp4")
            if dl_name:
                self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
            self.end_headers()
            while True:
                b = r.read(65536)
                if not b:
                    break
                self.wfile.write(b)
                drive_srv["t"] = time.time()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            c.close()

    def send_file(self, p, dl=None, dl_name=None):
        try:
            size = os.path.getsize(p)
            f = open(p, "rb")
        except OSError:
            return self.send_error(404)
        with f:
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            if rng and rng.startswith("bytes="):
                a, _, b = rng[6:].split(",")[0].partition("-")
                if a:
                    start = int(a); end = int(b) if b else size - 1
                else:
                    start = max(0, size - int(b))
                end = min(end, size - 1)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if dl:
                self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(os.path.dirname(os.path.dirname(p)))}_{os.path.basename(os.path.dirname(p))}_{os.path.basename(p)}"')
            self.end_headers()
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_POST(self):
        if not self.allowed():
            return self.send_error(403)
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/camauth":
            return self.camauth()
        if u.path == "/api/mtxauth":                       # MediaMTX hỏi quyền: chỉ nhận từ chính PhoneNVR
            if not ipaddress.ip_address(self.client_address[0].replace("::ffff:", "")).is_loopback:
                return self.send_error(403)
            try:
                okk = mtx_auth(self.body())
            except ValueError:
                okk = False
            self.send_response(200 if okk else 401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if u.path.startswith("/api/whep/"):
            if not self.authed():
                return self.send_json({"error": "Chưa đăng nhập"}, 401)
            path = u.path[len("/api/whep/"):]
            if self.proxied():
                return self.send_json({"error": "Xem qua tên miền dùng HLS, không dùng WebRTC"}, 409)
            if not self.is_admin():
                if not cam_allowed(self.user(), path):
                    return self.send_json({"error": "Tài khoản này không được xem camera này"}, 403)
                if self.rtc_busy():
                    return self.send_json({"error": "PhoneNVR đang phát quá nhiều luồng, thử lại sau ít phút"}, 503)
            return self.whep(path)
        try:
            data = self.body()
        except ValueError:
            return self.send_json({"error": "dữ liệu sai"}, 400)
        if u.path == "/api/login":
            return self.login(data)
        if u.path == "/api/setup":
            return self.setup_pw(data)
        if u.path == "/api/invite":
            return self.accept_invite(data)
        if not self.authed():
            return self.send_json({"error": "Chưa đăng nhập"}, 401)
        if u.path == "/api/logout":
            self.send_response(200)
            self.send_header("Set-Cookie", f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
            self.send_header("Content-Length", "2")
            self.end_headers()
            return self.wfile.write(b"{}")
        if u.path == "/api/password":
            return self.change_pw(data) if self.is_admin() else self.change_pw_viewer(data)
        if u.path == "/api/renew":                          # gia hạn phiên (app TV gọi định kỳ, không phải đăng nhập lại sau 30 ngày)
            me = self.user()
            if me["role"] == "admin":
                return self.issue_cookie(auth())
            db = users_db()
            uu = next((x for x in db["users"] if x["id"] == me["id"]), None)
            return self.issue_cookie(None, make_utoken(db, uu))
        if not self.is_admin():
            return self.send_json({"error": "Tài khoản này chỉ được xem"}, 403)
        if u.path.startswith("/api/alerts"):              # cài đặt cảnh báo, gửi thử Telegram (khối "Cảnh báo")
            return self.send_json(*alerts_post(u.path, data))
        if u.path.startswith("/api/backup"):              # sao lưu cấu hình: cài đặt, mật khẩu, "Sao lưu ngay"
            return self.send_json(*backup_post(u.path, data))
        if u.path == "/api/users":
            return self.send_json(*save_user(data))
        m = re.match(r"^/api/users/(u[0-9a-f]+)/(delete|disable|invite)$", u.path)
        if m:
            return self.send_json(*user_action(m.group(1), m.group(2), data))
        if u.path == "/api/cameras":
            return self.send_json(*save_cam(data))
        if u.path == "/api/cameras/test":
            return self.send_json(test_cam(data))
        if u.path == "/api/cameras/order":
            return self.send_json(*set_order(data.get("ids")))
        m = re.match(r"^/api/ptz/([a-z0-9]+)$", u.path)
        if m:
            c = next((x for x in cams() if x["id"] == m.group(1)), None)
            return self.send_json(*ptz_cmd(c, data)) if c else self.send_json({"error": "không có camera"}, 404)
        if u.path == "/api/onvif/discover":
            return self.send_json(*onvif_discover(data))
        if u.path == "/api/onvif/scan":
            return self.send_json(*lan_scan(bool(data.get("deep"))))
        m = re.match(r"^/api/cameras/([a-z0-9]+)/zones$", u.path)       # chỉ lưu vùng nhận diện
        if m:
            return self.send_json(*set_zones(m.group(1), data.get("zones")))
        m = re.match(r"^/api/cameras/([a-z0-9]+)/hide$", u.path)
        if m:
            return self.send_json(*set_hidden(m.group(1), bool(data.get("hidden"))))
        m = re.match(r"^/api/cameras/([a-z0-9]+)/delete$", u.path)
        if m:
            with lock:
                lst = [c for c in cams() if c["id"] != m.group(1)]
                save(CAMS_F, lst); write_yml()
                mtx("DELETE", f"/v3/config/paths/delete/{m.group(1)}")
                mtx("DELETE", f"/v3/config/paths/delete/{m.group(1)}{ALT}")
            log(f"xoá camera {m.group(1)} (bản ghi cũ vẫn giữ)")
            threading.Thread(target=nat_sync, daemon=True).start()
            return self.send_json({"ok": True})
        if u.path == "/api/settings":
            s = settings()
            if "onvif_ports" in data:
                try:
                    port_ranges(data["onvif_ports"])
                except ValueError as e:
                    return self.send_json({"error": "Dải cổng ONVIF: " + str(e)}, 400)
                data["onvif_ports"] = re.sub(r"\s*([,;])\s*", ", ", str(data["onvif_ports"]).strip())
            for k, lo, hi, lab in (("snap_days", 1, 60, "Số ngày giữ ảnh chuyển động"), ("snap_max_mb", 100, 20000, "Dung lượng ảnh chuyển động tối đa (MB)"),
                                   ("drive_max_gb", 5, 5000, "Dung lượng Drive tối đa (GB)"), ("drive_bw", 0, 1000, "Tốc độ tải lên Drive (Mbit/s)")):
                if k in data:
                    try:
                        data[k] = int(data[k])
                    except (TypeError, ValueError):
                        data[k] = None
                    if data[k] is None or not lo <= data[k] <= hi:
                        return self.send_json({"error": f"{lab}: từ {lo} đến {hi}"}, 400)
            for k, lo, hi, lab in (("min_free_gb", GUARD_FLOOR_GB + 2, 100, "Bộ nhớ trong giữ trống (GB)"), ("guard_buffer_gb", 0, 10, "Vùng đệm (GB)")):
                if k in data:
                    try:
                        data[k] = int(data[k])
                    except (TypeError, ValueError):
                        data[k] = None
                    if data[k] is None or not lo <= data[k] <= hi:
                        return self.send_json({"error": f"{lab}: từ {lo} đến {hi}"}, 400)
            if "min_free_gb" in data or "guard_buffer_gb" in data:
                mf, gb_ = data.get("min_free_gb", s["min_free_gb"]), data.get("guard_buffer_gb", s.get("guard_buffer_gb", 2))
                if mf - gb_ < GUARD_FLOOR_GB + 1:
                    return self.send_json({"error": f"Giữ trống trừ vùng đệm phải từ {GUARD_FLOOR_GB + 1} GB trở lên "
                                                    f"(luôn chừa tối thiểu {GUARD_FLOOR_GB} GB)"}, 400)
            if "drive_root" in data:
                try:
                    data["drive_root"] = drive_root_check(data["drive_root"])
                except ValueError as e:
                    return self.send_json({"error": "Thư mục Drive: " + str(e)}, 400)
                err = drive_rename(drive_root(), data["drive_root"])
                if err:
                    return self.send_json({"error": err}, 400)
            if "lang" in data and data["lang"] not in ["", "vi", *langs()]:
                return self.send_json({"error": "Ngôn ngữ này chưa có"}, 400)
            if "public_url" in data:
                v = str(data["public_url"] or "").strip().rstrip("/")
                if v and not re.match(r"^https://[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:[0-9]{1,5})?$", v, re.I):
                    return self.send_json({"error": "Địa chỉ xem từ xa: dạng https://ten.mien.vn (không có đường dẫn), hoặc để trống"}, 400)
                data["public_url"] = v.lower()
            if "sd_on" in data:
                data["sd_on"] = data["sd_on"] is True or str(data["sd_on"]).lower() in ("1", "true")
                if data["sd_on"] != s.get("sd_on", True):
                    log("Cài đặt: " + ("BẬT" if data["sd_on"] else "TẮT") + " dùng thẻ nhớ")
            for k in DEFAULT_SET:
                if k in data:
                    s[k] = type(DEFAULT_SET[k])(data[k]) if k != "archive_at" else str(data[k])[:5]
            save(SET_F, s)
            return self.send_json(s)
        if u.path == "/api/snaps/delete":
            return self.send_json(*snap_delete(data))
        if u.path == "/api/notperson":                  # "Không phải người" (đã qua kiểm quản trị ở trên)
            return self.send_json(*notperson_mark(data))
        m = re.match(r"^/api/notperson/([a-z0-9]+)/([0-9a-f]{12})/delete$", u.path)
        if m:
            return self.send_json(*notperson_unmark(m.group(1), m.group(2)))
        if u.path == "/api/storage/delete":
            return self.send_json(*delete_recordings(data))
        if u.path == "/api/drive/connect":
            return self.send_json(*drive_connect(data))
        if u.path == "/api/drive/auth":
            return self.send_json(*drive_auth_start(data))
        if u.path == "/api/drive/auth/finish":
            return self.send_json(*drive_auth_finish(data))
        if u.path == "/api/drive/disconnect":
            return self.send_json(*drive_disconnect())
        if u.path == "/api/drive/now":
            threading.Thread(target=drive_pass, daemon=True).start()
            return self.send_json({"ok": True})
        if u.path == "/api/archive-now":
            threading.Thread(target=archive, daemon=True).start()
            return self.send_json({"ok": True})
        self.send_error(404)


def build_url(raw, user, pw):
    """Ghép tên đăng nhập/mật khẩu vào link rtsp. Link rỗng -> ''."""
    if not raw:
        return ""
    if not raw.startswith("rtsp://"):
        raise ValueError("Link phải bắt đầu bằng rtsp://")
    u_user, u_pw, hostport, rest = split_url(raw)
    host, _, port = hostport.rpartition(":") if not hostport.endswith("]") else (hostport, "", "")
    if not host:
        host, port = port, ""
    if not host.strip("[]"):
        raise ValueError("Link RTSP thiếu địa chỉ camera")
    if port and not (port.isdigit() and 0 < int(port) < 65536):
        raise ValueError(f"Cổng không hợp lệ: {port}")
    if not user and u_user:
        user = u_user
    if u_pw and u_pw != "***":
        pw = u_pw
    auth = f"{urllib.parse.quote(user, safe='')}:{urllib.parse.quote(pw, safe='')}@" if user else ""
    return "rtsp://" + auth + host.lower() + (f":{int(port)}" if port else "") + rest.split("#")[0]


def cred_src(d, lst, old=None):
    """Camera lấy tên đăng nhập/mật khẩu khi ô để trống: chính camera đang sửa, hoặc camera mẫu (thêm camera giống camera X)."""
    if old or d.get("id"):
        return old
    return next((c for c in lst if c["id"] == d.get("copy_from")), None) if d.get("copy_from") else None


def creds(d, old):
    if d.get("noauth"):                   # camera không cần đăng nhập (tắt "Có tài khoản")
        return "", ""
    user = (d.get("user") or "").strip()
    pw = d.get("password") or ""
    if not user and old:
        user = split_url(old["url"])[0] or ""
    if not pw and old:   # để trống = giữ mật khẩu cũ
        pw = split_url(old["url"])[1] or ""
    return user, pw


RTSP_PORTS = (554, 8554, 10554, 5543, 1554)


def open_ports(host):
    import socket
    res = []
    for p in RTSP_PORTS:
        try:
            with socket.create_connection((host, p), timeout=0.6):
                res.append(p)
        except OSError:
            pass
    return res


def probe_rtsp(url, transport="tcp"):
    """Thử mở luồng RTSP: {"ok": True, "info": "..."} hoặc {"ok": False, "error": "lời khuyên dễ hiểu"}."""
    u = urllib.parse.urlsplit(url)
    host, port = u.hostname, u.port or 554
    cmd = ["ffprobe", "-v", "error", "-timeout", "6000000"]
    if transport in ("tcp", "udp"):
        cmd += ["-rtsp_transport", transport]
    cmd += ["-show_entries", "stream=codec_type,codec_name,width,height", "-of", "json", url]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        out, err = r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        out, err = "", "timed out"
    st = json.loads(out or "{}").get("streams", []) if out.strip().startswith("{") else []
    v = next((s for s in st if s.get("codec_type") == "video"), None)
    if v:
        codec = {"h264": "H.264", "hevc": "H.265"}.get(v.get("codec_name"), v.get("codec_name", "?"))
        a = any(s.get("codec_type") == "audio" for s in st)
        res = {"ok": True, "codec": v.get("codec_name"),
               "info": f"{codec} · {v.get('width')}×{v.get('height')} · {'có tiếng' if a else 'không có tiếng'}"}
        if v.get("codec_name") == "hevc":
            res["warn"] = ("H.265: iPhone/Safari xem được, nhưng Chrome trên máy tính có thể không xem được. "
                           "Nếu camera cho chọn, đặt H.264 để xem được ở mọi nơi.")
        return res
    e = re.sub(r"\w+://\S*", "", err.lower())   # bỏ link: mật khẩu mã hoá (vd. %40123) không bị đọc nhầm thành mã lỗi 401
    if "refused" in e:
        alt = [p for p in open_ports(host) if p != port]
        msg = f"Camera từ chối cổng {port}: cổng RTSP sai."
        return {"ok": False, "error": msg + (f" Camera đang mở cổng {', '.join(map(str, alt))}, thử đổi sang cổng đó." if alt
                                             else " Hay gặp: 554 hoặc 8554.")}
    if "401" in e or "unauthorized" in e:
        return {"ok": False, "error": "Sai tên đăng nhập hoặc mật khẩu camera."}
    if "400" in e or "bad request" in e:
        return {"ok": False, "error": "Camera từ chối đăng nhập (lỗi 400). Camera Yoosee báo lỗi này khi sai mật khẩu: "
                                      "dùng mật khẩu thiết bị (admin) đặt trong app Yoosee, không phải mật khẩu tài khoản app."}
    if "404" in e or "not found" in e:
        return {"ok": False, "error": "Camera không có đường dẫn này (phần sau cổng, ví dụ /onvif1). Kiểm tra lại link."}
    if "invalid data" in e:
        return {"ok": False, "error": "Camera trả về dữ liệu lạ: thường do sai đường dẫn luồng (phần sau cổng, ví dụ /profile0). Kiểm tra lại link."}
    if "timed out" in e or "no route" in e or "unreachable" in e:
        return {"ok": False, "error": f"Không tới được {host}: camera tắt, sai IP hoặc không cùng mạng."}
    first = next((ln for ln in err.splitlines() if ln.strip()), "không rõ lỗi")
    return {"ok": False, "error": "Không mở được luồng: " + mask(first)[:160]}


def test_cam(d):
    with lock:
        lst = cams()
        old = cred_src(d, lst, next((c for c in lst if c["id"] == d.get("id")), None))
    user, pw = creds(d, old)
    out = {}
    for k in ("url", "url_sub"):
        raw = (d.get(k) or "").strip()
        if not raw and old and k == "url":
            raw = old["url"]
        if not raw:
            continue
        try:
            out[k] = probe_rtsp(build_url(raw, user, pw), d.get("transport", "tcp"))
        except ValueError as e:
            out[k] = {"ok": False, "error": str(e)}
    return out


def views_of(v):
    try:
        return max(0, min(3, int(v or 0)))
    except (TypeError, ValueError):
        return 0


# ----- Vùng nhận diện (zones): worker chỉ báo người khi chân người nằm trong vùng -----
# Mỗi camera: "zones" = [[[x, y], ...], ...] – các đa giác, toạ độ chuẩn hoá 0–1 theo CẢ khung hình ghi
# (camera nhiều góc ghép dọc: tính trên cả khung ghép). Rỗng / không có = cả khung (như cũ).
ZONE_MAX = 4            # tối đa số vùng mỗi camera
ZONE_PTS = (3, 20)      # số điểm mỗi vùng
ZONE_IMG = "zoneimg"     # thư mục (trong APP) ảnh nền màn vẽ vùng: 1 khung luồng ghi, thu nhỏ 640 px
ZONE_IMG_AGE = 20       # giây: mở lại màn vẽ trong 20 giây thì dùng ảnh vừa chụp
_zone_img_lock = {}


def clean_zones(v):
    """Kiểm + làm tròn danh sách vùng gửi lên. Sai -> ValueError (câu báo lỗi tiếng Việt)."""
    if v in (None, ""):
        return []
    if not isinstance(v, list):
        raise ValueError("Vùng nhận diện không hợp lệ")
    if len(v) > ZONE_MAX:
        raise ValueError(f"Tối đa {ZONE_MAX} vùng nhận diện")
    out = []
    for poly in v:
        if not isinstance(poly, list) or not ZONE_PTS[0] <= len(poly) <= ZONE_PTS[1]:
            raise ValueError(f"Mỗi vùng phải có từ {ZONE_PTS[0]} đến {ZONE_PTS[1]} điểm")
        pts = []
        for p in poly:
            if not isinstance(p, (list, tuple)) or len(p) != 2 or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in p):
                raise ValueError("Điểm của vùng không hợp lệ")
            x, y = float(p[0]), float(p[1])
            if not (0 <= x <= 1 and 0 <= y <= 1):
                raise ValueError("Điểm của vùng phải nằm trong khung hình")
            pts.append([round(x, 4), round(y, 4)])
        a = sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts))) / 2
        if abs(a) < 1e-4:                                          # 3 điểm thẳng hàng / trùng nhau: không thành vùng
            raise ValueError("Vùng quá nhỏ hoặc các điểm thẳng hàng")
        out.append(pts)
    return out


def zones_of(c):
    """Vùng đã lưu của camera (dữ liệu hỏng thì coi như cả khung)."""
    try:
        return clean_zones(c.get("zones"))
    except ValueError:
        return []


def set_zones(cid, zones):
    """Chỉ lưu vùng nhận diện (nhẹ: không đụng MediaMTX/ONVIF như lưu cả camera)."""
    try:
        z = clean_zones(zones)
    except ValueError as e:
        return {"error": str(e)}, 400
    with lock:
        lst = cams()
        c = next((x for x in lst if x["id"] == cid), None)
        if not c:
            return {"error": "Không có camera này"}, 404
        if z:
            c["zones"] = z
        else:
            c.pop("zones", None)
        save(CAMS_F, lst)
    log(f"vùng nhận diện camera {cid}: " + (f"{len(z)} vùng" if z else "cả khung"))
    return {"ok": True, "zones": z}, 200


def zone_image(cid):
    """Ảnh nền màn vẽ vùng: 1 khung khoá của luồng GHI (path <id>, đúng khung toạ độ worker dùng), rộng 640 px.
    Không lấy được (camera mất kết nối) -> khung đầu của đoạn ghi gần nhất. Trả về đường dẫn ảnh hoặc None."""
    c = next((x for x in cams() if x["id"] == cid), None)
    if not c:
        return None
    zd = os.path.join(APP, ZONE_IMG)
    out = os.path.join(zd, cid + ".jpg")
    lk = _zone_img_lock.setdefault(cid, threading.Lock())
    with lk:                                                       # mở cùng lúc trên 2 máy: chỉ chụp 1 lần
        try:
            if time.time() - os.path.getmtime(out) < ZONE_IMG_AGE:
                return out
        except OSError:
            pass
        os.makedirs(zd, exist_ok=True)
        tmp = out + ".tmp.jpg"
        srcs = [["-rtsp_transport", "tcp", "-i", f"rtsp://127.0.0.1:8554/{cid}"]]
        try:                                                       # dự phòng: đoạn ghi gần nhất đã xong (bỏ đoạn đang ghi)
            dd = sorted(x for x in os.listdir(os.path.join(REC, cid)) if re.match(r"\d{4}-\d\d-\d\d$", x))
            for d in reversed(dd[-2:]):
                fs = sorted(x for x in os.listdir(os.path.join(REC, cid, d)) if x.endswith(".mp4"))
                if len(fs) >= 2:
                    srcs.append(["-i", os.path.join(REC, cid, d, fs[-2])])
                    break
        except OSError:
            pass
        for src in srcs:
            cmd = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-y", "-skip_frame", "nokey", *src,
                   "-frames:v", "1", "-vsync", "0", "-vf", "scale=640:-2", "-q:v", "4", tmp]
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=20)
                if r.returncode == 0 and os.path.getsize(tmp) > 500:
                    os.replace(tmp, out)
                    return out
            except (OSError, subprocess.SubprocessError):
                pass
        try:
            os.remove(tmp)
        except OSError:
            pass
        return out if os.path.exists(out) else None                # ảnh cũ hơn còn hơn không có


def save_cam(d):
    name = (d.get("name") or "").strip()
    if not name:
        return {"error": "Thiếu tên camera"}, 400
    with lock:
        lst = cams()
        old = next((c for c in lst if c["id"] == d.get("id")), None)
        user, pw = creds(d, cred_src(d, lst, old))
        try:
            url = build_url((d.get("url") or "").strip(), user, pw) or (old or {}).get("url")
            url_sub = build_url((d.get("url_sub") or "").strip(), user, pw)
        except ValueError as e:
            return {"error": str(e)}, 400
        if not url:
            return {"error": "Thiếu link RTSP luồng chính"}, 400
        stream = "sub" if d.get("stream") == "sub" else "main"
        if stream == "sub" and not url_sub:
            return {"error": "Chọn ghi luồng phụ thì phải điền link luồng phụ"}, 400
        try:
            keep = max(1, min(30, int(d.get("keep_days") or settings()["keep_days"])))
        except ValueError:
            return {"error": "Số ngày giữ không hợp lệ"}, 400
        c = old or {"id": d.get("id") or slug(name)}
        if not old:
            base, i = c["id"], 2
            while any(x["id"] == c["id"] for x in lst):
                c["id"] = f"{base}{i}"; i += 1
        c.update({"name": name, "url": url, "url_sub": url_sub, "stream": stream, "keep_days": keep, "transport": d.get("transport", c.get("transport", "tcp")),
                  "schedule": d.get("schedule", c.get("schedule", "06:00-21:30")),
                  "enabled": bool(d.get("enabled", c.get("enabled", True))),
                  "archive": bool(d.get("archive", c.get("archive", True))),
                  "drive_days": drive_days_of({"drive_days": d.get("drive_days", c.get("drive_days", 0))}),
                  "mode": "view" if d.get("mode", c.get("mode")) == "view" else "record",
                  "views": views_of(d.get("views", c.get("views", 0))),          # số góc nhìn xếp dọc trong khung (0 = tự nhận)
                  "split": bool(d.get("split", c.get("split", False))),          # trên lưới: tách mỗi góc một ô
                  "enc_opt": d.get("enc_opt") if d.get("enc_opt") in ENC_MODES else enc_mode(c)})   # tối ưu dung lượng ghi
        try:                                                               # nhóm: "groups" (danh sách) hoặc "group" (kiểu cũ, 1 nhóm)
            c["groups"] = clean_cam_groups(d["groups"] if "groups" in d else d["group"] if "group" in d else cam_groups(c))
        except ValueError as e:
            return {"error": str(e)}, 400
        c.pop("group", None)
        if "onvif_port" in d:                                              # cổng ONVIF riêng (0 = tự dò)
            try:
                op = int(d.get("onvif_port") or 0)
            except (TypeError, ValueError):
                return {"error": "Cổng ONVIF không hợp lệ"}, 400
            if not 0 <= op < 65536:
                return {"error": "Cổng ONVIF không hợp lệ"}, 400
            if op:
                c["onvif_port"] = op
            else:
                c.pop("onvif_port", None)
        if "ptz_proto" in d:                                               # PTZ: auto | onvif | hik (SDK Hikvision/Ezviz) | off
            if d["ptz_proto"] not in PTZ_PROTOS:
                return {"error": "Kiểu điều khiển quay không hợp lệ"}, 400
            if d["ptz_proto"] == "auto":
                c.pop("ptz_proto", None)
            else:
                c["ptz_proto"] = d["ptz_proto"]
        if "sdk_port" in d:                                                # cổng SDK (để trống = 8000)
            if d["sdk_port"] in (None, ""):
                c.pop("sdk_port", None)
            else:
                try:
                    sp = int(d["sdk_port"])
                except (TypeError, ValueError):
                    sp = 0
                if not 0 < sp < 65536:
                    return {"error": "Cổng SDK không hợp lệ (1–65535)"}, 400
                c["sdk_port"] = sp
        if "snap_motion" in d:                                             # chụp ảnh khi camera (SDK) báo chuyển động
            c["snap_motion"] = bool(d["snap_motion"])
        if "snap_gap" in d:
            try:
                g = int(d["snap_gap"] if d["snap_gap"] not in (None, "") else 10)
            except (TypeError, ValueError):
                g = 0
            if not 3 <= g <= 300:
                return {"error": "Khoảng cách giữa 2 ảnh phải từ 3 đến 300 giây"}, 400
            c["snap_gap"] = g
        if "live_detect" in d:                                             # PhoneNVR tự phát hiện người trực tiếp (livedet.py)
            c["live_detect"] = d["live_detect"] is True or str(d["live_detect"]).lower() in ("1", "true")
        if "live_hours" in d:
            lh = re.sub(r"\s+", "", str(d["live_hours"] or ""))
            if lh and not HOURS_RE.match(lh):
                return {"error": "Khung giờ phát hiện người: dạng 22:00-06:00, để trống = cả ngày"}, 400
            c["live_hours"] = lh
        if "snap_q" in d:                                                  # chất lượng ảnh: 0 cao nhất, 1 tốt, 2 thường
            try:
                q = int(d["snap_q"])
            except (TypeError, ValueError):
                q = -1
            if q not in (0, 1, 2):
                return {"error": "Chất lượng ảnh không hợp lệ"}, 400
            c["snap_q"] = q
        if "zones" in d:                                                   # vùng nhận diện người (xem clean_zones)
            try:
                z = clean_zones(d["zones"])
            except ValueError as e:
                return {"error": str(e)}, 400
            if z:
                c["zones"] = z
            else:
                c.pop("zones", None)
        if "drive_full_days" in d:                                         # Drive: giữ đầy đủ F ngày, cũ hơn chỉ giữ đoạn có người
            try:
                fd = int(d["drive_full_days"] or 0)
            except (TypeError, ValueError):
                fd = -1
            if not 0 <= fd <= 30:
                return {"error": "Số ngày giữ đầy đủ trên Drive: từ 0 đến 30 (0 = luôn giữ đầy đủ)"}, 400
            c["drive_full_days"] = fd
        if "drive_pad" in d:
            c["drive_pad"] = d["drive_pad"] is True or str(d["drive_pad"]).lower() in ("1", "true")
        _thin_pub["t"] = 0                                                 # ước lượng tiết kiệm Drive: tính lại
        _ptz_cache.pop(c["id"], None)
        if not old:
            lst.append(c)
        save(CAMS_F, lst)
        write_yml()
        apply_cam(c)
    log(f"lưu camera {c['id']} ({mask(source_of(c))}, giữ {c['keep_days']} ngày, lịch {c['schedule']})")
    cid = c["id"]
    threading.Thread(target=lambda: nat_sync(force=True, only={cid}), daemon=True).start()
    cc = dict(c)
    threading.Thread(target=lambda: enc_sync(cc), daemon=True).start()   # chế độ tối ưu / link mới: chỉnh camera ngay
    def _ptz_hik():
        ptz_info(cc, fresh=True)                                         # dò PTZ và lưu lại, mở xem là có nút ngay
        HIK.sync()                                                       # SDK: đăng nhập/đăng xuất, bật/tắt nhận chuyển động
    threading.Thread(target=_ptz_hik, daemon=True).start()
    return {"ok": True, "id": c["id"]}, 200


def main():
    os.makedirs(REC, exist_ok=True)
    write_yml()   # giữ mediamtx.yml khớp với mediamtx.base.yml mới nhất (MediaMTX tự nạp lại)
    if sd_present():
        sd_mount()
    threading.Thread(target=scheduler, daemon=True).start()
    threading.Thread(target=sampler, daemon=True).start()
    threading.Thread(target=enc_loop, daemon=True).start()
    if MOTION_LISTEN:
        threading.Thread(target=motion_loop, daemon=True).start()
    threading.Thread(target=ptz_warm_loop, daemon=True).start()
    threading.Thread(target=hik_loop, daemon=True).start()
    threading.Thread(target=drive_loop, daemon=True).start()
    threading.Thread(target=alerts_loop, daemon=True).start()
    threading.Thread(target=backup_loop, daemon=True).start()
    log(f"trang quản lý chạy ở cổng {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "passwd":
        set_password()
    elif len(sys.argv) > 1 and sys.argv[1] == "setup-code":
        print(new_setup_code())
    else:
        main()
