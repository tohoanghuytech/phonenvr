"""Báo chuyển động ONVIF (bước 1: chỉ nghe, ghi file) + dò camera trong mạng + báo cáo đối chiếu.
python3 tests/test_motion.py src/cctv.py"""
import json, os, re, sys, tempfile, threading, time, importlib.util
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
HERE = os.path.dirname(os.path.abspath(__file__))
spec2 = importlib.util.spec_from_file_location("mr", os.path.join(HERE, "..", "ops", "motion_report.py")); mr = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(mr)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.LOG = T + "/log"; m.MOTION = T + "/motion"; m.MOTION_GAP = 0.05; m.MOTION_LISTEN = True; m.PTZ_F = T + "/ptz_state.json"
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
CALLS = []
SEQ = ["false", "true", "true", "false"]      # trạng thái IsMotion trả về ở các lần PullMessages
CAM = {"events": True, "pull_fail": False}


def env(body):
    return f'<?xml version="1.0"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tt="x" xmlns:tev="e" xmlns:wsnt="n" xmlns:wsa="a" xmlns:tds="w"><s:Body>{body}</s:Body></s:Envelope>'


def note(v, topic="tns1:RuleEngine/CellMotionDetector/Motion"):
    return (f'<wsnt:NotificationMessage><wsnt:Topic Dialect="x">{topic}</wsnt:Topic><wsnt:Message><tt:Message UtcTime="2026-12-16T10:00:00Z" PropertyOperation="Initialized">'
            '<tt:Source><tt:SimpleItem Name="VideoSourceConfigurationToken" Value="V_SRC_000"/><tt:SimpleItem Name="Rule" Value="R"/></tt:Source>'
            f'<tt:Data><tt:SimpleItem Name="IsMotion" Value="{v}"/></tt:Data></tt:Message></wsnt:Message></wsnt:NotificationMessage>')


class Cam(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        b = self.rfile.read(int(self.headers["Content-Length"])).decode()
        act = re.search(r"<s:Body><(\w+)", b).group(1)
        CALLS.append((act, b))
        base = "http://10.9.9.9:6688"   # camera báo IP nội bộ: phải thay bằng địa chỉ đã với tới
        if act == "GetCapabilities":
            r = "<tds:GetCapabilitiesResponse>" + (f"<tt:Events><tt:XAddr>{base}/onvif/events</tt:XAddr><tt:WSPullPointSupport>true</tt:WSPullPointSupport></tt:Events>" if CAM["events"] else "") + "</tds:GetCapabilitiesResponse>"
        elif act == "CreatePullPointSubscription":
            r = f"<tev:CreatePullPointSubscriptionResponse><tev:SubscriptionReference><wsa:Address>{base}/onvif/sub?a=1&amp;b=2</wsa:Address></tev:SubscriptionReference></tev:CreatePullPointSubscriptionResponse>"
        elif act == "PullMessages":
            if CAM["pull_fail"]:
                self.send_response(500); self.end_headers(); return
            n = sum(1 for a, _ in CALLS if a == "PullMessages")
            v = SEQ[min(n - 1, len(SEQ) - 1)]
            r = "<tev:PullMessagesResponse>" + note(v) + note("true", "tns1:Device/Trigger/DigitalInput") + "</tev:PullMessagesResponse>"
        else:
            r = f"<wsnt:{act}Response/>"
        out = env(r).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)


srv = ThreadingHTTPServer(("127.0.0.1", 0), Cam)
threading.Thread(target=srv.serve_forever, daemon=True).start()
DEV = f"http://127.0.0.1:{srv.server_port}/onvif/device_service"
FIND0 = m.onvif_find
m.onvif_find = lambda host, port=None, fresh=False, **kw: DEV if host == "192.168.0.50" else None
C = {"id": "cam1", "name": "Cam 1", "url": "rtsp://admin:pw@192.168.0.50:554/stream0", "mode": "record"}
m.save(m.CAMS_F, [C, {"id": "xem", "name": "Xem", "url": "rtsp://192.168.0.51/x", "mode": "view"},
                  {"id": "khong", "name": "K", "url": "rtsp://192.168.0.99/x"}])

