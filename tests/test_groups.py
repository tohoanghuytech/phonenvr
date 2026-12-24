# Một camera thuộc nhiều nhóm: đọc dữ liệu cũ ("group" một chuỗi), lưu "groups", quyền xem của người xem theo nhóm.
# Dùng: python3 tests/test_groups.py src/cctv.py
import sys, tempfile, time, importlib.util
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.PTZ_F = T + "/ptz_state.json"
m.ENC_F = T + "/enc_state.json"
m.log = lambda s: None
m.write_yml = lambda: None; m.apply_cam = lambda c: None; m.nat_sync = lambda **k: None
m.enc_sync = lambda c, dry=False: None; m.ptz_info = lambda c, fresh=False: None
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)

# 1. đọc nhóm
ok(m.cam_groups({"group": "VL"}) == ["VL"], "dữ liệu cũ: group chuỗi -> [nhóm]")
ok(m.cam_groups({"group": ""}) == [] and m.cam_groups({}) == [], "không nhóm -> []")
ok(m.cam_groups({"groups": ["A", "B"], "group": "C"}) == ["A", "B"], "có groups thì bỏ qua group cũ")
ok(m.cam_groups({"groups": ["A", "", None, 3]}) == ["A"], "bỏ phần tử rỗng / không phải chuỗi")

# 2. làm sạch danh sách gửi lên
ok(m.clean_cam_groups(["  Nhà ", "nhà", "Tiệm  An", "", "Tiệm An"]) == ["Nhà", "Tiệm An"], "bỏ khoảng trắng thừa, trùng (không phân biệt hoa thường), rỗng; giữ thứ tự")
ok(m.clean_cam_groups("VL") == ["VL"], "chuỗi một nhóm (kiểu cũ) vẫn nhận")
ok(m.clean_cam_groups(["x" * 50]) == ["x" * 30], "cắt tên nhóm 30 ký tự")
for bad in ({"a": 1}, 5, [str(i) for i in range(13)]):
    try:
        m.clean_cam_groups(bad); ok(False, f"phải từ chối {bad!r}")
    except ValueError as e:
        ok(True, f"từ chối {str(bad)[:20]}: {e}")

# 3. lưu camera
m.save(m.CAMS_F, [{"id": "old", "name": "Cũ", "group": "VL", "url": "rtsp://192.168.0.7/x"}])
r, code = m.save_cam({"name": "Cổng", "url": "rtsp://192.168.0.9/x", "groups": ["Nhà", "Cổng ngõ", "nhà"]})
c = next(x for x in m.cams() if x["id"] == r["id"])
ok(code == 200 and c["groups"] == ["Nhà", "Cổng ngõ"] and "group" not in c, "camera mới: lưu groups (danh sách)")
r, code = m.save_cam({"id": "old", "name": "Cũ", "url": "rtsp://192.168.0.7/x"})
c = next(x for x in m.cams() if x["id"] == "old")
ok(code == 200 and c["groups"] == ["VL"] and "group" not in c, "sửa camera cũ không gửi nhóm: giữ nhóm cũ, đổi sang groups")
r, code = m.save_cam({"id": "old", "name": "Cũ", "url": "rtsp://192.168.0.7/x", "group": "Kho"})
ok(next(x for x in m.cams() if x["id"] == "old")["groups"] == ["Kho"], "gửi group (kiểu cũ) vẫn lưu được")
r, code = m.save_cam({"id": "old", "name": "Cũ", "url": "rtsp://192.168.0.7/x", "groups": []})
ok(next(x for x in m.cams() if x["id"] == "old")["groups"] == [], "bỏ hết nhóm")
r, code = m.save_cam({"id": "old", "name": "Cũ", "url": "rtsp://192.168.0.7/x", "groups": {"x": 1}})
ok(code == 400 and "Nhóm" in r["error"], "nhóm sai kiểu: 400 " + str(r))

# 4. quyền người xem: được xem nếu camera thuộc ít nhất một nhóm được cho phép
m.save(m.CAMS_F, [dict(x, url="rtsp://h/x") for x in ({"id": "a", "name": "A", "groups": ["VL", "Nhà"]}, {"id": "b", "name": "B", "group": "Nhà"},
                  {"id": "c", "name": "C", "groups": []}, {"id": "d", "name": "D"})])
U = lambda g: {"role": "viewer", "groups": g}
ok(m.cam_allowed(U(["VL"]), "a") and not m.cam_allowed(U(["VL"]), "b"), "nhóm VL: thấy camera thuộc VL + Nhà, không thấy camera chỉ ở Nhà")
ok(m.cam_allowed(U(["Nhà"]), "a") and m.cam_allowed(U(["Nhà"]), "b") and m.cam_allowed(U(["Nhà"]), "b_alt"), "nhóm Nhà: thấy cả hai (kể cả path _alt)")
ok(m.cam_allowed(U([""]), "c") and m.cam_allowed(U([""]), "d") and not m.cam_allowed(U([""]), "a"), "\"Chưa nhóm\": chỉ camera không nhóm")
ok(m.cam_allowed(U(None), "a") and m.cam_allowed(U(None), "d"), "mọi nhóm: thấy hết")
ok(not m.cam_allowed(U([]), "a") and not m.cam_allowed(U([]), "d"), "không nhóm nào: không thấy gì")

# 5. trạng thái trả cả groups và group (nhóm đầu, cho bản giao diện cũ)
m.mtx = lambda method, path, body=None: {"items": []}
m.REC = T; m.SD_MNT = T; m.sd_present = lambda: False; m.sd_mounted = lambda: False
st = m.status()
a = next(x for x in st["cams"] if x["id"] == "a"); d = next(x for x in st["cams"] if x["id"] == "d")
ok(a["groups"] == ["VL", "Nhà"] and a["group"] == "VL" and d["groups"] == [] and d["group"] == "", "status: groups + group")
