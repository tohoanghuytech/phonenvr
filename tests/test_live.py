# Phát hiện người trực tiếp – phía cctv.py: lưu cài đặt camera (live_detect / live_hours), chọn luồng phụ cho livedet.py,
# danh sách gửi livedet, trạng thái trong /api/status (người xem không thấy), đếm ảnh, Telegram cho ảnh có người (giả).
# Dùng: python3 tests/test_live.py src/cctv.py
import sys, os, json, time, tempfile, importlib.util
from datetime import datetime
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.PTZ_F = T + "/ptz_state.json"
m.ENC_F = T + "/enc_state.json"; m.REC = T + "/rec"; m.SNAPS = T + "/snaps"; m.META = T + "/meta"
m.LIVE_WANT_F = T + "/want.json"; m.LIVE_STATE_F = T + "/state.json"; m.LIVE_LOCK = T + "/live.lock"; m.LIVE_ERR = T + "/live.err"
m.ALERT_F = T + "/alerts.json"; m.ALERT_ST_F = T + "/alerts_state.json"; m.TG_INI = T + "/none.ini"; m.TG_API = "https://tg.invalid"
m.log = lambda s: None
m.write_yml = lambda: None; m.apply_cam = lambda c: None; m.nat_sync = lambda **k: None
m.enc_sync = lambda c, dry=False: None; m.ptz_info = lambda c, fresh=False: None
m.HIK.sync = lambda: None
m.mtx = lambda method, path, body=None: {"items": []}
SENT = []
m.tg_send = lambda text, photo=None: SENT.append((text, photo)) or True
fails = 0


def ok(c, msg):
    global fails
    fails += not c
    print(("PASS " if c else "FAIL ") + msg)


# 1. lưu cài đặt
r, code = m.save_cam({"name": "Yoo 2", "url": "rtsp://192.168.0.9:554/onvif1", "url_sub": "rtsp://192.168.0.9:554/onvif2",
                      "mode": "view", "live_detect": True, "live_hours": "22:00 - 06:00"})
ok(code == 200, f"lưu camera có live_detect ({code} {r})")
cid = r.get("id") if isinstance(r, dict) else None
c = next(x for x in m.cams() if x["id"] == cid)
ok(c.get("live_detect") is True and c.get("live_hours") == "22:00-06:00", f"live_detect + khung giờ (bỏ khoảng trắng): {c.get('live_hours')}")
r, code = m.save_cam({"id": cid, "name": "Yoo 2", "url": "rtsp://192.168.0.9:554/onvif1", "url_sub": "rtsp://192.168.0.9:554/onvif2", "live_hours": "25:00-06:00"})
ok(code == 400 and "Khung giờ" in r.get("error", ""), "khung giờ sai: 400")
r, code = m.save_cam({"id": cid, "name": "Yoo 2", "url": "rtsp://192.168.0.9:554/onvif1", "url_sub": "rtsp://192.168.0.9:554/onvif2"})
c = next(x for x in m.cams() if x["id"] == cid)
ok(c.get("live_detect") is True, "sửa camera không gửi live_detect: giữ nguyên")
r, code = m.save_cam({"name": "Cổng", "url": "rtsp://192.168.0.10:554/x"})
cid2 = r["id"]
ok(not m.live_on(next(x for x in m.cams() if x["id"] == cid2)), "camera mới: mặc định tắt")

# 2. luồng phụ + danh sách cho livedet
c = next(x for x in m.cams() if x["id"] == cid)
lp = m.live_paths(c)
ok(m.live_path(c) == (lp.get("sub") or lp.get("main")) and m.live_path(c) == cid + m.ALT, f"chọn luồng phụ: {m.live_path(c)}")
ok(m.live_path({"id": "z", "url": "rtsp://h/x"}) == "z", "không có luồng phụ: dùng luồng chính")
cs = m.cams(); cs[[x["id"] for x in cs].index(cid)]["stream"] = "sub"; json.dump(cs, open(m.CAMS_F, "w"))
ok(m.live_path(next(x for x in m.cams() if x["id"] == cid)) == cid, "ghi luồng phụ (stream=sub): path chính là luồng phụ")
w = m.live_want()
f = json.load(open(m.LIVE_WANT_F))
ok([x["id"] for x in w] == [cid] and f["cams"][0]["hours"] == "22:00-06:00" and f["cams"][0]["gap"] == 10 and time.time() - f["t"] < 5,
   f"want.json: {f}")
ok("url" not in json.dumps(f) and "rtsp" not in json.dumps(f), "want.json không có địa chỉ / mật khẩu camera")
cs = m.cams(); cs[[x["id"] for x in cs].index(cid)]["enabled"] = False; json.dump(cs, open(m.CAMS_F, "w"))
ok(m.live_want() == [], "camera tắt: không theo dõi")
cs = m.cams(); cs[[x["id"] for x in cs].index(cid)]["enabled"] = True; json.dump(cs, open(m.CAMS_F, "w"))