# ----- đọc tin nhắn -----
items = m.motion_items(env(note("true") + note("false", "tns1:VideoSource/MotionAlarm") + note("true", "tns1:Device/Trigger/DigitalInput")))
ok(len(items) == 2 and items[0][1] is True and items[1][1] is False, "motion_items: chỉ chủ đề chuyển động, đọc IsMotion/State")
ok(m.motion_items("rác") == [] and m.motion_items(None) == [], "motion_items: dữ liệu lạ -> rỗng")
ok(m.motion_wanted(C) and not m.motion_wanted({"mode": "view"}) and not m.motion_wanted({"enabled": False}), "chỉ nghe camera ghi hình đang bật")

# ----- luồng nghe với camera giả -----
m._mot["cam1"] = {"state": "", "ok": False, "on": False}
th = threading.Thread(target=m.motion_watch, args=("cam1",), daemon=True); th.start()
for _ in range(100):
    if sum(1 for a, _ in CALLS if a == "PullMessages") >= 6:
        break
    time.sleep(0.05)
st = m.motion_public("cam1")
ok(st["ok"] and st["state"] == "đang nghe", "đăng ký PullPoint, trạng thái 'đang nghe'")
m._mot["cam1"]["stop"] = True; th.join(5)
acts = [a for a, _ in CALLS]
ok(not th.is_alive() and acts[-1] == "Unsubscribe", "dừng thì huỷ đăng ký với camera")
pull = next(b for a, b in CALLS if a == "PullMessages")
ok(f"127.0.0.1:{srv.server_port}/onvif/sub?a=1&amp;b=2</wsa:To>" in pull and "PullMessagesRequest</wsa:Action>" in pull,
   "PullMessages gửi WS-Addressing To/Action, địa chỉ nội bộ đã thay bằng địa chỉ với tới được")
ok("<Username>admin</Username>" in pull and "PasswordDigest" in pull, "PullMessages có đăng nhập (digest)")
ok(all(a.startswith("Get") or a in ("CreatePullPointSubscription", "PullMessages", "Renew", "Unsubscribe") for a in acts),
   "chỉ dùng lệnh đọc + đăng ký sự kiện (không đổi cài đặt camera)")
day = time.strftime("%Y-%m-%d")
f = json.load(open(m.motion_file("cam1", day)))
ok(len(f["cov"]) == 1 and f["cov"][0][1] > f["cov"][0][0] and not f.get("now"), "file ngày: một khoảng đang nghe, đã đóng khi dừng")
ok(len(f["on"]) == 1 and f["cov"][0][0] <= f["on"][0][0] < f["on"][0][1] <= f["cov"][0][1], "file ngày: một khoảng chuyển động (false→true→true→false)")
ok(oct(os.stat(m.motion_file("cam1", day)).st_mode)[-3:] == "600", "file chuyển động chỉ chủ đọc được")

# camera không có sự kiện / không ONVIF: không lặp, hẹn thử lại
CAM["events"] = False
m._mot["cam1"] = {"state": "", "ok": False, "on": False}
m.motion_watch("cam1")
ok(m._mot["cam1"]["state"] == "camera không có dịch vụ sự kiện" and m._mot["cam1"]["retry"] > time.time() + 3000, "camera không có sự kiện: thử lại sau 1 giờ")
m._mot["khong"] = {"state": "", "ok": False, "on": False}
m.motion_watch("khong")
ok(m._mot["khong"]["state"] == "không có ONVIF", "camera không ONVIF: báo 'không có ONVIF'")
CAM["events"] = True

# mất kết nối giữa chừng: đóng khoảng, đánh dấu lỗi
CALLS.clear(); SEQ[:] = ["true"]
m._mot["cam1"] = {"state": "", "ok": False, "on": False}
sl = m.time.sleep
th = threading.Thread(target=m.motion_watch, args=("cam1",), daemon=True); th.start()
for _ in range(100):
    if sum(1 for a, _ in CALLS if a == "PullMessages") >= 3:
        break
    time.sleep(0.05)
CAM["pull_fail"] = True
for _ in range(100):
    if not m._mot["cam1"]["ok"]:
        break
    time.sleep(0.05)
