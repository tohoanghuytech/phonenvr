"""Camera Hikvision/Ezviz qua SDK (hikd giả tests/fake_hikd.py): bật/tắt/bật lại hikd, PTZ, preset lưu PhoneNVR, dò tự động,
ảnh chuyển động, dọn ảnh, API. python3 tests/test_hik.py src/cctv.py"""
import json, os, sys, socket, tempfile, threading, time, importlib.util, urllib.request, urllib.error
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.PTZ_F = T + "/ptz_state.json"
m.PRESET_F = T + "/ptz_presets.json"; m.PTHUMB = T + "/ptzthumb"; m.SNAPS = T + "/snaps"; m.MTX = T; m.REC = T + "/rec"; m.SD_DIR = T + "/sd"
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"
m.SD_MNT = T + "/sdmnt"; m.SD_DEV = T + "/nodev"; m.MOTION = T + "/motion"
m.HIK_AROOT = T + "/aroot"          # không đụng bản android thật (chạy test trên PhoneNVR)
FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_hikd.py")
FLOG = T + "/fake.log"; os.environ["FAKE_HIKD_LOG"] = FLOG
m.HIK_CMD = [sys.executable, FAKE]; m.HIK_CWD = T
m.HIK_BACK0, m.HIK_BACKMAX = 0.3, 1.2
m.mtx = lambda method, path, body=None: {"items": []}
m.write_yml = lambda: None; m.apply_cam = lambda c, old_id=None: None
m.nat_sync = lambda **k: None; m.enc_sync = lambda c, dry=False: None
m.ALLOWED = [m.ipaddress.ip_network("127.0.0.0/8")]
open(T + "/index.html", "w").write("<!DOCTYPE html><title>x</title>")
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
PW = "Mk@bi mat9"


def flog():
    try:
        return [json.loads(x) for x in open(FLOG)]
    except OSError:
        return []


def ops(op=None, since=0):
    return [x for x in flog()[since:] if "op" in x and (op is None or x["op"] == op)]


def wait(f, t=5.0):
    t0 = time.time()
    while time.time() - t0 < t:
        if f():
            return True
        time.sleep(0.02)
    return False


def lg():
    return open(m.LOG).read() if os.path.exists(m.LOG) else ""


# cổng SDK giả: chỉ cần mở TCP (dò tự động thử kết nối trước khi đăng nhập)
lsock = socket.socket(); lsock.bind(("127.0.0.1", 0)); lsock.listen(16); SDK = lsock.getsockname()[1]
cs = socket.socket(); cs.bind(("127.0.0.1", 0)); CLOSED = cs.getsockname()[1]; cs.close()
C = {"id": "ez", "name": "Ez", "url": "rtsp://admin:Mk%40bi%20mat9@127.0.0.1:554/ch1", "sdk_port": SDK}
ONV = {"r": {"ok": False, "why": "camera không có ONVIF (hoặc không mở cổng ONVIF)"}}
m.onvif_ptz = lambda c, u, p, hp: dict(ONV["r"])

# ---- hikd không cài ----
m.HIK_CMD, m.HIK_DIR = None, T + "/khongco"
u_ok, why = m.hik_usable()
ok(not u_ok and "chưa cài" in why and "/khongco/hikd" in why, "không có hikd: không dùng được, lý do tiếng Việt: " + why)
ok(m.HIK.ensure(C)[0] is False and not m.HIK.alive(), "không có hikd: không bật tiến trình")
cmd = m.hik_cmd()
ok(cmd[0] == "qemu-x86_64" and cmd[-1].endswith("/hikd") and not any("pw" in x or "@" in x for x in cmd), "lệnh qemu chuẩn, không có mật khẩu: " + " ".join(cmd))
m.HIK_CMD = [sys.executable, FAKE]

# ---- dò tự động ----
ONV["r"] = {"ok": True, "pan_tilt": True, "zoom": True, "home": True, "max_presets": 8, "_url": "http://x/ptz", "_prof": "P", "_u": "a", "_pw": "b"}
i = m.ptz_info(dict(C, id="onv"), fresh=True)
ok(i["ok"] and i["proto"] == "onvif" and not m.HIK.alive(), "auto: có ONVIF PTZ -> onvif, không bật hikd")
ONV["r"] = {"ok": False, "why": "camera không có ONVIF (hoặc không mở cổng ONVIF)"}
i = m.ptz_info(dict(C, id="nop", sdk_port=CLOSED), fresh=True)
ok(not i["ok"] and "ONVIF" in i["why"] and not m.HIK.alive(), "auto: không ONVIF, cổng SDK đóng -> không có PTZ, không bật hikd: " + i["why"])
i = m.ptz_info(C, fresh=True)
ok(i["ok"] and i["proto"] == "hik" and i["pan_tilt"] and not i["zoom"] and not i["home"] and i["max_presets"] == 16, "auto: không ONVIF, cổng SDK mở, đăng nhập được -> proto hik")
ok(m.HIK.alive() and m.HIK.devs["ez"]["ok"], "hikd được bật và camera đã đăng nhập")
lo = ops("login")
ok(lo and lo[-1]["pw"] == PW and lo[-1]["user"] == "admin" and lo[-1]["host"] == "127.0.0.1" and lo[-1]["port"] == SDK and lo[-1]["dev"] == "ez",
   "đăng nhập: mật khẩu đã giải mã đi qua stdin, đúng host/cổng SDK")