# 3. bật tiến trình: thiếu livedet.py thì thôi; có thì chạy đúng 1 lần
started = []
real_popen = m.subprocess.Popen
m.subprocess.Popen = lambda *a, **k: started.append(a[0])
m.LIVEDET = ["/bin/true", T + "/livedet.py"]
m.ensure_livedet()
ok(started == [], "chưa có livedet.py: không bật")
open(T + "/livedet.py", "w").write("#")
m.ensure_livedet()
ok(len(started) == 1 and started[0][1].endswith("livedet.py"), "có camera bật: chạy livedet.py")
import fcntl
lk = open(m.LIVE_LOCK, "a"); fcntl.flock(lk, fcntl.LOCK_EX)
m.ensure_livedet()
ok(len(started) == 1, "đang chạy (khoá): không bật thêm")
lk.close()
cs = m.cams(); cs[[x["id"] for x in cs].index(cid)]["live_detect"] = False; json.dump(cs, open(m.CAMS_F, "w"))
m.ensure_livedet()
ok(len(started) == 1 and json.load(open(m.LIVE_WANT_F))["cams"] == [], "không camera nào bật: không chạy, want rỗng (livedet tự thoát)")
cs = m.cams(); cs[[x["id"] for x in cs].index(cid)]["live_detect"] = True; json.dump(cs, open(m.CAMS_F, "w"))
m.subprocess.Popen = real_popen

# 4. trạng thái
c = next(x for x in m.cams() if x["id"] == cid)
json.dump({"t": time.time(), "rest": "", "cams": {cid: {"state": "đang theo dõi", "since": 1, "events": 3, "hw": True}}}, open(m.LIVE_STATE_F, "w"))
ok(m.live_status(c)["state"] == "đang theo dõi" and m.live_status(c)["events"] == 3, f"live_status: {m.live_status(c)}")
json.dump({"t": time.time(), "rest": "CPU nóng 66°C", "cams": {}}, open(m.LIVE_STATE_F, "w"))
ok("nghỉ" in m.live_status(c)["state"], "máy nóng: tạm nghỉ")
json.dump({"t": time.time() - 999, "cams": {}}, open(m.LIVE_STATE_F, "w"))
ok(m.live_status(c)["state"] in ("đang khởi động", "ngoài khung giờ"), f"trạng thái cũ: {m.live_status(c)}")
ok(m.live_status(next(x for x in m.cams() if x["id"] == cid2)) is None, "camera không bật: None")
st = m.status()
x = next(x for x in st["cams"] if x["id"] == cid)
ok(x["live_detect"] is True and x["live_hours"] == "22:00-06:00" and x["live"] and x["snap"]["on"] and x["snap"]["live"], "status có live_detect / live / snap.on")
sv = m.status_for({"id": "u", "role": "viewer", "groups": [], "cams": [cid]})
xs = [y for y in sv["cams"] if y["id"] == cid]
ok(not xs or (xs[0]["live_detect"] is False and xs[0]["live"] is None), "người xem: không thấy cài đặt phát hiện")

# 5. đếm ảnh từ index do livedet ghi
day = datetime.now().strftime("%Y-%m-%d")
D = f"{m.SNAPS}/{cid}/{day}"
os.makedirs(D, exist_ok=True)
now = int(time.time())
json.dump([{"t": now - 50, "f": "100000.jpg", "p": 1}], open(D + "/index.json", "w"))
ok(m.snap_public(c)["today"] == 1 and m.snap_public(c)["last"] == now - 50, f"snap_public đếm từ index: {m.snap_public(c)}")

# 6. Telegram cho ảnh có người (mới, đúng cài đặt)
json.dump({"people_on": True, "people_gap": 0}, open(m.ALERT_F, "w"))
m.ALERT_ST = None
m.live_people_check()
ok(SENT == [], "lần đầu bật: không gửi dồn ảnh cũ")
for k, fn in enumerate(("100001.jpg", "100002.jpg")):
    open(f"{D}/{fn}", "wb").write(b"\xff\xd8x")
idx = json.load(open(D + "/index.json")) + [{"t": now - 5, "f": "100001.jpg", "p": 1}, {"t": now - 4, "f": "100002.jpg"}]
json.dump(idx, open(D + "/index.json", "w"))
m.live_people_check()
ok(len(SENT) == 1 and SENT[0][0].startswith("🚶 Có người: Yoo 2") and SENT[0][1].endswith("/100001.jpg"),
   f"ảnh có người mới: gửi 1 tin kèm ảnh, ảnh chuyển động không có 'p' thì không ({[s[0][:20] for s in SENT]})")
m.live_people_check()
ok(len(SENT) == 1, "vòng sau: không gửi lại")
json.dump({"people_on": True, "people_gap": 10}, open(m.ALERT_F, "w"))
json.dump(json.load(open(D + "/index.json")) + [{"t": now - 2, "f": "100002.jpg", "p": 1}], open(D + "/index.json", "w"))
m.live_people_check()
ok(len(SENT) == 1, "trong 10 phút chờ (cùng camera): không gửi")
json.dump({"people_on": True, "people_gap": 0, "people_cams": [cid2]}, open(m.ALERT_F, "w"))
json.dump(json.load(open(D + "/index.json")) + [{"t": now, "f": "100002.jpg", "p": 1}], open(D + "/index.json", "w"))
m.live_people_check()
ok(len(SENT) == 1, "camera không được chọn: không gửi")
json.dump({"people_on": False}, open(m.ALERT_F, "w"))
m.live_people_check()
ok(m.alert_state()["live"] == {}, "tắt thông báo: xoá trạng thái (bật lại không gửi dồn)")
sys.exit(1 if fails else 0)