ok(m._mot["cam1"]["state"].startswith("mất kết nối") and not m._mot["cam1"]["on"], "PullMessages lỗi: trạng thái 'mất kết nối'")
m._mot["cam1"]["stop"] = True; th.join(20)
f = json.load(open(m.motion_file("cam1", day)))
ok(len(f["cov"]) == 2 and len(f["on"]) == 2, "mất kết nối: khoảng nghe + khoảng chuyển động đang mở được đóng lại")
CAM["pull_fail"] = False

# ----- MotionLog: qua nửa đêm, khởi động lại giữa chừng -----
m.MOTION = T + "/m2"
mid = time.mktime(datetime(2026, 12, 16).timetuple())
lg = m.MotionLog("c")
lg.ok(mid - 100); lg.motion(mid - 50, True); lg.ok(mid + 30); lg.flush()
d1 = json.load(open(m.motion_file("c", "2026-12-15"))); d2 = json.load(open(m.motion_file("c", "2026-12-16")))
ok(d1["cov"] == [[mid - 100, mid]] and d1["on"] == [[mid - 50, mid]], "qua nửa đêm: ngày cũ chốt tới 00:00")
ok(d2["now"] == {"cov": [mid, mid + 30], "on": [mid, mid + 30]}, "qua nửa đêm: ngày mới ghi khoảng đang mở ở 'now'")
lg2 = m.MotionLog("c")                                  # giả lập khởi động lại: 'now' cũ thành khoảng đã đóng
lg2.ok(mid + 100); lg2.motion(mid + 100, False); lg2.ok(mid + 160); lg2.flush()
d2 = json.load(open(m.motion_file("c", "2026-12-16")))
ok(d2["cov"] == [[mid, mid + 30]] and d2["on"] == [[mid, mid + 30]] and d2["now"]["cov"] == [mid + 100, mid + 160] and d2["now"]["on"] is None,
   "khởi động lại: khoảng cũ đóng ở mốc cuối, không nhân đôi, khoảng mới tách riêng")
lg2.flush(); lg2.flush()
d2 = json.load(open(m.motion_file("c", "2026-12-16")))
ok(len(d2["cov"]) == 1 and len(d2["on"]) == 1, "ghi nhiều lần không nhân đôi khoảng")

# ----- báo cáo đối chiếu (ops/motion_report.py) -----
t0 = time.mktime(datetime(2026, 12, 16, 8, 0, 0).timetuple())
meta = {"08-00-00-000000.mp4": {"people": [[100, 110], [500, 504]], "frames": 450},
        "08-15-00-000000.mp4": {"people": [[60, 70]], "frames": 450},
        "bad.mp4": {"people": [[1, 2]]}, "static.json": 1}
mot = {"on": [[t0 + 95, t0 + 112]], "cov": [[t0, t0 + 900 + 30]], "now": {"cov": [t0 + 1500, t0 + 1800], "on": [t0 + 1600, t0 + 1620]}}
r = mr.report(mot, meta, "2026-12-16", 10)
ok(r["scanned_h"] == 0.5 and r["people"] == 3, "báo cáo: 2 đoạn = 0,5 giờ, 3 lần có người")
ok(r["cover"] == round(100 * (930 + 300) / 1800, 1), "báo cáo: độ phủ tính trên thời gian đã quét (kể cả 'now')")
ok(r["people_seen"] == 2 and r["miss"] == 1 and r["miss_at"] == ["08:08:20"], "báo cáo: lần 08:08:20 không có chuyển động -> sót; lần 08:16:00 ngoài lúc nghe -> không tính")
keep = (112 + 10) - (95 - 10) + (1620 + 10) - (1600 - 10)
ok(r["save_pct"] == round(100 * (1230 - keep) / 1800, 1), "báo cáo: phần bỏ qua được = đang nghe mà không có chuyển động ±margin")
ok(mr.report({}, {}, "2026-12-16")["cover"] is None, "báo cáo: không có dữ liệu không lỗi")

# ----- dò mạng nhà -----
m.lan_ip = lambda: "192.168.0.10"
m.wsd_probe = lambda wait=3.0: {"192.168.0.50": {"onvif_port": 6688, "name": "TD-IPC", "model": "CP7"},
                                "192.168.0.10": {"onvif_port": 80, "name": "", "model": ""},
                                "192.168.0.7": {"onvif_port": 80, "name": "", "model": ""}}
