# Vùng nhận diện (trường "zones" của camera): kiểm hợp lệ, lưu qua API sửa camera và API riêng, trả trong trạng thái
# (không lộ mật khẩu), ảnh nền màn vẽ vùng.
# Dùng: python3 tests/test_zones.py src/cctv.py
import sys, os, json, tempfile, importlib.util, subprocess
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.PTZ_F = T + "/ptz_state.json"
m.ENC_F = T + "/enc_state.json"; m.REC = T + "/rec"
m.log = lambda s: None
m.write_yml = lambda: None; m.apply_cam = lambda c: None; m.nat_sync = lambda **k: None
m.enc_sync = lambda c, dry=False: None; m.ptz_info = lambda c, fresh=False: None
m.HIK.sync = lambda: None
fails = 0


def ok(c, msg):
    global fails
    fails += not c
    print(("PASS " if c else "FAIL ") + msg)


def bad(v):
    try:
        m.clean_zones(v)
        return ""
    except ValueError as e:
        return str(e)


SQ = [[0, 0.5], [1, 0.5], [1, 1], [0, 1]]
# 1. kiểm hợp lệ
ok(m.clean_zones(None) == [] and m.clean_zones([]) == [] and m.clean_zones("") == [], "không có / rỗng = cả khung")
ok(m.clean_zones([SQ]) == [[[0.0, 0.5], [1.0, 0.5], [1.0, 1.0], [0.0, 1.0]]], "vùng hợp lệ giữ nguyên")
ok(m.clean_zones([[[0.123456, 0.2], [0.9, 0.2], [0.5, 0.9]]])[0][0] == [0.1235, 0.2], "làm tròn 4 chữ số")
ok("3 đến 20" in bad([[[0, 0], [1, 1]]]), "2 điểm: từ chối")
ok("3 đến 20" in bad([[[i / 30, (i % 2) / 2] for i in range(21)]]), "21 điểm: từ chối")
ok(m.clean_zones([[[i / 20, 0.5 + 0.4 * ((-1) ** i) * (i % 3 + 1) / 3] for i in range(20)]]) != [], "20 điểm: nhận")
ok("trong khung" in bad([[[0, 0], [1.2, 0], [1, 1]]]) and "trong khung" in bad([[[-0.1, 0], [1, 0], [1, 1]]]), "toạ độ ngoài 0–1: từ chối")
ok(bad([[[0, 0], [float("nan"), 0], [1, 1]]]) != "" and bad([[[0, 0], [float("inf"), 0], [1, 1]]]) != "", "NaN / vô cực: từ chối")
ok("không hợp lệ" in bad([[[0, 0], ["0.5", 0], [1, 1]]]) and "không hợp lệ" in bad([[[0, 0], [True, 0], [1, 1]]]), "toạ độ chuỗi / bool: từ chối")
ok("không hợp lệ" in bad([[[0, 0, 0], [1, 0], [1, 1]]]) and "không hợp lệ" in bad({"a": 1}) and bad("abc") != "", "điểm 3 số / kiểu sai: từ chối")
ok("Tối đa" in bad([SQ] * (m.ZONE_MAX + 1)) and bad([SQ] * m.ZONE_MAX) == "", f"tối đa {m.ZONE_MAX} vùng")
ok("thẳng hàng" in bad([[[0, 0], [0.5, 0.5], [1, 1]]]) and "thẳng hàng" in bad([[[0.3, 0.3]] * 3]), "điểm thẳng hàng / trùng: từ chối")

# 2. lưu qua API sửa camera (save_cam)
PW = "Mk-bi-mat-9x"
m.save(m.CAMS_F, [])
r, code = m.save_cam({"name": "Cổng", "url": "rtsp://192.168.0.9:554/x", "user": "admin", "password": PW, "zones": [SQ]})
cid = r.get("id")
c = next(x for x in m.cams() if x["id"] == cid)
ok(code == 200 and c["zones"] == m.clean_zones([SQ]), "camera mới: lưu zones")
r, code = m.save_cam({"id": cid, "name": "Cổng", "url": "rtsp://192.168.0.9:554/x"})
ok(code == 200 and next(x for x in m.cams() if x["id"] == cid).get("zones") == m.clean_zones([SQ]), "sửa không gửi zones: giữ vùng cũ")
ok(PW in next(x for x in m.cams() if x["id"] == cid)["url"], "(mật khẩu vẫn trong cameras.json)")
r, code = m.save_cam({"id": cid, "name": "Cổng", "url": "rtsp://192.168.0.9:554/x", "zones": [[[0, 0], [2, 0], [1, 1]]]})
ok(code == 400 and "trong khung" in r["error"] and next(x for x in m.cams() if x["id"] == cid).get("zones"), "zones sai: 400, không đổi gì")
r, code = m.save_cam({"id": cid, "name": "Cổng", "url": "rtsp://192.168.0.9:554/x", "zones": []})
ok(code == 200 and "zones" not in next(x for x in m.cams() if x["id"] == cid), "gửi zones rỗng: bỏ trường (cả khung)")