argv = flog()[0]["argv"]
ok(not any("bi mat" in a or "Mk" in a for a in argv) and flog()[0]["cwd"] == T, "tham số dòng lệnh hikd không có mật khẩu, cwd đúng")
st = json.load(open(m.PTZ_F))["ez"]
ok(st["proto"] == "hik" and "bi mat" not in json.dumps(st) and st["sig"].endswith(f"|auto|{SDK}"), "kết quả dò lưu (proto hik, chữ ký gồm cổng SDK), không mật khẩu")
ok(m.hik_needed(C) and not m.hik_needed(dict(C, id="nop", sdk_port=CLOSED)), "camera tự dò ra hik thì cần hikd; camera không SDK thì không")
pub = m.ptz_public(C)
ok(pub["ok"] and pub["proto"] == "hik" and pub["presets"] == [] and not any(k.startswith("_") for k in pub), "ptz_public hik: chưa có preset, không lộ trường nội bộ")
i = m.ptz_info(dict(C, id="bad", url="rtsp://admin:sai@127.0.0.1/x", ptz_proto="hik"), fresh=True)
ok(not i["ok"] and "sai tên đăng nhập" in i["why"] and "mã SDK 1" in i["why"], "proto hik, sai mật khẩu: báo lỗi SDK tiếng Việt: " + i["why"])
ok(not m.HIK.ensure(dict(C, id="bad", url="rtsp://admin:sai@127.0.0.1/x"))[0] and len(ops("login")) == len([x for x in ops("login")]),
   "sai mật khẩu: không đăng nhập lại liên tục")
n0 = len(ops("login")); m.HIK.ensure(dict(C, id="bad", url="rtsp://admin:sai@127.0.0.1/x"))
ok(len(ops("login")) == n0, "sai mật khẩu: chờ lâu rồi mới thử lại (camera hay khoá tài khoản)")
i = m.ptz_info(dict(C, id="off1", ptz_proto="off"), fresh=True)
ok(not i["ok"] and "tắt" in i["why"], "ptz_proto off: không điều khiển")
i = m.ptz_info(dict(C, id="hk2", ptz_proto="hik", sdk_port=CLOSED), fresh=True)
ok(not i["ok"] and str(CLOSED) in i["why"], "proto hik, cổng đóng: báo cổng SDK")

# ---- PTZ ----
GR = []
def _grab(c, out):
    GR.append(out); os.makedirs(os.path.dirname(out), exist_ok=True); open(out, "wb").write(b"j" * 600); return True
m.grab_frame = _grab; m.ptz_wait_still = lambda i, **k: None
GM = {"ok": False, "calls": []}             # khung luồng chính: mặc định "không lấy được" -> ảnh SDK như cũ
def _gmain(c, out, qv=2):
    GM["calls"].append(qv)
    if GM["ok"]:
        open(out, "wb").write(b"\xff\xd8main" * 300)
    return GM["ok"]
m.grab_main = _gmain


def idle():
    return wait(lambda: not any(k[0] == "ez" for k in m._grab_busy))


def last(op):
    x = ops(op)
    return x[-1] if x else {}


