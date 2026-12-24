"""Server giả để thử giao diện index.html bằng trình duyệt headless."""
import json, os, re, sys
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = sys.argv[1]
STATIC = os.path.join(HERE, "..", "src", "static")
LOG = []
TODAY = date.today().isoformat()
Y2 = (date.today() - timedelta(days=2)).isoformat()
Y4 = (date.today() - timedelta(days=4)).isoformat()   # ngày chỉ còn trên Google Drive (khi đã kết nối Drive)
CAMS = [
    {"id": "shopcam", "name": "Tiệm", "mode": "record", "schedule": "06:00-21:30", "enabled": True, "archive": True, "transport": "tcp",
     "url": "rtsp://admin:***@1.1.1.1:8554/p0", "url_sub": "rtsp://admin:***@1.1.1.1:8554/p1", "stream": "main", "keep_days": 2,
     "online": True, "recording": True, "bytes": 1, "paths": {"main": "shopcam", "sub": "shopcam_alt"}},
    {"id": "sidecam", "name": "Tenda", "mode": "record", "schedule": "06:00-21:30", "enabled": True, "archive": False, "transport": "tcp",
     "url": "rtsp://admin:***@1.1.1.2:554/t", "url_sub": "rtsp://admin:***@1.1.1.2:554/ts", "stream": "sub", "keep_days": 1,
     "online": True, "recording": True, "bytes": 1, "paths": {"main": "sidecam_alt", "sub": "sidecam"}},
    {"id": "solo", "name": "Một luồng", "mode": "view", "schedule": "00:00-24:00", "enabled": True, "archive": False, "transport": "tcp",
     "url": "rtsp://admin:***@1.1.1.3:554/x", "url_sub": "", "stream": "main", "keep_days": 1,
     "online": True, "recording": False, "bytes": 1, "paths": {"main": "solo", "sub": None}},
]
for c, g in zip(CAMS, [["Tiệm", "Nhà"], ["Tiệm"], []]):     # camera Tiệm thuộc 2 nhóm
    c["groups"] = g
CAMS[0].update(onvif=6688, onvif_port=0, ptz=True, motion={"ok": True, "on": False, "state": "đang nghe"})
for i in (4, 5):
    CAMS.append(dict(CAMS[0], id=f"nha{i}", name=f"Nhà {i}", groups=["Nhà"], paths={"main": f"nha{i}", "sub": f"nha{i}_alt"}))
