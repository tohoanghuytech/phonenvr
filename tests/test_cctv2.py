import os, sys, json, tempfile, importlib.util, subprocess, types
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.MTX = T; m.LOG = T + "/log"; m.PTZ_F = T + "/ptz_state.json"
open(T + "/mediamtx.base.yml", "w").write("x: 1\n")
A = {"id": "a", "name": "A", "url": "rtsp://u:p@h:554/main", "url_sub": "rtsp://u:p@h:554/sub", "stream": "main"}
B = {"id": "b", "name": "B", "url": "rtsp://u:p@h:554/main", "url_sub": "rtsp://u:p@h:554/sub", "stream": "sub"}
C = {"id": "c", "name": "C", "url": "rtsp://u:p@h:554/main", "url_sub": "", "stream": "main"}
ok(m.live_paths(A) == {"main": "a", "sub": "a_alt"}, "ghi chính: luồng phụ ở a_alt")
ok(m.live_paths(B) == {"main": "b_alt", "sub": "b"}, "ghi phụ: luồng chính ở b_alt")
ok(m.live_paths(C) == {"main": "c", "sub": None}, "không có luồng phụ: không có path thêm")
ok(m.alt_source(A).endswith("/sub") and m.alt_source(B).endswith("/main") and m.alt_conf(A)["record"] is False and m.alt_conf(A)["sourceOnDemand"], "path thêm: không ghi, chỉ kéo khi có người xem")
m.save(m.CAMS_F, [A, B, C]); m.write_yml()
y = open(T + "/mediamtx.yml").read()
ok("  a_alt:" in y and "  b_alt:" in y and "c_alt" not in y and y.count("record: false") >= 2, "mediamtx.yml có path thêm")
calls = []
def fake(method, path, body=None):
    calls.append((method, path)); return {"error": "not found"} if method == "PATCH" else {}
m.mtx = fake
m.apply_cam(A)
ok(("POST", "/v3/config/paths/add/a_alt") in calls, "áp dụng: thêm a_alt khi chưa có")
calls.clear(); m.apply_cam(C)
ok(("DELETE", "/v3/config/paths/delete/c_alt") in calls, "bỏ luồng phụ: xoá path thêm")

# thử kết nối: đổi lỗi ffprobe thành lời khuyên, không lộ mật khẩu
def run_with(stdout="", stderr="", code=1):
    m.subprocess.run = lambda *a, **k: types.SimpleNamespace(stdout=stdout, stderr=stderr, returncode=code)
real_run = subprocess.run
run_with(stderr="[tcp @ 0x1] Connection to tcp://h:8544 failed: Connection refused\nrtsp://u:secret@h:8544/x: Connection refused")
m.open_ports = lambda host: [8554]
r = m.probe_rtsp("rtsp://u:secret@h:8544/x")
ok(not r["ok"] and "8544" in r["error"] and "8554" in r["error"], "sai cổng: gợi ý cổng đang mở -> " + r["error"])
run_with(stderr="method DESCRIBE failed: 401 Unauthorized")
ok("mật khẩu" in m.probe_rtsp("rtsp://u:secret@h/x")["error"], "sai mật khẩu")
run_with(stderr="method DESCRIBE failed: 404 Not Found")
ok("đường dẫn" in m.probe_rtsp("rtsp://u:secret@h/x")["error"], "sai đường dẫn")
run_with(stderr="rtsp://u:secret@h/x: Invalid data found when processing input")
e = m.probe_rtsp("rtsp://u:secret@h/x")["error"]
ok("secret" not in e, "lỗi khác: che mật khẩu -> " + e)
run_with(stdout=json.dumps({"streams": [{"codec_type": "video", "codec_name": "hevc", "width": 2560, "height": 1440}, {"codec_type": "audio", "codec_name": "pcm_alaw"}]}), code=0)
r = m.probe_rtsp("rtsp://u:secret@h/x")
ok(r["ok"] and "H.265" in r["info"] and "2560×1440" in r["info"] and "có tiếng" in r["info"] and r.get("warn"), "kết nối được: " + r["info"])
# test_cam: để trống mật khẩu = dùng mật khẩu đã lưu
seen = []
m.probe_rtsp = lambda url, tr="tcp": seen.append(url) or {"ok": True}
m.save(m.CAMS_F, [A])
m.test_cam({"id": "a", "url": "rtsp://h:8554/main", "url_sub": "", "user": "", "password": ""})
ok(seen == ["rtsp://u:p@h:8554/main"], f"thử kết nối camera đã lưu: dùng lại tài khoản cũ")
r = m.test_cam({"url": "http://x"})
ok(not r["url"]["ok"], "link không phải rtsp:// bị từ chối")
m.subprocess.run = real_run
# ẩn camera trên lưới trực tiếp: lưu cờ hidden, bỏ cờ khi hiện lại, camera lạ -> 404
m.save(m.CAMS_F, [dict(A), dict(A, id="b", name="B")])
r, code = m.set_hidden("b", True)
ok(code == 200 and m.cams()[1].get("hidden") is True and not m.cams()[0].get("hidden"), "ẩn camera: lưu hidden=true đúng camera")
r, code = m.set_hidden("b", False)
ok(code == 200 and "hidden" not in m.cams()[1], "hiện lại: bỏ cờ hidden")
ok(m.set_hidden("zz", True)[1] == 404, "ẩn camera không tồn tại: 404")