r, code = m.ptz_cmd(C, {"act": "move", "x": 0.5, "y": 0})
p = last("ptz")
ok(code == 200 and p["cmd"] == "right" and p["stop"] == 0 and p["speed"] == 4, "move phải 0.5 -> right, tốc độ 4: " + str(p))
m.ptz_cmd(C, {"act": "move", "x": -1, "y": 1}); p = last("ptz")
ok(p["cmd"] == "upleft" and p["speed"] == 7, "move (-1, 1) -> upleft, tốc độ 7")
m.ptz_cmd(C, {"act": "move", "x": 1, "y": -0.2}); p = last("ptz")
ok(p["cmd"] == "right", "trục nhỏ dưới 0.3 lần trục lớn: bỏ (right)")
m.ptz_cmd(C, {"act": "move", "x": 0.3, "y": -0.25}); p = last("ptz")
ok(p["cmd"] == "downright" and p["speed"] == 3, "chéo xuống phải, chậm (0.3) -> tốc độ 3: " + str(p))
m.ptz_cmd(C, {"act": "move", "x": 0, "y": 0.25}); p = last("ptz")
ok(p["cmd"] == "up" and p["speed"] == 3, "nút Lên ở tốc độ Chậm (0.25) vẫn quay")
m.ptz_cmd(C, {"act": "move", "z": -0.5}); p = last("ptz")
ok(p["cmd"] == "zoomout" and p["speed"] == 4, "zoom: zoomout")
m.ptz_cmd(C, {"act": "move", "x": 0, "y": -1})
r, code = m.ptz_cmd(C, {"act": "stop"}); p = last("ptz")
ok(code == 200 and p["cmd"] == "down" and p["stop"] == 1 and p["speed"] == 7, "stop: gửi stop cho đúng lệnh đang chạy")
r, code = m.ptz_cmd(C, {"act": "stop"}); p = last("ptz")
ok(code == 200 and p["stop"] == 1, "stop lần nữa (không có lệnh đang chạy): vẫn gửi stop")
ok("PTZ ez: move x=0.50 y=0.00 z=0.00 (right 4) -> ok (" in lg() and "PTZ ez: stop (down) -> ok (" in lg(), "ghi log lệnh quay/dừng giống ONVIF")
ok(m.ptz_cmd(C, {"act": "home"})[1] == 400 and m.ptz_cmd(C, {"act": "dance"})[1] == 400, "home / lệnh lạ: 400")
ok(m.ptz_status(m.ptz_info(C)) is None, "ptz_status với hik: None (không đọc được vị trí)")

# ---- preset lưu trên PhoneNVR ----
r, code = m.ptz_cmd(C, {"act": "set", "name": "  Cổng   chính "}); idle()
p = last("preset")
ok(code == 200 and p["act"] == "set" and p["n"] == 1 and [x["name"] for x in r["presets"]] == ["Cổng chính"], "set: số trống nhỏ nhất (1), tên gọn")
ok(m.load(m.PRESET_F, {})["ez"]["hik"] == [{"token": "1", "name": "Cổng chính"}], "danh sách preset lưu ở ptz_presets.json mục hik")
ok(GR and GR[-1] == m.preset_thumb_path("ez", "1"), "set: chụp ảnh vị trí ngay")
r, code = m.ptz_cmd(C, {"act": "set", "name": "Sân"}); idle()
ok(last("preset")["n"] == 2 and len(r["presets"]) == 2, "set lần 2: số 2")
ok(m.ptz_cmd(C, {"act": "set", "name": " "})[1] == 400, "set không tên: 400")
r, code = m.ptz_cmd(C, {"act": "remove", "token": "1"})
p = last("preset")
ok(code == 200 and p == {**p, "act": "clear", "n": 1} and [x["token"] for x in r["presets"]] == ["2"] and not os.path.exists(m.preset_thumb_path("ez", "1")),
   "remove: clear trên camera, bỏ khỏi danh sách, xoá ảnh")
r, code = m.ptz_cmd(C, {"act": "set", "name": "Cửa"}); idle()
ok(last("preset")["n"] == 1 and sorted(x["token"] for x in r["presets"]) == ["1", "2"], "set sau khi xoá: dùng lại số trống nhỏ nhất (1)")
r, code = m.ptz_cmd(C, {"act": "rename", "token": "2", "name": " Sân  sau "})
ok(code == 200 and next(x for x in r["presets"] if x["token"] == "2")["name"] == "Sân sau" and
   next(x for x in m.hik_presets("ez") if x["token"] == "2")["name"] == "Sân sau", "rename: đổi tên trong danh sách trên PhoneNVR")
ok(m.ptz_cmd(C, {"act": "rename", "token": "9", "name": "x"})[1] == 404, "rename vị trí không có: 404")
n0 = len(ops("preset"))
r, code = m.ptz_cmd(C, {"act": "goto", "token": "2"})
ok(code == 200 and last("preset")["act"] == "goto" and last("preset")["n"] == 2, "goto: preset goto đúng số")
ok(m.ptz_cmd(C, {"act": "goto", "token": "9"})[1] == 404 and m.ptz_cmd(C, {"act": "remove", "token": "abc"})[1] == 404, "goto/remove vị trí không có: 404")
# snapall: không đọc được vị trí -> preset tạm số cao nhất, quay về rồi xoá
import shutil
shutil.rmtree(m.PTHUMB); GR.clear(); n0 = len(ops("preset"))
r, code = m.ptz_cmd(C, {"act": "snapall"})
ok(code == 200 and all(x.get("busy") for x in r["presets"]), "snapall: trả ngay, các vị trí chờ chụp")
ok(idle() and wait(lambda: "ez" not in m._hik_tmp), "snapall: chạy nền xong")
seq = [(x["act"], x["n"]) for x in ops("preset", 0)][-6:]
want = [("set", 16), ("goto", 1), ("goto", 2), ("goto", 16), ("clear", 16)]
ok(seq[-5:] == want or seq[-5:] == [("set", 16), ("goto", 2), ("goto", 1), ("goto", 16), ("clear", 16)],
   "snapall: lưu preset tạm 16, quay từng vị trí, quay về 16, xoá 16: " + str(seq[-5:]))