CAMS.append(dict(CAMS[0], id="dual", name="Hai góc", groups=["Đa góc"], views=2, split=False, paths={"main": "dual", "sub": None}))
CAMS.append(dict(CAMS[0], id="tri", name="Ba góc", groups=["Đa góc"], views=3, split=True, paths={"main": "tri", "sub": None}))
CAMS.append(dict(CAMS[0], id="auto", name="Tự nhận", groups=["Đa góc"], views=0, split=False, paths={"main": "auto", "sub": None}))
ROLE = {"me": None}   # /_role?viewer: giả làm người xem (thấy 2 camera nhóm Tiệm)
USERS = []
PTZP = []   # preset giả của shopcam
# ảnh preset giả: PNG 2x2 xám (không phải ảnh camera thật)
import struct as _st, zlib as _z
def _png(w, h, rgb):
    ch = lambda t, d: _st.pack(">I", len(d)) + t + d + _st.pack(">I", _z.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\0" + bytes(rgb) * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", _st.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", _z.compress(raw)) + ch(b"IEND", b"")
PNG = _png(16, 9, (70, 90, 110))
ORIG = [c["id"] for c in CAMS]   # thứ tự gốc: /_clear trả lại (test kéo-thả đổi thứ tự)
ENC = {"shopcam": ("auto", "đang tối ưu: 896 kbps (gốc 1280), GOP 60"), "sidecam": ("auto", "không áp dụng: đang ghi luồng phụ"),
       "solo": ("auto", "không áp dụng: camera chỉ xem"), "nha4": ("on", "không chỉnh được: camera không có ONVIF (hoặc không mở cổng ONVIF)")}
for c in CAMS:
    c["enc_opt"], c["enc"] = ENC.get(c["id"], ("auto", "tự động: bộ nhớ đủ, giữ nguyên cài đặt camera"))
for c in CAMS:
    c["codecs"] = {"main": "H265", "sub": "H265"} if c["id"] in ("sidecam", "tri") else {"main": "H264", "sub": "H264"}
# camera giả dùng SDK Hikvision/Ezviz (chỉ xem, chụp ảnh khi có chuyển động, PTZ không zoom).
# Mặc định TẮT để không đổi số camera của test cũ: bật bằng /_hik (?bad = SDK báo lỗi đăng nhập); /_clear tắt lại.
HIK = {"id": "hik1", "name": "Sân sau", "mode": "view", "schedule": "00:00-24:00", "enabled": True, "archive": False, "transport": "tcp",
       "url": "rtsp://admin:***@1.1.1.9:554/Streaming/Channels/101", "url_sub": "rtsp://admin:***@1.1.1.9:554/Streaming/Channels/102",
       "stream": "main", "keep_days": 1, "online": True, "recording": False, "bytes": 1, "paths": {"main": "hik1", "sub": "hik1_alt"},
       "groups": ["Tiệm"], "onvif": 0, "onvif_port": 0, "ptz": True, "ptz_proto": "hik", "sdk_port": 8000, "snap_motion": True, "snap_gap": 10, "snap_q": 0,
       "enc_opt": "auto", "enc": "không áp dụng: camera chỉ xem", "codecs": {"main": "H264", "sub": "H264"}}
HIKST = {"on": False, "bad": False}
ZONE = {"bad": False}   # vùng nhận diện: /_zonebad giả camera không trả ảnh nền
EXP = {}   # tải một đoạn video giả: err / delay / size (đặt bằng /_exp)
SET = {}   # trường cài đặt mới đã lưu (snap_days, snap_max_mb, drive_*)
DRV = {"conf": False}   # Google Drive giả: /api/drive/connect với token có refresh_token thì "đã kết nối"


def drive_status():
    on = DRV["conf"]
    return {"rclone": True, "conf": on, "root": SET.get("drive_root", "PhoneNVR"), "own_client": DRV.get("own", False), "used": 52_300_000_000 if on else None, "days": 3 if on else 0, "gone": 1 if on else 0,
            "busy": "shopcam/2026-12-17/08-00-00-000001.mp4" if on else "", "last": "18/12 10:40 shopcam/2026-12-17/07-45-00-000001.mp4" if on else "",
            "err": "", "err_t": "", "lost": 0, "bad": 2 if on else 0, "cams": 1, **(drive_prog() if on else {"cur": None, "q": None})}


def drive_prog():
    """Lượt tải giả: 4 đoạn 400 MB, đã xong 1; file đang tải 100 MB, mỗi lần hỏi tiến thêm 10 MB."""
    k = DRV["pc"] = DRV.get("pc", 0) + 1
    b = min(100_000_000, k * 10_000_000)
    return {"q": {"files": 4, "bytes": 400_000_000, "done_files": 1, "done_bytes": 100_000_000, "t0": 0},
            "cur": {"file": f"shopcam/{TODAY}/08-15-00-000002.mp4", "bytes": b, "total": 100_000_000, "speed": 3_000_000, "eta": (100_000_000 - b) / 3_000_000}}
Y1 = (date.today() - timedelta(days=1)).isoformat()


def snap_days0():
    # ảnh giả mỗi ngày: (giờ, phút, giây) cách đều, mới nhất trước khi trả
    out = {}
    for day, n, h0 in ((TODAY, 37, 7), (Y1, 12, 9), (Y2, 5, 14)):
        out[day] = [f"{h0 + i * 17 // 60 % 12:02d}{i * 17 % 60:02d}{i * 7 % 60:02d}" for i in range(n)]
    return out
SNAPS = snap_days0()


def hik_status():
    c = dict(HIK)
    t = sorted(SNAPS.get(TODAY, []))
    last = datetime.fromisoformat(TODAY + "T" + t[-1][:2] + ":" + t[-1][2:4] + ":" + t[-1][4:]).timestamp() if t else None
    c["snap"] = {"on": bool(c.get("snap_motion")), "last": last, "today": len(t)}
    c["sdk"] = {"ok": False, "why": "camera từ chối đăng nhập (sai mật khẩu, mã SDK 1)"} if HIKST["bad"] else {"ok": True, "why": ""}
    return c


THUMB = {"w": 160, "h": 90, "cols": 10, "t": [float(x) for x in range(0, 200, 10)]}


def segs(day):
    out = []
    dr = day == Y4
    for i, hh in enumerate(("08-00-00-000001", "08-15-00-000002")):
        out.append({"start": f"{day}T{hh[:8].replace('-', ':')}", "dur": 900, "src": "drive" if dr else "int",
                    "url": f"/media/{'drive' if dr else 'int'}/shopcam/{day}/{hh}.mp4?v=1",
                    **({"alt": f"/media/drive/shopcam/{day}/{hh}.mp4?v=1"} if DRV["conf"] and day == TODAY and not dr else {}), "size": 1, "scanned": True, "audio": True,
                    "people": [[20.0, 40.0], [300.0, 330.0]], "thumb": THUMB, "shots": [30.0, 310.0] if i == 0 else [None, 310.0]})
    return out


# ---------- "Không phải người" (tests/ui_notperson.js): đoạn ghi có trạng thái theo (camera, ngày) để xoá được sự kiện ----------
# Đoạn đầu có shot_boxes (worker mới: học được), đoạn sau không có (ảnh cũ: chỉ xoá). /_clear đặt lại.
NPM = {"segs": {}, "items": {}, "n": 0}


def np_segs(cam, day):
    """segs(day) mới mỗi lần (test khác đổi trạng thái Drive...), đè phần đã sửa của (camera, ngày) này lên."""
    out = segs(day)
    if out:
        out[0]["shot_boxes"] = [[[200, 60, 280, 300]], [[400, 80, 470, 330], [100, 90, 150, 200]]]
    mods = NPM["segs"].get((cam, day), {})
    for x in out:
        x.update(mods.get(x["url"].split("?")[0].rsplit("/", 1)[1], {}))
    return out


def np_get(h, p):
    """GET của mục này; trả True nếu đã trả lời."""
    if p == "/_clear":
        NPM.update(segs={}, items={}, n=0)
        return False
    if p == "/api/segments":
        q = dict(x.split("=", 1) for x in h.path.split("?", 1)[1].split("&") if "=" in x)
        h.js(np_segs(q.get("cam", "shopcam"), q.get("date", TODAY)))
        return True
    if p == "/api/notperson":
        if ROLE["me"] and ROLE["me"]["role"] != "admin":
            h.js({"error": "Tài khoản này không được xem mục này"}, 403)
            return True
        cam = re.search(r"cam=([a-z0-9]+)", h.path)
        h.js({"items": list(reversed(NPM["items"].get(cam.group(1) if cam else "", [])))})
        return True
    if re.match(r"^/api/notperson/[a-z0-9]+/[0-9a-f]{12}\.jpg$", p):
        h.send(200, open(os.path.join(HERE, "shot.jpg"), "rb").read(), "image/jpeg")
        return True
    return False


def np_post(h, body):
    if h.path != "/api/notperson" and not re.match(r"^/api/notperson/[a-z0-9]+/[0-9a-f]{12}/delete$", h.path):
        return False
    LOG.append("BODY " + h.path + " " + body.decode("utf-8", "replace"))
    if ROLE["me"] and ROLE["me"]["role"] != "admin":
        h.js({"error": "Tài khoản này chỉ được xem"}, 403)
        return True
    if h.path.endswith("/delete"):
        cam, iid = h.path.split("/")[3:5]
        lst = NPM["items"].get(cam, [])
        if not any(x["id"] == iid for x in lst):
            h.js({"error": "Không có mục này"}, 404)
            return True
        NPM["items"][cam] = [x for x in lst if x["id"] != iid]
        h.js({"ok": True})
        return True
    d = json.loads(body or b"{}")
    cam, day, seg, k = d.get("cam"), d.get("day"), d.get("seg"), d.get("k")
    s = next((x for x in np_segs(cam, day) if x["url"].split("?")[0].endswith("/" + str(seg))), None)
    if not s or not isinstance(k, int) or not 0 <= k < len(s["people"]):
        h.js({"error": "Không thấy sự kiện này trên PhoneNVR"}, 404)
        return True
    shots, sbs = s.get("shots"), s.get("shot_boxes")
    learn = bool(sbs and sbs[k] and shots and shots[k] is not None)
    if learn:
        NPM["n"] += 1
        iid = f"{NPM['n']:012x}"
        NPM["items"].setdefault(cam, []).append({"id": iid, "boxes": sbs[k], "w": 320, "h": 180, "fw": 640, "day": day, "seg": seg,
                                                 "t": shots[k], "at": 0, "img": f"/api/notperson/{cam}/{iid}.jpg"})
    s["people"] = s["people"][:k] + s["people"][k + 1:]
    if shots:
        s["shots"] = shots[:k] + shots[k + 1:]
    if sbs:
        s["shot_boxes"] = sbs[:k] + sbs[k + 1:]
    s["rev"] = s.get("rev", 0) + 1
    NPM["segs"].setdefault((cam, day), {})[seg] = {k2: s.get(k2) for k2 in ("people", "shots", "shot_boxes", "rev")}
    h.js({"ok": True, "learned": learn, "seg": {"people": s["people"], "shots": s.get("shots"), "shot_boxes": s.get("shot_boxes"), "rev": s["rev"]}})
    return True


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def js(self, obj, code=200):
        self.send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def do_GET(self):
        LOG.append("GET " + self.path)
        p = self.path.split("?")[0]
        if re.match(r"^/static/[a-z0-9-]+\.png$", p) and os.path.exists(os.path.join(HERE, "..", "src", p[1:])):
            return self.send(200, open(os.path.join(HERE, "..", "src", p[1:]), "rb").read(), "image/png")
        # ---- bảo vệ ổ (giả): /_disk?free=12.5&wait=1&low=0 ----
        if p == "/_clear":
            DISK.clear(); DISK.update(DISK0)
        if p == "/_disk":
            q = dict(x.split("=", 1) for x in self.path.split("?", 1)[1].split("&") if "=" in x) if "?" in self.path else {}
            DISK.update({k: (v == "1") if k in ("wait", "low") else float(v) for k, v in q.items()}); return self.js(DISK)
        # ---- tải một đoạn video (giả): /_exp?err=<mã HTTP>&delay=<giây>&size=<cỡ mỗi đoạn> đặt cách trả lời; /_clear xoá ----
        if p == "/_clear":
            EXP.clear()                          # rồi chạy tiếp /_clear chung bên dưới
        if p == "/_exp":
            q = dict(x.split("=", 1) for x in self.path.split("?", 1)[1].split("&") if "=" in x) if "?" in self.path else {}
            EXP.update({k: float(v) for k, v in q.items()}); return self.js(EXP)
        if p == "/api/segments" and EXP.get("size"):
            d = re.search(r"date=([\d-]+)", self.path).group(1)
            return self.js([dict(s, size=int(EXP["size"])) for s in segs(d)])
        if p == "/api/export":
            q = dict(x.split("=", 1) for x in self.path.split("?", 1)[1].split("&") if "=" in x) if "?" in self.path else {}
            if q.get("id"):
                body = b"\0\0\0\x18ftypmp42" + b"\0" * 2000
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4"); self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Disposition", 'attachment; filename="Tiem_x.mp4"'); self.end_headers()
                return self.wfile.write(body)
            if EXP.get("delay"):
                import time as _t; _t.sleep(EXP["delay"])
            if EXP.get("err"):
                return self.js({"error": "Đang xuất đoạn khác, thử lại sau ít phút"}, int(EXP["err"]))
            a = int(q.get("start", 0))
            return self.js({"ok": True, "url": f"/api/export?cam={q.get('cam')}&id=abc123", "size": 2012,
                            "name": f"Tiem_{q.get('day')}_{a // 3600:02d}-{a % 3600 // 60:02d}-{a % 60:02d}.mp4", "secs": 1.2, "audio": True})
        if np_get(self, p):                      # "Không phải người"
            return
        if p in ("/", "/index.html"):
            conf = json.dumps({"default": os.environ.get("MOCK_LANG", "vi"), "langs": {f[5:-5]: f[5:-5] for f in os.listdir(STATIC) if f.startswith("lang-")}})
            page = open(INDEX, encoding="utf-8").read().replace('<meta name="pnvr-i18n" content="{}">', "<meta name=\"pnvr-i18n\" content='" + conf + "'>")
            return self.send(200, page.encode(), "text/html; charset=utf-8")
        # ---- vùng nhận diện (zones): ảnh nền màn vẽ; /_zonebad = camera không trả ảnh; /_clear xoá vùng (rồi chạy tiếp /_clear chung)
        if p == "/_clear":
            [c.pop("zones", None) for c in CAMS]; ZONE["bad"] = False
        if p == "/_zonebad":
            ZONE["bad"] = True; return self.js([])
        mz = re.match(r"^/api/cameras/([a-z0-9]+)/zoneimg\.jpg$", p)
        if mz:
            if ZONE["bad"]:
                return self.send(404, b"", "text/plain")
            return self.send(200, _png(64, 36, (90, 110, 80)), "image/png")
        if p == "/_noaac":         # giả PhoneNVR không bật được luồng tiếng AAC: /api/hls/<id>_aac -> 404
            DRV["noaac"] = True; return self.js([])
        if p == "/_badint":
            DRV["badint"] = True; return self.js([])
        if p == "/_role":
            ROLE["me"] = {"id": "u1", "role": "viewer", "name": "Bé Na", "username": "na"} if "viewer" in self.path else None
            return self.js(ROLE)
        if p == "/api/users":
            return self.js({"users": USERS})
        if p == "/_hik":
            HIKST["on"] = True; HIKST["bad"] = "bad" in self.path
            return self.js(HIKST)
        if p == "/api/snaps":
            q = dict(x.split("=", 1) for x in self.path.split("?", 1)[1].split("&") if "=" in x) if "?" in self.path else {}
            if q.get("cam") != "hik1" or not HIKST["on"]:
                return self.js({"days": []} if "day" not in q else {"items": []})
            if "day" in q:
                fs = sorted(SNAPS.get(q["day"], []), reverse=True)
                return self.js({"items": [{"t": datetime.fromisoformat(f"{q['day']}T{f[:2]}:{f[2:4]}:{f[4:]}").timestamp(), "url": f"/snap/hik1/{q['day']}/{f}.jpg"} for f in fs]})
            return self.js({"days": [{"day": d, "n": len(v)} for d, v in sorted(SNAPS.items(), reverse=True) if v]})
        ms = re.match(r"^/snap/hik1/([\d-]+)/(\d{6})\.jpg$", p)
        if ms:
            k = int(ms.group(2)); return self.send(200, _png(32, 18, (40 + k * 7 % 160, 60 + k * 13 % 140, 80 + k * 3 % 120)), "image/png")
        if re.match(r"^/api/ptz/(shopcam|hik1)/thumb/[0-9a-f]{16}\.jpg$", p):
            return self.send(200, PNG, "image/png")
        if p.startswith("/api/ptz/"):
            if p.endswith("/shopcam"):
                for x in PTZP:          # giả lập: lần hỏi sau thì máy chủ đã chụp xong
                    if x.pop("busy", None):
                        x["thumb"] = f"/api/ptz/shopcam/thumb/{int(x['token']):016x}.jpg?v=2"
                return self.js({"ok": True, "pan_tilt": True, "zoom": True, "home": True, "max_presets": 16, "presets": PTZP})
            if p.endswith("/hik1"):   # PTZ qua SDK: quay được, không zoom/không về gốc, preset do PhoneNVR giữ
                return self.js({"ok": True, "proto": "hik", "pan_tilt": True, "zoom": False, "home": False, "max_presets": 16,
                                "presets": [{"token": "1", "name": "Cổng sau", "cam_name": "Cổng sau", "thumb": "/api/ptz/hik1/thumb/0000000000000001.jpg?v=1"}]})
            if p.endswith("/tri"):    # camera trả lời chậm (máy chủ chưa dò sẵn)
                import time; time.sleep(1.5)
                return self.js({"ok": True, "pan_tilt": True, "zoom": False, "home": False, "max_presets": 0, "presets": []})
            return self.js({"ok": False, "why": "camera không có PTZ"})
        if p == "/api/status":
            me = ROLE["me"] or {"id": "admin", "role": "admin", "name": "Quản trị", "username": None}
            cams = CAMS + [hik_status()] if HIKST["on"] else CAMS
            return self.js({"me": me, "cams": [c for c in cams if me["role"] == "admin" or "Tiệm" in c.get("groups", [])], "settings": {"keep_days": 2, "archive_at": "01:00", "min_free_gb": 15, "onvif_ports": "33000-34000", "snap_days": 7, "snap_max_mb": 2048, "drive_max_gb": 300, "drive_bw": 40, "drive_root": "PhoneNVR", **SET}, "archive": "-", "guard": "",
                            "drive": drive_status() if me["role"] == "admin" else None,
                            "disk": dict(DISK), "device": {"cpu_temp": 48.2, "batt_temp": 34.1, "batt": 69, "charging": False, "plugged": False, "load": 3.1,
                                       "mem": {"total": 7.55, "used": 3.12, "pct": 41.3}, "uptime": 752283, "app_uptime": 148205}, "sd": {"present": False, "on": SET.get("sd_on", True)}, "now": datetime.now().isoformat(), "hls_aac": True})
        if p == "/api/metrics":
            import math, time as _t
            now = int(_t.time()); pts = []
            for i in range(720):
                t = now - (719 - i) * 10
                if 300 < i < 330: continue   # khoảng trống: máy tắt
                pts.append({"t": t, "cpu": round(25 + 15 * math.sin(i / 20) + (i % 7), 1), "mem": round(48 + 6 * math.sin(i / 90), 1),
                            "temp": round(52 + 9 * math.sin(i / 60), 1), "btemp": round(34 + 3 * math.sin(i / 80), 1),
                            "batt": 69 - (i - 500) // 30 if 500 < i < 600 else 69, "plugged": not (500 < i < 600), "load": 3.1, "disk": round(80 - i * 0.002, 2)})
            s = int(re.search(r"since=(\d+)", self.path).group(1)) if "since=" in self.path else 0
            return self.js({"every": 10, "points": [x for x in pts if x["t"] > s]})
        if p == "/api/days":
            return self.js(([{"date": Y4, "where": ["drive"]}] if DRV["conf"] else []) + [{"date": TODAY, "where": ["int", "drive"] if DRV["conf"] else ["int"]}, {"date": Y2, "where": ["sd"]}])
        if p == "/api/drive/progress":
            s = drive_status()
            return self.js({k: s[k] for k in ("busy", "cur", "q", "last", "err", "err_t", "used")})
        if p == "/api/segments":
            d = re.search(r"date=([\d-]+)", self.path).group(1)
            return self.js(segs(d))
        if p == "/_clear":
            LOG.clear(); USERS.clear(); PTZP[:] = [{"token": "1", "name": "Cổng", "cam_name": "Preset1", "thumb": "/api/ptz/shopcam/thumb/0000000000000001.jpg?v=1"}, {"token": "2", "name": "Sân", "cam_name": "Sân"}]; ROLE["me"] = None; HIKST.update(on=False, bad=False); SET.clear(); DRV.update(conf=False, auth=False, own=False, pc=0, badint=False, noaac=False); SNAPS.clear(); SNAPS.update(snap_days0()); HIK.update(ptz_proto="hik", sdk_port=8000, snap_motion=True, snap_gap=10, snap_q=0); [c.pop("hidden", None) for c in CAMS]; CAMS.sort(key=lambda c: ORIG.index(c["id"])); return self.js([])
        if p == "/_log":
            return self.js(LOG)
        if p.startswith("/thumb/"):
            f = "shot.jpg" if re.search(r"-s\d+\.jpg$", p) else "sprite.jpg"
            return self.send(200, open(os.path.join(HERE, f), "rb").read(), "image/jpeg")
        if p.startswith("/media/int/") and DRV.get("badint"):   # /_badint: giả thẻ/máy đọc lỗi -> 404
            return self.send(404, b"", "text/plain")
        if p.startswith("/media/"):
            return self.send(200, open(os.path.join(HERE, "clip.webm"), "rb").read(), "video/webm")
        m = re.match(r"^/static/(i18n\.js|lang-[a-z]+\.json)$", p)
        if m:
            return self.send(200, open(os.path.join(STATIC, m.group(1)), "rb").read(), "application/json" if p.endswith("json") else "application/javascript")
        if p == "/static/hls.min.js":
            return self.send(200, open(os.path.join(HERE, "..", "src", "static", "hls.min.js"), "rb").read(), "application/javascript")
        m = re.match(r"^/api/hls/([a-z0-9_]+)/([A-Za-z0-9_.-]+)$", p)
        if m and m.group(1).endswith("_aac") and DRV.get("noaac"):
            return self.send(404, b"", "text/plain")
        if m:
            f = "video.m3u8" if m.group(2) == "index.m3u8" else m.group(2)
            fp = os.path.join(HERE, "hls", f)
            if not os.path.exists(fp):
                return self.send(404, b"", "text/plain")
            return self.send(200, open(fp, "rb").read(), "application/vnd.apple.mpegurl" if f.endswith("m3u8") else "video/mp4")
        if p.startswith("/static/") or p == "/manifest.webmanifest":
            return self.send(404, b"", "text/plain")
        self.send(404, b"", "text/plain")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        LOG.append("POST " + self.path)
        if np_post(self, body):                  # "Không phải người"
            return
        if self.path == "/api/cameras":
            LOG.append("BODY /api/cameras " + body.decode("utf-8", "replace"))
            d = json.loads(body or b"{}")
            if "live_detect" in d:        # PhoneNVR tự phát hiện người: giữ cài đặt + trạng thái giả trên camera
                for c in CAMS:
                    if c["id"] == d.get("id"):
                        c.update(live_detect=bool(d["live_detect"]), live_hours=d.get("live_hours", ""),
                                 live={"state": "đang theo dõi", "events": 2, "hw": True} if d["live_detect"] else None)
            if d.get("id") == "hik1":     # lưu các trường SDK của camera giả
                HIK.update({k: d[k] for k in ("ptz_proto", "sdk_port", "snap_motion", "snap_gap", "snap_q", "mode", "name") if k in d})
        if self.path == "/api/snaps/delete":
            d = json.loads(body or b"{}")
            LOG.append("BODY /api/snaps/delete " + json.dumps(d, ensure_ascii=False))
            if ROLE["me"] and ROLE["me"]["role"] != "admin":
                return self.js({"error": "Chỉ quản trị được xoá"}, 403)
            if d.get("cam") != "hik1" or d.get("day") not in SNAPS:
                return self.js({"error": "Không có ảnh ngày này"}, 404)
            n = len(SNAPS.pop(d["day"]))
            return self.js({"ok": True, "deleted": n})
        if self.path == "/api/settings":
            d = json.loads(body or b"{}")
            LOG.append("BODY /api/settings " + json.dumps(d, ensure_ascii=False))
            if "drive_root" in d and re.search(r'[\\:*?"<>|]', d["drive_root"]):
                return self.js({"error": "Thư mục Drive: tên thư mục không hợp lệ"}, 400)
            SET.update({k: d[k] for k in ("snap_days", "snap_max_mb", "drive_max_gb", "drive_bw", "drive_root", "sd_on", "min_free_gb", "guard_buffer_gb", "public_url") if k in d})
            if not re.fullmatch(r"[\d\s,;-]*", str(d.get("onvif_ports", ""))):
                return self.js({"error": "Dải cổng ONVIF: 'abc' không phải cổng hay dải cổng (vd. 33000-34000)"}, 400)
        if self.path == "/api/drive/connect":
            d = json.loads(body or b"{}")
            if "refresh_token" not in str(d.get("token", "")):
                return self.js({"error": "Mã không đúng: dán nguyên đoạn mà lệnh rclone authorize in ra (giữa ---> và <---End paste)"}, 400)
            DRV["conf"] = True
            return self.js({"ok": True})
        if self.path == "/api/drive/auth":
            d = json.loads(body or b"{}")
            LOG.append("BODY /api/drive/auth " + json.dumps(d, ensure_ascii=False))
            if (d.get("client_id") or d.get("client_secret")) and not str(d.get("client_id", "")).endswith(".apps.googleusercontent.com"):
                return self.js({"error": "Client ID phải có dạng …apps.googleusercontent.com"}, 400)
            DRV["own"] = bool(d.get("client_id")) or DRV.get("own", False)
            DRV["auth"] = True
            return self.js({"ok": True, "url": "https://accounts.google.com/o/oauth2/auth?scope=drive.file&state=st123"})
        if self.path == "/api/drive/auth/finish":
            d = json.loads(body or b"{}")
            if not DRV.get("auth"):
                return self.js({"error": "Phiên kết nối đã hết hạn, bấm lại “Mở trang Google”"}, 400)
            if "code=" not in str(d.get("url", "")):
                return self.js({"error": "Chưa đúng: dán nguyên địa chỉ bắt đầu bằng http://127.0.0.1:53682/?state=… (có code=…)"}, 400)
            DRV.update(conf=True, auth=False)
            return self.js({"ok": True})
        if self.path == "/api/drive/disconnect":
            DRV["conf"] = False; DRV["own"] = False
            return self.js({"ok": True})
        if self.path == "/api/drive/now":
            return self.js({"ok": True})
        if self.path.startswith("/api/whep/"):
            path = self.path[len("/api/whep/"):]
            if path == "sidecam_alt":
                return self.js({"error": "the stream doesn't contain any supported codec, which are currently AV1, VP9, VP8, H265, H264"}, 502)
            return self.js({"error": "no stream"}, 502)
        if self.path == "/api/onvif/discover":
            d = json.loads(body or b"{}")
            LOG.append("BODY /api/onvif/discover " + json.dumps(d, ensure_ascii=False))
            if d.get("host") == "khongco":
                return self.js({"error": "Không thấy ONVIF ở khongco (đã thử cổng 80, 8000)."}, 404)
            h = d.get("host")
            return self.js({"ok": True, "port": 6688, "device": "Tenda CP7", "firmware": "1.2", "ptz": True, "events": True, "warn": "",
                            "profiles": [{"token": "P0", "name": "main", "codec": "H.265", "w": 2560, "h": 1440, "fps": "15", "uri": f"rtsp://{h}/stream0"},
                                         {"token": "P1", "name": "sub", "codec": "H.264", "w": 640, "h": 360, "fps": "15", "uri": f"rtsp://{h}/stream1"}],
                            "main": f"rtsp://{h}/stream0", "sub": f"rtsp://{h}/stream1"})
        if self.path == "/api/onvif/scan":
            d = json.loads(body or b"{}")
            LOG.append("BODY /api/onvif/scan " + json.dumps(d, ensure_ascii=False))
            host0 = re.sub(r"^rtsp://(?:[^@/]*@)?([^:/]+).*$", r"\1", CAMS[0].get("url", ""))
            items = [{"host": "192.168.0.100", "onvif_port": 6688, "name": "TD-IPC", "model": "CP7V1.0", "rtsp": None, "via": "onvif", "added": "", "added_id": ""},
                     {"host": host0, "onvif_port": 6688, "name": "Tenda", "model": "CT6V20", "rtsp": None, "via": "onvif", "added": CAMS[0]["name"], "added_id": CAMS[0]["id"]}]
            if d.get("deep"):
                items.append({"host": "192.168.0.120", "onvif_port": None, "name": "", "model": "", "rtsp": 554, "via": "rtsp", "added": "", "added_id": ""})
            return self.js({"ok": True, "items": items, "me": "192.168.0.10", "deep": bool(d.get("deep"))})
        if self.path.startswith("/api/ptz/"):
            d = json.loads(body or b"{}")
            LOG.append("BODY " + self.path + " " + json.dumps(d, ensure_ascii=False))
            if d.get("act") == "set":
                PTZP.append({"token": str(len(PTZP) + 10), "name": d["name"], "cam_name": d["name"], "busy": True})
                return self.js({"ok": True, "presets": PTZP})
            if d.get("act") == "rename":
                for x in PTZP:
                    if x["token"] == d.get("token"):
                        x["name"] = d.get("name") or x["cam_name"]
                return self.js({"ok": True, "presets": PTZP})
            if d.get("act") in ("snap", "snapall"):
                for x in PTZP:
                    if d.get("act") == "snapall" and not x.get("thumb") or x["token"] == d.get("token"):
                        x["busy"] = True
                return self.js({"ok": True, "presets": PTZP})
            if d.get("act") == "goto":
                for x in PTZP:
                    if x["token"] == d.get("token") and not x.get("thumb"):
                        x["busy"] = True
            if d.get("act") == "remove":
                PTZP[:] = [x for x in PTZP if x["token"] != d.get("token")]
                return self.js({"ok": True, "presets": PTZP})
            return self.js({"ok": True})
        if self.path == "/api/users":
            d = json.loads(body or b"{}")
            LOG.append("BODY /api/users " + json.dumps(d, ensure_ascii=False))
            u = next((x for x in USERS if x["id"] == d.get("id")), None)
            if not u:
                u = {"id": f"u{len(USERS) + 1}", "has_pw": False, "disabled": False, "invite_exp": 2e9, "last_login": None}
                USERS.append(u)
                u.update(name=d["name"], username=d["username"].lower(), groups=d.get("groups"))
                return self.js({"ok": True, "user": u, "code": "1A2B-3C4D-5E6F"})
            u.update(name=d["name"], username=d["username"].lower(), groups=d.get("groups"))
            return self.js({"ok": True, "user": u})
        mu = re.match(r"^/api/users/(u\d+)/(delete|disable|invite)$", self.path)
        if mu:
            u = next((x for x in USERS if x["id"] == mu.group(1)), None)
            d = json.loads(body or b"{}")
            if mu.group(2) == "delete":
                USERS.remove(u)
            elif mu.group(2) == "disable":
                u["disabled"] = bool(d.get("disabled"))
            else:
                u["has_pw"] = False
                return self.js({"ok": True, "code": "9Z9Z-8Y8Y-7X7X"})
            return self.js({"ok": True})
        mz = re.match(r"^/api/cameras/([a-z0-9]+)/zones$", self.path)   # vùng nhận diện: kiểm như server thật (rút gọn)
        if mz:
            LOG.append("BODY " + self.path + " " + body.decode("utf-8", "replace"))
            z = json.loads(body or b"{}").get("zones") or []
            if len(z) > 4 or any(not 3 <= len(pp) <= 20 or any(not (0 <= v <= 1) for q in pp for v in q) for pp in z):
                return self.js({"error": "Vùng nhận diện không hợp lệ"}, 400)
            for c in CAMS:
                if c["id"] == mz.group(1):
                    if z:
                        c["zones"] = z
                    else:
                        c.pop("zones", None)
            return self.js({"ok": True, "zones": z})
        mh = re.match(r"^/api/cameras/([a-z0-9]+)/hide$", self.path)
        if mh:
            d = json.loads(body or b"{}")
            for c in CAMS:
                if c["id"] == mh.group(1):
                    c["hidden"] = bool(d.get("hidden"))
            return self.js({"ok": True})
        if self.path == "/api/cameras/order":
            ids = json.loads(body or b"{}").get("ids") or []
            LOG.append("BODY /api/cameras/order " + ",".join(ids))
            CAMS.sort(key=lambda c: ids.index(c["id"]) if c["id"] in ids else 99)
        if self.path == "/api/cameras/test":
            d = json.loads(body or b"{}")
            return self.js({"url": {"ok": False, "error": "Camera từ chối cổng 8544: cổng RTSP sai. Camera đang mở cổng 8554, thử đổi sang cổng đó."},
                            "url_sub": {"ok": True, "codec": "hevc", "info": "H.265 · 640×360 · có tiếng", "warn": "H.265: ..."}} if d.get("url") else {})
        self.js({"ok": True})



# ---------- Cảnh báo giả (camera mất kết nối, thông báo có người, Telegram) ----------
# /_down?shopcam,sidecam = các camera này mất kết nối từ 18/12 07:50 (down_since trong /api/status + /api/down); /_clear bỏ.
# Không gửi gì ra ngoài: "Gửi thử" chỉ ghi vào /_log (/_tgbad = giả Telegram báo lỗi).
DISK0 = {"free": 80, "total": 100, "soft": 15, "force_at": 13, "floor": 10, "wait": False, "low": False}
DISK = dict(DISK0)   # bảo vệ ổ (giả): /_disk?free=12.5&wait=1&low=0 đặt; /_clear trả về mặc định
ALERT0 = {"tg_chat": "", "tg_topic": "", "down_on": False, "down_min": 10, "people_on": False, "people_cams": None,
          "people_hours": "", "people_gap": 10, "disk_on": False}
ALERT = dict(ALERT0, _tok=False, _bad=False)
DOWN_T = int(datetime(2026, 12, 18, 7, 50).timestamp())


def alert_pub():
    return {k: v for k, v in ALERT.items() if not k.startswith("_")} | {
        "tg_token_set": ALERT["_tok"], "tg_default": True, "tg_default_chat": True, "tg_default_topic": "77", "tg_ready": True,
        "tg_src": "cctv" if ALERT["_tok"] else "file"}


_al_get0, _al_post0 = H.do_GET, H.do_POST


def _al_get(self):
    p = self.path.split("?")[0]
    if p == "/_clear":
        ALERT.clear(); ALERT.update(ALERT0, _tok=False, _bad=False)
        for c in CAMS:
            c.pop("down_since", None)
    if p == "/_down":
        ids = self.path.split("?", 1)[1].split(",") if "?" in self.path else []
        for c in CAMS:
            c["down_since"] = DOWN_T if c["id"] in ids else 0
            c["online"] = c["id"] not in ids
        LOG.append("GET " + self.path); return self.js([])
    if p == "/_tgbad":
        ALERT["_bad"] = True; return self.js([])
    if p == "/api/down":
        LOG.append("GET " + self.path)
        me = ROLE["me"] or {"role": "admin"}
        return self.js({"down": [{"id": c["id"], "name": c["name"], "since": c["down_since"]} for c in CAMS if c.get("down_since")
                                 and (me["role"] == "admin" or "Tiệm" in c.get("groups", []))], "now": int(datetime.now().timestamp())})
    if p == "/api/alerts":
        LOG.append("GET " + self.path)
        return self.js({"error": "Tài khoản này chỉ được xem"}, 403) if ROLE["me"] else self.js(alert_pub())
    return _al_get0(self)


def _al_post(self):
    if not self.path.startswith("/api/alerts"):
        return _al_post0(self)
    n = int(self.headers.get("Content-Length") or 0)
    d = json.loads(self.rfile.read(n) or b"{}")
    LOG.append("POST " + self.path); LOG.append(f"BODY {self.path} " + json.dumps(d, ensure_ascii=False))
    if ROLE["me"]:
        return self.js({"error": "Tài khoản này chỉ được xem"}, 403)
    if self.path == "/api/alerts/test":
        return self.js({"error": "Gửi thử lỗi: HTTP 400: Bad Request: chat not found"}, 502) if ALERT["_bad"] else self.js({"ok": True})
    if "people_hours" in d and d["people_hours"] and not re.fullmatch(r"\d\d:\d\d-\d\d:\d\d", d["people_hours"]):
        return self.js({"error": "Khung giờ: dạng 22:00-06:00, để trống = cả ngày"}, 400)
    if "down_min" in d and not 1 <= int(d["down_min"] or 0) <= 1440:
        return self.js({"error": "Số phút mất kết nối: từ 1 đến 1440"}, 400)
    ALERT.update({k: d[k] for k in ALERT0 if k in d})
    if d.get("tg_token_clear"):
        ALERT["_tok"] = False
    elif d.get("tg_token"):
        ALERT["_tok"] = True
    return self.js(alert_pub())


H.do_GET, H.do_POST = _al_get, _al_post


# ---------- Sao lưu cấu hình giả (Cài đặt > Sao lưu cấu hình) ----------
# /_bkdrive?0 = giả chưa kết nối Drive (?1 = có lại); /_bkfail = lần "Sao lưu ngay" tới bị lỗi; /_clear đặt lại.
# "Sao lưu ngay" chạy nền ~1,5 giây rồi xong. Không gửi gì ra ngoài; mật khẩu (giả) chỉ nhớ đã đặt hay chưa.
BK0 = {"on": True, "at": "03:00", "keep": 14, "key_set": False, "drive": True, "busy": False, "dir": "PhoneNVR/_config",
       "last_t": 0, "name": "", "size": None, "files": None, "count": None, "err": "", "err_t": 0}
BK = dict(BK0, _fail=False)


def bk_pub():
    why = "Chưa đặt mật khẩu sao lưu" if not BK["key_set"] else "" if BK["drive"] else "Chưa kết nối Google Drive"
    return {k: v for k, v in BK.items() if not k.startswith("_")} | {"why": why}


def bk_finish():
    import time
    time.sleep(1.5)
    t = int(time.time())
    if BK["_fail"]:
        BK.update(err="tải lên Drive lỗi: googleapi: Error 403: giả", err_t=t, busy=False, _fail=False)
    else:
        BK.update(last_t=t, name=datetime.fromtimestamp(t).strftime("phonenvr-config-%Y%m%d-%H%M%S.tar.gz.enc"), size=18432, files=17,
                  count=min(14, (BK["count"] or 0) + 1), err="", err_t=0, busy=False)


_bk_get0, _bk_post0 = H.do_GET, H.do_POST


def _bk_get(self):
    p = self.path.split("?")[0]
    if p == "/_clear":
        BK.clear(); BK.update(BK0, _fail=False)
    if p == "/_bkdrive":
        BK["drive"] = self.path.endswith("?1"); return self.js(bk_pub())
    if p == "/_bkfail":
        BK["_fail"] = True; return self.js([])
    if p == "/api/backup":
        LOG.append("GET " + self.path)
        return self.js({"error": "Tài khoản này chỉ được xem"}, 403) if ROLE["me"] else self.js(bk_pub())
    return _bk_get0(self)


def _bk_post(self):
    if not self.path.startswith("/api/backup"):
        return _bk_post0(self)
    n = int(self.headers.get("Content-Length") or 0)
    d = json.loads(self.rfile.read(n) or b"{}")
    LOG.append("POST " + self.path); LOG.append(f"BODY {self.path} " + json.dumps(d, ensure_ascii=False))
    if ROLE["me"]:
        return self.js({"error": "Tài khoản này chỉ được xem"}, 403)
    if self.path == "/api/backup/now":
        if bk_pub()["why"]:
            return self.js({"error": bk_pub()["why"]}, 400)
        BK["busy"] = True
        import threading
        threading.Thread(target=bk_finish, daemon=True).start()
        return self.js(bk_pub())
    if "at" in d and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(d["at"])):
        return self.js({"error": "Giờ sao lưu: dạng HH:MM, vd. 03:00"}, 400)
    k = d.get("key")
    if k and (len(k) < 10 or k != k.strip()):
        return self.js({"error": "Mật khẩu sao lưu: từ 10 đến 200 ký tự"}, 400)
    BK.update({x: d[x] for x in ("on", "at") if x in d})
    if d.get("key_clear"):
        BK["key_set"] = False
    elif k:
        BK["key_set"] = True
    return self.js(bk_pub())


H.do_GET, H.do_POST = _bk_get, _bk_post

# ---------- Nhiều sự kiện (tests/ui_events.js): /_manyev bật, /_clear tắt ----------
# Mỗi camera ghi hình: 96 đoạn 15 phút cả ngày (kể cả đêm), khoảng 1/2 số đoạn có người theo cụm (các lần cách nhau 10–90 s,
# để trang Sự kiện gộp "×N"), mọi lần có ảnh + ô người. Thêm camera chỉ xem "yoo1" có PhoneNVR tự phát hiện người: ảnh có "p": 1.
# Sinh tất định theo (camera, ngày, số đoạn). "Không phải người" (np_post) dùng chung dữ liệu này.
import random as _rnd
MANY = {"on": False}
LIVECAM = {"id": "yoo1", "name": "Cổng Yoosee", "mode": "view", "schedule": "00:00-24:00", "enabled": True, "archive": False, "transport": "udp",
           "url": "rtsp://admin:***@1.1.1.7:554/onvif1", "url_sub": "rtsp://admin:***@1.1.1.7:554/onvif2", "stream": "main", "keep_days": 1,
           "online": True, "recording": False, "bytes": 1, "paths": {"main": "yoo1", "sub": "yoo1_alt"}, "groups": ["Nhà"], "onvif": 0,
           "onvif_port": 0, "enc_opt": "auto", "enc": "không áp dụng: camera chỉ xem", "codecs": {"main": "H265", "sub": "H265"},
           "live_detect": True, "live_hours": "", "snap_gap": 10}


def many_segs(cam, day):
    out = []
    for i in range(96):
        hh, mm = divmod(i * 15, 60)
        r = _rnd.Random(_z.crc32(f"{cam}|{day}|{i}".encode()))
        ppl = []
        if r.random() < 0.55:
            for _ in range(r.randint(1, 3)):
                t = r.uniform(5, 700)
                for _ in range(r.randint(1, 9)):
                    d = r.uniform(2, 6)
                    if t + d >= 895:
                        break
                    ppl.append([round(t, 1), round(t + d, 1)])
                    t += d + r.uniform(10, 90)
        ppl.sort()
        ppl = [p for k, p in enumerate(ppl) if not k or p[0] > ppl[k - 1][1]]   # không chồng nhau
        stem = f"{hh:02d}-{mm:02d}-00-{i:06d}"
        out.append({"start": f"{day}T{hh:02d}:{mm:02d}:00", "dur": 900, "src": "int", "url": f"/media/int/{cam}/{day}/{stem}.mp4?v=1",
                    "size": 1, "scanned": True, "audio": True, "people": ppl, "thumb": THUMB,
                    "shots": [round(a + 1, 1) for a, b in ppl], "shot_boxes": [[[100, 50, 160, 200]] for _ in ppl]})
    return out


def many_snaps(day):
    """Ảnh có người (PhoneNVR trực tiếp) của yoo1, mới nhất trước: cụm 1–6 ảnh cách nhau 20–70 s."""
    r = _rnd.Random(_z.crc32(f"yoo1|{day}".encode()))
    base = datetime.fromisoformat(day + "T00:00:00").timestamp()
    ts, t = [], r.uniform(600, 3600)
    while t < 86000:
        for _ in range(r.randint(1, 6)):
            ts.append(int(t)); t += r.uniform(20, 70)
        t += r.uniform(900, 5400)
    return [{"t": base + x, "url": f"/snap/yoo1/{day}/{datetime.fromtimestamp(base + x):%H%M%S}.jpg", "p": 1} for x in sorted(ts, reverse=True)]


_np_segs0 = np_segs


def np_segs(cam, day):
    if not MANY["on"]:
        return _np_segs0(cam, day)
    out = many_segs(cam, day)
    mods = NPM["segs"].get((cam, day), {})
    for x in out:
        x.update(mods.get(x["url"].split("?")[0].rsplit("/", 1)[1], {}))
    return out


_mv_get0 = H.do_GET


def _mv_get(self):
    p = self.path.split("?")[0]
    if p == "/_clear":
        MANY["on"] = False
        CAMS[:] = [c for c in CAMS if c["id"] != "yoo1"]
    if p == "/_manyev":
        MANY["on"] = True
        if not any(c["id"] == "yoo1" for c in CAMS):
            n = len(many_snaps(TODAY))
            CAMS.append(dict(LIVECAM, snap={"on": True, "live": True, "today": n, "last": many_snaps(TODAY)[0]["t"]},
                             live={"state": "đang theo dõi", "events": n, "hw": True}))
        LOG.append("GET " + self.path)
        return self.js(MANY)
    if MANY["on"] and p == "/api/snaps" and "cam=yoo1" in self.path:
        LOG.append("GET " + self.path)
        q = dict(x.split("=", 1) for x in self.path.split("?", 1)[1].split("&") if "=" in x)
        if "day" in q:
            return self.js({"items": many_snaps(q["day"])})
        return self.js({"days": [{"day": d, "n": len(many_snaps(d))} for d in (TODAY, Y1)]})
    if MANY["on"] and re.match(r"^/snap/yoo1/[\d-]+/\d{6}\.jpg$", p):
        return self.send(200, _png(32, 18, (150, 120, 60)), "image/png")
    return _mv_get0(self)


H.do_GET = _mv_get

# ---------- Drive giữ lâu hơn (dọn thưa) + camera dừng ghi (tests/ui_retain.js) ----------
# /_retain: kết nối Drive giả; Tiệm bật Drive 30 ngày, giữ đầy đủ 3 ngày (đã dọn thưa); Tenda Drive 10 ngày, chưa bật.
#   /api/status drive.thin có ước lượng; ngày cách đây 5 ngày chỉ còn trên Drive và đã thưa (2 đoạn cách xa nhau).
# /_stall?shopcam,sidecam = các camera này dừng ghi từ 18/12 08:10 (rec_stall). /_clear bỏ hết.
ALERT0["rec_on"] = False
ALERT["rec_on"] = False
RT = {"on": False}
STALL_T = int(datetime(2026, 12, 18, 8, 10).timestamp())
_ds_rt0 = drive_status


def drive_status():
    s = _ds_rt0()
    if s.get("conf") and RT["on"]:
        s["thin"] = {"saved": 41_200_000_000, "drop": 312, "cams": [
            {"id": "shopcam", "name": "Tiệm", "days": 30, "full": 3, "on": True, "day_b": 15_000_000_000, "keep": 0.48},
            {"id": "sidecam", "name": "Tenda", "days": 10, "full": 0, "on": False, "day_b": 3_000_000_000, "keep": 0.9}]}
    return s


def rt_segs(day):
    out = []
    for hh, ppl in (("08-30-00-000001", [[300.0, 330.0]]), ("14-15-00-000002", [[20.0, 40.0]])):
        out.append({"start": f"{day}T{hh[:8].replace('-', ':')}", "dur": 900, "src": "drive", "url": f"/media/drive/shopcam/{day}/{hh}.mp4?v=1",
                    "size": 1, "scanned": True, "audio": False, "people": ppl, "thumb": None, "shots": None})
    return out


_rt_get0 = H.do_GET


def _rt_get(self):
    p = self.path.split("?")[0]
    if p == "/_clear":
        RT["on"] = False
        for c in CAMS:
            for k in ("drive_days", "drive_full_days", "drive_pad", "rec_stall"):
                c.pop(k, None)
    if p == "/_retain":
        RT["on"] = True; DRV["conf"] = True
        next(c for c in CAMS if c["id"] == "shopcam").update(drive_days=30, drive_full_days=3, drive_pad=True)
        next(c for c in CAMS if c["id"] == "sidecam").update(drive_days=10)
        LOG.append("GET " + self.path); return self.js([])
    if p == "/_stall":
        ids = self.path.split("?", 1)[1].split(",") if "?" in self.path else []
        for c in CAMS:
            c["rec_stall"] = STALL_T if c["id"] in ids else 0
        LOG.append("GET " + self.path); return self.js([])
    dd = lambda k: (date.today() - timedelta(days=k)).isoformat()   # tính lúc hỏi: server giả chạy qua nửa đêm vẫn đúng
    if RT["on"] and p == "/api/days":
        LOG.append("GET " + self.path)
        return self.js([{"date": dd(0), "where": ["int", "drive"]}, {"date": dd(4), "where": ["drive"]}, {"date": dd(5), "where": ["drive"]}])
    if RT["on"] and p == "/api/segments" and f"date={dd(5)}" in self.path:
        LOG.append("GET " + self.path)
        return self.js(rt_segs(dd(5)))
    return _rt_get0(self)


H.do_GET = _rt_get


ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("MOCK_PORT", "8765"))), H).serve_forever()   # MOCK_PORT: chạy song song nhiều bản