# 3. API riêng chỉ lưu vùng
saved = json.load(open(m.CAMS_F))
r, code = m.set_zones(cid, [SQ, [[0.1, 0.1], [0.4, 0.1], [0.1, 0.4]]])
c2 = next(x for x in m.cams() if x["id"] == cid)
ok(code == 200 and len(c2["zones"]) == 2 and r["zones"] == c2["zones"], "set_zones: lưu 2 vùng, trả lại vùng đã làm sạch")
ok({k: v for k, v in c2.items() if k != "zones"} == {k: v for k, v in saved[0].items() if k != "zones"}, "set_zones: không đổi trường khác (url, mật khẩu…)")
ok(PW not in json.dumps(r), "set_zones: trả lời không có mật khẩu")
r, code = m.set_zones(cid, [[[0, 0], [1, 1]]])
ok(code == 400 and len(next(x for x in m.cams() if x["id"] == cid)["zones"]) == 2, "set_zones sai: 400, giữ vùng cũ")
ok(m.set_zones("khongco", [SQ])[1] == 404, "camera không có: 404")
r, code = m.set_zones(cid, None)
ok(code == 200 and "zones" not in next(x for x in m.cams() if x["id"] == cid), "set_zones rỗng: về cả khung")
m.set_zones(cid, [SQ])

# 4. trạng thái: có zones, không lộ mật khẩu (cả quản trị lẫn người xem)
m.mtx = lambda method, path, body=None: {"items": []}
m.SD_MNT = T; m.sd_present = lambda: False; m.sd_mounted = lambda: False
st = m.status()
sc = next(x for x in st["cams"] if x["id"] == cid)
ok(sc["zones"] == m.clean_zones([SQ]), "status: trả zones")
ok(PW not in json.dumps(st, ensure_ascii=False), "status: không có mật khẩu")
cams = json.load(open(m.CAMS_F)); cams[0]["zones"] = "hỏng"; m.save(m.CAMS_F, cams)
ok(next(x for x in m.status()["cams"] if x["id"] == cid)["zones"] == [], "zones hỏng trong file: status coi như cả khung, không lỗi")
m.set_zones(cid, [SQ])
sv = m.status_for({"id": "u1", "role": "viewer", "groups": None, "name": "x", "username": "x"})
ok(next(x for x in sv["cams"] if x["id"] == cid)["zones"] and PW not in json.dumps(sv, ensure_ascii=False), "người xem: thấy vùng (vẽ trên ảnh sự kiện), không có mật khẩu")

# 5. ảnh nền màn vẽ vùng: chụp từ luồng ghi; lỗi -> đoạn ghi gần nhất; ảnh mới chụp thì dùng lại
calls = []


def fake_run(cmd, **k):
    calls.append(cmd)
    out = cmd[-1]
    src = cmd[cmd.index("-i") + 1]
    if src.startswith("rtsp://") and FAIL_LIVE[0]:
        return subprocess.CompletedProcess(cmd, 1)
    open(out, "wb").write(b"J" * 2000)
    return subprocess.CompletedProcess(cmd, 0)


FAIL_LIVE = [False]
m.subprocess.run = fake_run
p = m.zone_image(cid)
ok(p and os.path.exists(p) and calls and calls[-1][calls[-1].index("-i") + 1] == f"rtsp://127.0.0.1:8554/{cid}", "chụp 1 khung luồng ghi (path <id>) qua MediaMTX")
ok("scale=640:-2" in calls[-1] and "nokey" in calls[-1], "thu nhỏ 640 px, chỉ giải mã khung khoá")
n = len(calls)
ok(m.zone_image(cid) == p and len(calls) == n, f"mở lại trong {m.ZONE_IMG_AGE} giây: dùng ảnh vừa chụp")
os.utime(p, (0, 0))
FAIL_LIVE[0] = True
os.makedirs(f"{m.REC}/{cid}/2026-12-22")
for f in ("10-00-00-0.mp4", "10-15-00-0.mp4", "10-30-00-0.mp4"):
    open(f"{m.REC}/{cid}/2026-12-22/{f}", "wb").close()
p2 = m.zone_image(cid)
ok(p2 == p and calls[-1][calls[-1].index("-i") + 1].endswith("/2026-12-22/10-15-00-0.mp4"), "camera không trả hình: lấy đoạn ghi xong gần nhất (bỏ đoạn đang ghi)")
ok(m.zone_image("khongco") is None, "camera không có: None")
ok(not any(PW in " ".join(c) for c in calls), "lệnh ffmpeg không chứa mật khẩu camera (đi qua MediaMTX nội bộ)")

# 6. đường dẫn API trong cctv.py
src = open(sys.argv[1], encoding="utf-8").read()
ok('/api/cameras/([a-z0-9]+)/zones$' in src and 'zoneimg\\.jpg$' in src, "có API POST /api/cameras/<id>/zones và GET /api/cameras/<id>/zoneimg.jpg")
print(f"{'OK' if not fails else 'LỖI'}: {fails} lỗi")
os.system(f"rm -rf {T}")
sys.exit(1 if fails else 0)