ok(len(GR) == 2 and [x["token"] for x in m.hik_presets("ez")] and "16" not in [x["token"] for x in m.hik_presets("ez")], "snapall: chụp 2 vị trí, preset tạm không vào danh sách")

# ---- timeout ----
t0 = time.time()
r = m.HIK.req("ptz", dev="slow", cmd="up", stop=0, speed=1, timeout=0.3)
ok(not r["ok"] and r["err"] == m.HIK_E_TIMEOUT and 0.25 < time.time() - t0 < 2 and "không trả lời" in r["msg"], "hikd không trả lời: hết giờ chờ, báo lỗi")
ok(m.HIK.req("ping")["ok"], "sau timeout: lệnh khác vẫn chạy")
ok(m.HIK_TIMEOUT["login"] == 15 and m.HIK_TIMEOUT["snap"] == 15 and m.HIK_TIMEOUT_DEF == 6, "thời gian chờ: login/snap 15s, còn lại 6s")

# ---- save_cam: kiểm tra trường mới ----
m.save(m.CAMS_F, [])
r, code = m.save_cam({"name": "Ez Hai", "url": "rtsp://127.0.0.1:554/ch1", "user": "admin", "password": PW, "sdk_port": SDK, "ptz_proto": "auto",
                      "snap_motion": True, "snap_gap": 3})
c0 = m.cams()[0]
ok(code == 200 and c0["snap_motion"] is True and c0["snap_gap"] == 3 and c0["sdk_port"] == SDK and "ptz_proto" not in c0, "save_cam: lưu snap_motion/snap_gap/sdk_port, auto không ghi")
CID = c0["id"]
for bad, word in (({"ptz_proto": "xyz"}, "điều khiển quay"), ({"sdk_port": 70000}, "SDK"), ({"sdk_port": "abc"}, "SDK"), ({"sdk_port": 0}, "SDK"),
                  ({"snap_gap": 2}, "3 đến 300"), ({"snap_gap": 301}, "3 đến 300"), ({"snap_gap": "x"}, "3 đến 300")):
    r, code = m.save_cam({"id": CID, "name": "Ez"} | bad)
    ok(code == 400 and word in r["error"], f"save_cam từ chối {bad}: {r.get('error')}")
r, code = m.save_cam({"id": CID, "name": "Ez", "ptz_proto": "hik", "sdk_port": ""})
c1 = m.cams()[0]
ok(code == 200 and c1["ptz_proto"] == "hik" and "sdk_port" not in c1 and c1["snap_gap"] == 3 and c1["snap_motion"], "save_cam: ptz_proto hik, cổng trống = mặc định, giữ trường cũ")
ok(m.sdk_port_of(c1) == 8000 and m.snap_gap_of({}) == 10, "mặc định: cổng 8000, cách 10 giây")
m.save_cam({"id": CID, "name": "Ez", "ptz_proto": "auto", "sdk_port": SDK})
C2 = m.cams()[0]