res, code = m.lan_scan()
ok(code == 200 and [i["host"] for i in res["items"]] == ["192.168.0.7", "192.168.0.50"], "dò mạng: bỏ chính PhoneNVR, xếp theo IP")
ok(res["items"][1]["added"] == "Cam 1" and res["items"][1]["added_id"] == "cam1" and res["items"][0]["added"] == "", "dò mạng: đánh dấu camera đã thêm")
m._scan_lock.acquire()
ok(m.lan_scan()[1] == 409, "dò mạng: không chạy hai lần cùng lúc")
m._scan_lock.release()
# quét sâu: chỉ máy có cổng mở mới được hỏi ONVIF
opened = {("192.168.0.60", 554), ("192.168.0.61", 8000), ("192.168.0.50", 554)}
PORT_OPEN0 = m.port_open
m.port_open = lambda h, p, timeout=0.4: (h, p) in opened
m.onvif_find = lambda host, port=None, fresh=False, **kw: "http://192.168.0.61:8000/onvif/device_service" if host == "192.168.0.61" else None
res, code = m.lan_scan(deep=True)
by = {i["host"]: i for i in res["items"]}
ok(set(by) == {"192.168.0.7", "192.168.0.50", "192.168.0.60", "192.168.0.61"}, "quét sâu: thêm máy mở cổng RTSP/ONVIF")
ok(by["192.168.0.60"]["via"] == "rtsp" and by["192.168.0.60"]["rtsp"] == 554 and by["192.168.0.61"]["onvif_port"] == 8000 and by["192.168.0.50"]["rtsp"] == 554,
   "quét sâu: máy chỉ có RTSP / có ONVIF cổng riêng / bổ sung cổng RTSP cho máy đã thấy")

# ----- thêm camera giống camera có sẵn: mật khẩu trống lấy của camera mẫu -----
lst = m.cams()
ok(m.creds({"copy_from": "cam1"}, m.cred_src({"copy_from": "cam1"}, lst)) == ("admin", "pw"), "camera mẫu: dùng tài khoản/mật khẩu camera mẫu")
ok(m.creds({"copy_from": "cam1", "password": "moi"}, m.cred_src({"copy_from": "cam1"}, lst)) == ("admin", "moi"), "camera mẫu: nhập mật khẩu mới thì dùng mật khẩu mới")
ok(m.creds({"noauth": True, "user": "a", "password": "b"}, m.cams()[0]) == ("", ""), "tắt 'Có tài khoản': link không kèm tài khoản")
ok(m.cred_src({"id": "khong", "copy_from": "cam1"}, lst, None) is None, "sửa camera có id: không lấy mật khẩu camera mẫu")
m.write_yml = m.apply_cam = lambda *a, **k: None; m.nat_sync = m.enc_sync = lambda *a, **k: None
r, code = m.save_cam({"name": "Cam 2", "url": "rtsp://192.168.0.52:554/stream0", "copy_from": "cam1"})
c2 = next(c for c in m.cams() if c["id"] == r.get("id"))
ok(code == 200 and c2["url"] == "rtsp://admin:pw@192.168.0.52:554/stream0", "lưu camera mới theo mẫu: ghép tài khoản camera mẫu")
for _ in range(40):
    if c2["id"] in m.load(m.PTZ_F, {}):
        break
    time.sleep(0.05)
ok(m.load(m.PTZ_F, {}).get(c2["id"], {}).get("why") == "camera không có ONVIF (hoặc không mở cổng ONVIF)", "lưu camera: dò PTZ ở nền và lưu kết quả")
srv.shutdown()

# ----- camera cắt ngang lệnh không đăng nhập và không làm GetSystemDateAndTime (Yoosee cổng 5000) -----
import socketserver
class Picky(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(3); buf = b""
        try:
            while b"</s:Envelope>" not in buf:
                x = self.request.recv(4096)
                if not x:
                    return
                buf += x
        except OSError:
            return
        if b"UsernameToken" not in buf or b"GetSystemDateAndTime" in buf:
            return                                 # đóng kết nối, không trả lời gì (như Yoosee firmware 38.x)
        out = env("<tds:GetDeviceInformationResponse><tds:Model>IPC</tds:Model></tds:GetDeviceInformationResponse>").encode()
        self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/soap+xml\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(out) + out)