# ---- sync: đăng nhập, arm; chết -> bật lại, đăng nhập lại, arm lại ----
wait(lambda: m.HIK.devs.get(CID, {}).get("armed"))      # luồng nền sau save_cam cũng sync
m.HIK.sync()
ok("ez" in m.HIK.devs, "camera vừa dò tự động (giữ 60 giây): sync chưa đăng xuất")
m.HIK.hold.clear(); m.HIK.sync()
ok(m.HIK.devs[CID]["ok"] and m.HIK.devs[CID]["armed"] and last("arm").get("dev") == CID, "sync: camera snap_motion được đăng nhập và arm")
ok("ez" not in m.HIK.devs, "sync: camera không còn trong cấu hình bị đăng xuất")
ok(any(x.get("dev") == "ez" for x in ops("logout")), "(đã gửi logout cho camera cũ)")
nlog, narg = len(ops("login")), sum(1 for x in flog() if "argv" in x)
pid = m.HIK.proc.pid
m.HIK.proc.kill()
ok(wait(lambda: not m.HIK.alive() and "hikd: chết" in lg()), "hikd chết: phát hiện, ghi log")
ok("bật lại sau 0.3 giây" in lg(), "chờ 5s (ở test 0.3s) trước khi bật lại")
m.HIK.sync()
ok(not m.HIK.alive(), "trong lúc chờ: không bật lại ngay")
pubs = m.HIK.public(C2)
ok(pubs and not pubs["ok"] and "bật lại" in pubs["why"], "status sdk: đang chờ bật lại: " + str(pubs))
time.sleep(0.35); m.HIK.sync()
ok(m.HIK.alive() and m.HIK.proc.pid != pid and sum(1 for x in flog() if "argv" in x) == narg + 1, "hết thời gian chờ: bật lại hikd")
ok(len(ops("login")) == nlog + 1 and m.HIK.devs[CID]["ok"] and m.HIK.devs[CID]["armed"], "bật lại: đăng nhập lại + arm lại camera")
m.HIK.req("_exit")
ok(wait(lambda: not m.HIK.alive()) and wait(lambda: "bật lại sau 0.6 giây" in lg()), "chết lần 2 liền: chờ gấp đôi (0.6s)")
time.sleep(0.65); m.HIK.sync()
ok(m.HIK.alive() and m.HIK.devs[CID]["ok"], "bật lại lần 2")
# đổi link -> đăng xuất + đăng nhập lại
n0 = len(ops("login"))
m.HIK.sync([dict(C2, url="rtsp://admin:Khac123@127.0.0.1:554/ch1")])
ok(len(ops("login")) == n0 + 1 and ops("login")[-1]["pw"] == "Khac123" and last("logout").get("dev") == CID, "đổi mật khẩu/link: logout rồi login lại")
m.HIK.sync()

# ---- ảnh chuyển động ----
DAY = datetime.now().strftime("%Y-%m-%d")
m.HIK.req("_emit", ev={"ev": "motion", "dev": CID, "t": int(time.time())})
D = os.path.join(m.SNAPS, CID, DAY)
ok(wait(lambda: os.path.exists(D + "/index.json")), "tin chuyển động: chụp ảnh")
idx = json.load(open(D + "/index.json"))
ok(len(idx) == 1 and m.SNAP_F_RE.match(idx[0]["f"]) and os.path.getsize(os.path.join(D, idx[0]["f"])) > 100 and abs(idx[0]["t"] - time.time()) < 5,
   "ảnh lưu <id>/<ngày>/<HHMMSS>.jpg + index.json: " + str(idx))
ok(not [f for f in os.listdir(D) if f.startswith(".tmp")], "không còn file tạm")
ok(last("snap")["out"].startswith(D + "/"), "snap gửi đường dẫn trong thư mục ảnh")
ok(m.snap_motion_ev(C2) is False, "trong snap_gap: không chụp thêm")
m._snap_st[CID]["last"] -= 3.1
ok(m.snap_motion_ev(C2) is True and wait(lambda: len(json.load(open(D + "/index.json"))) == 2), "qua snap_gap: chụp tiếp")
wait(lambda: not m._snap_st[CID].get("busy"))
fixed = time.time() + 1
m.snap_take(C2, fixed); m.snap_take(C2, fixed)
hh = datetime.fromtimestamp(fixed).strftime("%H%M%S")
ok(os.path.exists(os.path.join(D, hh + ".jpg")) and os.path.exists(os.path.join(D, hh + "_1.jpg")), "trùng giây: thêm hậu tố _1")
s = m.snap_public(C2)
ok(s["on"] and s["today"] == 4 and s["last"] == int(fixed), "snap_public: on, số ảnh hôm nay, lúc ảnh cuối: " + str(s))
m.SNAP_DAY_MAX = 4; m._snap_st[CID]["last"] = 0
ok(m.snap_motion_ev(C2) is False and "đã đủ 4 ảnh hôm nay" in lg(), "đủ ảnh/ngày: ngừng chụp, ghi log 1 lần")
m.SNAP_DAY_MAX = 3000
ok(not [x for x in lg().splitlines() if f"ảnh chuyển động {CID}: " in x and "đã đủ" not in x], "không log từng ảnh (chỉ log gộp khi hết đợt)")
m.snap_flush(force=True)
ok(any(f"ảnh chuyển động {CID}: " in x and " ảnh " in x and "–" in x for x in lg().splitlines()), "log gộp mỗi đợt: 'ảnh chuyển động <id>: N ảnh HH:MM–HH:MM'")
# camera không bật snap_motion: tin chuyển động bị bỏ qua
n0 = len(ops("snap"))
m.HIK.conf["zz"] = {"id": "zz", "url": "rtsp://x"}
m.HIK._event({"ev": "motion", "dev": "zz", "t": 1})
time.sleep(0.1)
ok(len(ops("snap")) == n0, "camera không bật chụp: bỏ qua tin chuyển động")
m.HIK._event({"ev": "offline", "dev": CID})
ok(f"SDK {CID}: camera mất kết nối" in lg() and not m.HIK.public(C2)["ok"], "tin offline: ghi log, status sdk ok=false")
m.HIK._event({"ev": "online", "dev": CID})
ok(f"SDK {CID}: camera có lại kết nối" in lg() and m.HIK.public(C2)["ok"], "tin online")

# ---- dọn ảnh ----
def mkday(cid, day, size):
    d = os.path.join(m.SNAPS, cid, day); os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "120000.jpg"), "wb") as f:
        f.truncate(size)
today = datetime.now().date()
dd = lambda k: (today - timedelta(days=k)).isoformat()
mkday("ez", dd(10), 1000); mkday("ez", dd(6), 1000); mkday("ab", dd(3), 1000)
m.save(m.SET_F, {"snap_days": 7, "snap_max_mb": 2048})
gone = m.snap_clean()
ok(gone == [("ez", dd(10))] and os.path.isdir(os.path.join(m.SNAPS, "ez", dd(6))), "dọn: xoá ngày cũ hơn snap_days, giữ 7 ngày gần nhất")
mkday("ez", dd(2), 60 << 20); mkday("ab", dd(1), 60 << 20)
m.save(m.SET_F, {"snap_days": 7, "snap_max_mb": 100})
gone = m.snap_clean()
ok(gone == [("ez", dd(6)), ("ab", dd(3)), ("ez", dd(2))] and os.path.isdir(os.path.join(m.SNAPS, "ab", dd(1))) and os.path.isdir(D),
   "dọn theo dung lượng: xoá ngày cũ nhất trước tới khi dưới mức, không xoá hôm nay: " + str(gone))
ok("dọn ảnh chuyển động: xoá" in lg(), "ghi log dọn ảnh")
m.save(m.SET_F, {})

# ---- API qua HTTP ----
m.store_password("adminpass1")
m.save(m.CAMS_F, [dict(C2, groups=["VL"]), {"id": "b1", "name": "B", "url": "rtsp://y", "groups": ["Nhà"]}])
mkday("b1", DAY, 1000)
m.save_user({"name": "Na", "username": "na", "groups": ["VL"]})
db = m.users_db(); u = db["users"][0]; u["salt"], u["hash"] = "s", "h"; m.save(m.USERS_F, db)
VIEW = m.make_utoken(db, u)
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()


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
            return x.status, (json.loads(b) if "json" in (x.headers.get("Content-Type") or "") else b), ck, x.headers
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b), "", e.headers
        except ValueError:
            return e.code, b, "", e.headers


ADM = req("/api/login", {"password": "adminpass1"})[2]
st, j, _, _ = req(f"/api/snaps?cam={CID}", cookie=ADM)
ok(st == 200 and j["days"][0] == {"day": DAY, "n": 4}, "GET /api/snaps: các ngày + số ảnh: " + str(j))
st, j, _, _ = req(f"/api/snaps?cam={CID}&day={DAY}", cookie=ADM)
its = j["items"]
ok(st == 200 and len(its) == 4 and its[0]["t"] >= its[-1]["t"] and its[0]["url"].startswith(f"/snap/{CID}/{DAY}/") and its[0]["url"].endswith(".jpg"),
   "GET /api/snaps?day=: ảnh mới nhất trước, có url")
st, b, _, hd = req(its[0]["url"], cookie=ADM)
ok(st == 200 and b[:2] == b"\xff\xd8" and hd["Content-Type"] == "image/jpeg" and "max-age" in hd["Cache-Control"] and "private" in hd["Cache-Control"], "GET /snap/...jpg: ảnh, cache riêng tư")
ok(req(f"/snap/{CID}/{DAY}/999999.jpg", cookie=ADM)[0] == 404, "ảnh không có: 404")
for bad in (f"/snap/{CID}/{DAY}/..%2Findex.json", f"/snap/{CID}/{DAY}/index.json", f"/snap/{CID}/../{DAY}/120000.jpg", f"/snap/{CID.upper()}/{DAY}/120000.jpg",
            f"/snap/{CID}/2026-1-1/120000.jpg", f"/snap/{CID}/{DAY}/12000.jpg", f"/snap/{CID}/{DAY}/.tmp-120000.jpg"):
    ok(req(bad, cookie=ADM)[0] == 404, "đường dẫn xấu -> 404: " + bad)