pk = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Picky); pk.daemon_threads = True
threading.Thread(target=pk.serve_forever, daemon=True).start()
m.port_open = PORT_OPEN0
PP = pk.server_address[1]; m.ONVIF_PORTS = []; m._onvif_cache.clear()
ok(FIND0("127.0.0.1", PP, fresh=True) is None, "Yoosee: không tài khoản -> không thấy ONVIF")
url = FIND0("127.0.0.1", PP, user="admin", pw="pw")
ok(url == f"http://127.0.0.1:{PP}/onvif/device_service", "Yoosee: 'không có' lúc dò không tài khoản không chặn lần dò có tài khoản -> thấy ONVIF")
ok(FIND0("127.0.0.1", PP) == url, "Yoosee: lần sau (không tài khoản) dùng kết quả đã nhớ")
m._onvif_cache.clear()
ok(FIND0("127.0.0.1", PP, user="admin", pw="pw") == url and m._onvif_cache[f"127.0.0.1:{PP}"][2] is True, "Yoosee: có tài khoản -> thấy ngay, ghi nhớ")
m._onvif_cache[f"127.0.0.1:{PP}"] = (time.time(), None, True)
ok(FIND0("127.0.0.1", PP, user="admin", pw="pw") is None, "'không có' đã thử có tài khoản: nhớ (trong 10 phút)")
m._onvif_cache[f"127.0.0.1:{PP}"] = (time.time() - 601, None, True)
ok(FIND0("127.0.0.1", PP, user="admin", pw="pw") == url, "'không có' quá 10 phút: dò lại (lỗi tạm không chặn 6 giờ)")
# ----- dải cổng ONVIF dò thêm (camera sau NAT hay đặt 33xxx) -----
ok(len(m.port_ranges("33000-34000, 8999")) == 1002 and m.port_ranges("") == [] and m.port_ranges("10-12,11;8") == [10, 11, 12, 8], "đọc dải cổng: '33000-34000, 8999', bỏ trùng")
bad = []
for t in ("abc", "70000", "1-6000", "5-x"):
    try:
        m.port_ranges(t)
    except ValueError as e:
        bad.append(str(e))
ok(len(bad) == 4, "dải cổng sai / quá nhiều cổng: báo lỗi: " + " | ".join(bad))
import socket as _s
dummy = _s.socket(); dummy.bind(("127.0.0.1", 0)); dummy.listen(5)          # cổng mở nhưng không phải ONVIF
DP = dummy.getsockname()[1]
def _drop():
    while True:
        try:
            cn, _ = dummy.accept(); cn.close()
        except OSError:
            return
threading.Thread(target=_drop, daemon=True).start()
m._onvif_cache.clear()
ok(FIND0("127.0.0.1", None, fresh=True, user="admin", pw="pw") is None, "cổng hay gặp không có ONVIF: không thấy")
url2 = FIND0("127.0.0.1", None, fresh=True, user="admin", pw="pw", extra=[DP, PP, 1])
ok(url2 == f"http://127.0.0.1:{PP}/onvif/device_service", "dò thêm dải cổng: bỏ qua cổng mở không phải ONVIF, tìm ra cổng ONVIF")
dummy.close()
m.SET_F = T + "/settings.json"; m.save(m.SET_F, {"onvif_ports": "33000-33010"})
CAP = {}
m.onvif_find = lambda host, port=None, fresh=False, **kw: CAP.update(port=port, **kw) or None
r, code = m.onvif_discover({"host": "cam.remote", "user": "a", "password": "b"})
ok(code == 404 and "dải 33000-33010" in r["error"] and CAP["extra"] == list(range(33000, 33011)), "Tự dò, chưa nhập cổng: dò cả dải trong cài đặt, báo dải đã thử")
CAP.clear(); m.onvif_discover({"host": "cam.remote", "port": 33500, "user": "a", "password": "b"})
ok(CAP["port"] == 33500 and CAP["extra"] is None, "Tự dò, đã nhập cổng: không dò dải")
pk.shutdown()