ok(req(f"/api/snaps?cam=../etc", cookie=ADM)[1] == {"days": []} and req(f"/api/snaps?cam={CID}&day=../../x", cookie=ADM)[1] == {"items": []}, "tham số xấu: rỗng")
ok(req(its[0]["url"])[0] == 401 and req(f"/api/snaps?cam={CID}")[0] == 401, "chưa đăng nhập: 401")
ok(req(f"/api/snaps?cam={CID}", cookie=VIEW)[0] == 200 and req(its[0]["url"], cookie=VIEW)[0] == 200, "người xem được phép camera: xem được ngày + ảnh")
ok(req("/api/snaps?cam=b1", cookie=VIEW)[0] == 403 and req(f"/snap/b1/{DAY}/120000.jpg", cookie=VIEW)[0] == 403, "người xem không được phép camera: 403")
ok(req(f"/snap/b1/{DAY}/120000.jpg", cookie=ADM)[0] == 200, "(quản trị xem được ảnh camera b1)")
ok(req(f"/snap/{CID}/../b1/{DAY}/120000.jpg", cookie=VIEW)[0] in (403, 404), "người xem đi lạc thư mục: chặn")
ok(req("/api/snaps/delete", {"cam": CID, "day": DAY}, VIEW)[0] == 403, "người xem không xoá được")
ok(req("/api/snaps/delete", {"cam": "../x", "day": DAY}, ADM)[0] == 400 and req("/api/snaps/delete", {"cam": CID, "day": "2000-01-01"}, ADM)[0] == 404, "xoá: tham số sai 400, không có 404")
st, j, _, _ = req("/api/snaps/delete", {"cam": "b1", "day": DAY}, ADM)
ok(st == 200 and not os.path.exists(os.path.join(m.SNAPS, "b1", DAY)) and "xoá ảnh chuyển động b1 ngày" in lg(), "quản trị xoá cả ngày ảnh")
# cài đặt chung
st, j, _, _ = req("/api/settings", {"snap_days": 14, "snap_max_mb": 4096}, ADM)
ok(st == 200 and j["snap_days"] == 14 and j["snap_max_mb"] == 4096, "cài đặt: lưu snap_days/snap_max_mb")
ok(req("/api/settings", {"snap_days": 61}, ADM)[0] == 400 and req("/api/settings", {"snap_max_mb": 50}, ADM)[0] == 400 and req("/api/settings", {"snap_days": "x"}, ADM)[0] == 400,
   "cài đặt: ngoài khoảng -> 400")
ok(m.DEFAULT_SET["snap_days"] == 7 and m.DEFAULT_SET["snap_max_mb"] == 2048, "mặc định snap_days 7, snap_max_mb 2048")
# /api/status
m.sd_present = lambda: False; m.sd_mounted = lambda: False
st, j, _, _ = req("/api/status", cookie=ADM)
ce = next(x for x in j["cams"] if x["id"] == CID); cb = next(x for x in j["cams"] if x["id"] == "b1")
ok(st == 200 and ce["snap"]["on"] and ce["snap"]["today"] == 4 and ce["sdk"]["ok"] and ce["sdk"]["why"] == "" and ce["snap_gap"] == 3 and ce["sdk_port"] == SDK
   and ce["ptz_proto"] == "auto" and ce["snap_motion"], "status (quản trị): snap, sdk, cấu hình SDK: " + str({k: ce[k] for k in ("snap", "sdk")}))
ok(cb["sdk"] is None and cb["snap"] == {"on": False, "last": None, "today": 0}, "camera không dùng SDK: sdk=null")
st, j, _, _ = req("/api/status", cookie=VIEW)
ok([x["id"] for x in j["cams"]] == [CID] and j["cams"][0]["snap"]["on"] and j["cams"][0]["sdk"] is None and j["cams"][0]["sdk_port"] == 0, "status (người xem): có snap, không có cấu hình SDK")

# ---- tắt hikd khi không còn camera cần ----
m.save(m.CAMS_F, [{"id": "b1", "name": "B", "url": "rtsp://y"}])
m.HIK.hold.clear(); m.HIK.sync()
ok(not m.HIK.alive() and "hikd: tắt (không còn camera nào dùng SDK)" in lg(), "không còn camera cần SDK: tắt hikd")
ok(m.HIK.public({"id": "b1", "url": "rtsp://y"}) is None, "sau khi tắt: camera thường không có sdk")

# ---- mật khẩu không lọt ra log ----
L = lg()
ok("bi mat" not in L and "Mk%40" not in L and "Khac123" not in L and "adminpass1" not in L, "log không chứa mật khẩu camera")
ok("hikd: bật (pid" in L and "SDK ez: đăng nhập ok (CS-C6N, fw V5.3.2" in L and "nhận báo chuyển động" in L, "log tiếng Việt: hikd bật, đăng nhập ok, arm")

# ---- hikd thật chậm "ready" (25–45 giây): lệnh chờ, không bị coi là treo ----
m.HIK.stop("thử ready chậm"); m.HIK.next_start = 0
os.environ["FAKE_READY_DELAY"] = "1.5"
ok(m.HIK.start()[0], "bật hikd ready chậm")
t0 = time.time(); r = m.HIK.req("ping")
ok(r.get("ok") and time.time() - t0 >= 1.2 and m.HIK.tmo == 0, "lệnh gửi lúc đang khởi động: chờ ready rồi chạy, không tính là không trả lời")
m.HIK.stop("thử"); m.HIK.next_start = 0
os.environ["FAKE_READY_DELAY"] = "3"; m.HIK_READY_WAIT = 0.5
m.HIK.start(); p0 = m.HIK.proc
rs = [m.HIK.req("ping") for _ in range(4)]
ok(all(not x["ok"] and "đang khởi động" in x["msg"] for x in rs) and m.HIK.proc is p0 and p0.poll() is None, "chưa ready quá lâu: báo đang khởi động, không giết hikd")
m.HIK.stop("thử"); os.environ.pop("FAKE_READY_DELAY"); m.HIK_READY_WAIT = 90

# ---- camera không có preset qua SDK (Ezviz C6N trả lỗi 11) ----
NP = dict(C, id="np", url="rtsp://nopreset:x@127.0.0.1:554/ch1", ptz_proto="hik")
i = m.ptz_info(NP, fresh=True)
ok(i.get("ok") and i.get("max_presets") == 16, "camera np: dò ra hik")
r, code = m.ptz_cmd(NP, {"act": "set", "name": "Cửa"})
ok(code == 400 and "không cho lưu vị trí" in r["error"] and r["presets"] == [], "preset set lỗi 11: báo không hỗ trợ")
ok(m.ptz_info(NP).get("max_presets") == 0 and m.ptz_public(NP)["max_presets"] == 0, "nhớ max_presets=0 (giao diện ẩn nút lưu vị trí)")
ok((m.ptz_stored(NP) or {}).get("max_presets") == 0, "lưu vào ptz_state (qua khởi động lại)")
n0 = len(ops("preset")); r, code = m.ptz_cmd(NP, {"act": "set", "name": "Cửa"})
ok(code == 400 and len(ops("preset")) == n0, "lần sau: không gửi lệnh set nữa")
ok("không cho lưu vị trí qua SDK (mã 11)" in lg(), "log: camera không cho lưu vị trí")

# ---- chất lượng ảnh (snap_q): mặc định cao nhất, gửi tới hikd ----
ok(m.snap_q_of({}) == 0 and m.snap_q_of({"snap_q": 2}) == 2 and m.snap_q_of({"snap_q": 5}) == 0 and m.snap_q_of({"snap_q": True}) == 0, "snap_q_of: mặc định 0, kẹp giá trị lạ")
m.save(m.CAMS_F, [dict(C)])
r, code = m.save_cam({"id": "ez", "name": "Ez", "url": "rtsp://127.0.0.1:554/ch1", "snap_q": 1})
ok(code == 200 and m.cams()[0]["snap_q"] == 1, "save_cam: lưu snap_q")
r, code = m.save_cam({"id": "ez", "name": "Ez", "url": "rtsp://127.0.0.1:554/ch1", "snap_q": 7})
ok(code == 400 and "Chất lượng ảnh" in r["error"], "save_cam: snap_q sai -> 400")
CQ = dict(C, id="ez", snap_motion=True, snap_q=1, snap_gap=3)
m.HIK.next_start = 0; m.HIK.ensure(CQ)
GM["calls"].clear(); n0 = len(ops("snap")); m.snap_take(CQ, time.time())
sq = ops("snap")[n0:]
ok(GM["calls"] == [5] and sq and sq[-1].get("q") == 1, "q=1: thử khung luồng chính (-q:v 5), lỗi thì ảnh SDK (q=1)")
GM["ok"] = True; GM["calls"].clear(); n0 = len(ops("snap"))
t = time.time() + 2; m.snap_take(dict(CQ, snap_q=0), t)
D0 = os.path.join(m.SNAPS, "ez", datetime.fromtimestamp(t).strftime("%Y-%m-%d"))
fn = datetime.fromtimestamp(t).strftime("%H%M%S")
ok(GM["calls"] == [2] and len(ops("snap")) == n0 and open(os.path.join(D0, fn + ".jpg"), "rb").read(6) == b"\xff\xd8main",
   "q=0: ảnh là khung luồng chính (-q:v 2), không gọi SDK, tên file theo lúc báo động")
GM["calls"].clear(); m.snap_take(dict(CQ, snap_q=2), time.time() + 4)
ok(GM["calls"] == [] and len(ops("snap")) == n0 + 1, "q=2 (thường): chỉ ảnh SDK")
GM["ok"] = False
m.HIK.stop("thử")
srv.shutdown()
