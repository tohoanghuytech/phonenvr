"""PTZ qua ONVIF với camera giả (máy chủ SOAP trong test). python3 tests/test_ptz.py src/cctv.py"""
import re, sys, tempfile, threading, importlib.util
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.LOG = T + "/log"; m.PTZ_F = T + "/ptz_state.json"
m.PRESET_F = T + "/ptz_presets.json"; m.PTHUMB = T + "/ptzthumb"
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
CALLS = []
CAM = {"ptz": True, "presets": [("1", "Cổng"), ("2", "Sân &amp; vườn")], "fail": False, "nodes": True, "pos": ["0.1", "0.2", "0.0"], "moves": []}


def env(body):
    return f'<?xml version="1.0"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tt="x" xmlns:tptz="y" xmlns:trt="z" xmlns:tds="w"><s:Body>{body}</s:Body></s:Envelope>'


class Cam(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        b = self.rfile.read(int(self.headers["Content-Length"])).decode()
        act = re.search(r"<s:Body><(\w+)", b).group(1)
        CALLS.append((act, b))
        if act == "GetCapabilities" and CAM.get("capcut"):
            return                                   # camera bận, không trả lời
        base = f"http://10.9.9.9:80"   # camera báo IP nội bộ: phải thay bằng địa chỉ đã với tới
        if act == "GetCapabilities":
            r = f"<tds:GetCapabilitiesResponse><tt:Media><tt:XAddr>{base}/onvif/media</tt:XAddr></tt:Media>" + \
                (f"<tt:PTZ><tt:XAddr>{base}/onvif/ptz</tt:XAddr></tt:PTZ>" if CAM["ptz"] else "") + "</tds:GetCapabilitiesResponse>"
        elif act == "GetProfiles":
            r = ('<trt:GetProfilesResponse><trt:Profiles token="P1"><tt:Name>sub</tt:Name><tt:VideoEncoderConfiguration token="V1"><tt:Encoding>H264</tt:Encoding>'
                 '<tt:Resolution><tt:Width>640</tt:Width><tt:Height>360</tt:Height></tt:Resolution><tt:RateControl><tt:FrameRateLimit>15</tt:FrameRateLimit></tt:RateControl></tt:VideoEncoderConfiguration></trt:Profiles>'
                 '<trt:Profiles token="P0"><tt:Name>main</tt:Name><tt:VideoEncoderConfiguration token="V0"><tt:Encoding>H265</tt:Encoding>'
                 '<tt:Resolution><tt:Width>2560</tt:Width><tt:Height>1440</tt:Height></tt:Resolution></tt:VideoEncoderConfiguration><tt:PTZConfiguration token="PTZ"/></trt:Profiles>'
                 '<trt:Profiles token="P2"><tt:Name>dup</tt:Name></trt:Profiles></trt:GetProfilesResponse>')
        elif act == "GetDeviceInformation":
            if "Ng%C6%B0%E1%BB%9Di" in b or "<Username>sai</Username>" in b:
                self.send_response(401); self.end_headers(); return
            r = "<tds:GetDeviceInformationResponse><tds:Manufacturer>Tenda</tds:Manufacturer><tds:Model>CP7</tds:Model><tds:FirmwareVersion>1.2</tds:FirmwareVersion></tds:GetDeviceInformationResponse>"
        elif act == "GetStreamUri":
            tok = re.search(r"<ProfileToken>(\w+)<", b).group(1)
            path = {"P0": "/stream0", "P1": "/stream1?x=1&amp;y=2", "P2": "/stream1?x=1&amp;y=2"}[tok]
            r = f"<trt:GetStreamUriResponse><trt:MediaUri><tt:Uri>rtsp://admin:pw@10.9.9.9:554{path}</tt:Uri></trt:MediaUri></trt:GetStreamUriResponse>"
        elif (act == "GetNodes" and CAM["nodes"] == "cut") or (act == "Stop" and CAM.get("stopcut")):
            return                                   # cắt ngang, không trả lời gì (như Yoosee firmware 38.x)
        elif act == "GetNodes":
            r = ("<tptz:GetNodesResponse><tptz:PTZNode token='n'><tt:SupportedPTZSpaces><tt:ContinuousPanTiltVelocitySpace/><tt:ContinuousZoomVelocitySpace/>"
                 "</tt:SupportedPTZSpaces><tt:MaximumNumberOfPresets>16</tt:MaximumNumberOfPresets><tt:HomeSupported>true</tt:HomeSupported></tptz:PTZNode></tptz:GetNodesResponse>"
                 if CAM["nodes"] else "<tptz:GetNodesResponse></tptz:GetNodesResponse>")
        elif act == "GetStatus":
            if CAM["moves"]:
                CAM["pos"] = CAM["moves"].pop(0)
            r = (f'<tptz:GetStatusResponse><tptz:PTZStatus><tt:Position><tt:PanTilt x="{CAM["pos"][0]}" y="{CAM["pos"][1]}" space="s"/>'
                 f'<tt:Zoom x="{CAM["pos"][2]}" space="z"/></tt:Position><tt:MoveStatus><tt:PanTilt>IDLE</tt:PanTilt></tt:MoveStatus></tptz:PTZStatus></tptz:GetStatusResponse>')
        elif act == "GetPresets":
            r = "<tptz:GetPresetsResponse>" + "".join(f'<tptz:Preset token="{t}"><tt:Name>{n}</tt:Name></tptz:Preset>' for t, n in CAM["presets"]) + \
                '<tptz:Preset token="9"/></tptz:GetPresetsResponse>'
        elif CAM["fail"]:
            self.send_response(400); self.end_headers()
            return self.wfile.write(env("<s:Fault><s:Reason><s:Text>Preset not exist</s:Text></s:Reason></s:Fault>").encode())
        elif act == "SetPreset":
            name = re.search(r"<PresetName>(.*?)</PresetName>", b).group(1)
            CAM["presets"].append((str(len(CAM["presets"]) + 1), name))
            r = "<tptz:SetPresetResponse><tptz:PresetToken>3</tptz:PresetToken></tptz:SetPresetResponse>"
        else:
            r = f"<tptz:{act}Response/>"
        out = env(r).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)


srv = ThreadingHTTPServer(("127.0.0.1", 0), Cam); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
m.onvif_find = lambda host, port=None, fresh=False, **kw: f"http://127.0.0.1:{PORT}/onvif/device_service" if host == "cam.local" else None
C = {"id": "c1", "url": "rtsp://admin:p%40ss@cam.local:554/x"}

i = m.ptz_info(C)
ok(i["ok"] and i["pan_tilt"] and i["zoom"] and i["home"] and i["max_presets"] == 16 and i["_prof"] == "P0", "đọc khả năng PTZ: quay/nghiêng/zoom/home, 16 preset, hồ sơ có PTZ")
ok(i["_url"] == f"http://127.0.0.1:{PORT}/onvif/ptz", "XAddr IP nội bộ được thay bằng địa chỉ đã với tới (camera sau NAT)")
pub = m.ptz_public(C)
ok(not any(k.startswith("_") for k in pub) and "p@ss" not in str(pub), "thông tin gửi trang không có mật khẩu/địa chỉ nội bộ")
ok([{k: p[k] for k in ("token", "name")} for p in pub["presets"]] == [{"token": "1", "name": "Cổng"}, {"token": "2", "name": "Sân & vườn"}, {"token": "9", "name": "9"}]
   and pub["presets"][1]["cam_name"] == "Sân & vườn" and not any("thumb" in p for p in pub["presets"]),
   "danh sách preset: tên giải mã, preset không tên dùng token: " + str(pub["presets"]))
n0 = len(CALLS); m.ptz_info(C)
ok(len(CALLS) == n0, "khả năng PTZ được nhớ (không hỏi lại camera mỗi lần)")

GRABS = []
def _fake_grab(c, out):
    GRABS.append((c["id"], out)); import os as _o; _o.makedirs(_o.path.dirname(out), exist_ok=True); open(out, "wb").write(b"jpg"); return True
REAL_GRAB, REAL_WAIT = m.grab_frame, m.ptz_wait_still
m.grab_frame = _fake_grab; m.ptz_wait_still = lambda i, **k: None
CALLS.clear()
r, code = m.ptz_cmd(C, {"act": "move", "x": 0.5, "y": -2, "z": 0})
b = CALLS[-1][1]
ok(code == 200 and CALLS[-1][0] == "ContinuousMove" and 'x="0.50" y="-1.00"' in b and "<Zoom" not in b and "<ProfileToken>P0" in b and "PT10S" in b,
   "move: ContinuousMove, tốc độ kẹp trong -1..1, có Timeout an toàn 10 giây")
m.ptz_cmd(C, {"act": "move", "z": 0.4})
ok("<Zoom" in CALLS[-1][1] and "<PanTilt" not in CALLS[-1][1], "zoom: chỉ gửi Zoom")
m.ptz_cmd(C, {"act": "stop"})
ok(CALLS[-1][0] == "Stop" and "<PanTilt>true" in CALLS[-1][1], "stop")
m.ptz_cmd(C, {"act": "goto", "token": '1"><x'})
ok(CALLS[-1][0] == "GotoPreset" and "&quot;&gt;&lt;x" in CALLS[-1][1], "goto: token được thoát ký tự XML")
m.ptz_cmd(C, {"act": "home"})
ok(CALLS[-1][0] == "GotoHomePosition", "home")
r, code = m.ptz_cmd(C, {"act": "set", "name": "  Cửa   sau <1> "})
ok(code == 200 and "<PresetName>Cửa sau &lt;1&gt;</PresetName>" in CALLS[-2][1] and any(p["name"] == "Cửa sau <1>" for p in r["presets"]),
   "set: lưu vị trí (tên gọn, thoát XML), trả danh sách mới")
ok(m.ptz_cmd(C, {"act": "set", "name": " "})[1] == 400, "set không tên: từ chối")
r, code = m.ptz_cmd(C, {"act": "remove", "token": "3"})
ok(code == 200 and CALLS[-2][0] == "RemovePreset", "remove: xoá preset, trả danh sách mới")
CAM["fail"] = True
r, code = m.ptz_cmd(C, {"act": "goto", "token": "77"})
ok(code == 502 and "Preset not exist" in r["error"], "camera từ chối: báo lý do của camera")
CAM["fail"] = False
ok(m.ptz_cmd(C, {"act": "dance"})[1] == 400, "lệnh lạ: 400")

import time as _tt
def _idle(cid="c1"):
    for _ in range(100):
        if not any(k[0] == cid for k in m._grab_busy):
            return True
        _tt.sleep(0.02)
    return False

# ----- ảnh + tên đặt lại của preset (lưu trên PhoneNVR) -----
CAM["presets"] = [("1", "Preset2"), ("2", "Preset3"), ("4", "Preset4")]; GRABS.clear(); CALLS.clear()
m._ptz_gen.clear(); [__import__("shutil").rmtree(m.PTHUMB, ignore_errors=True)]
r, code = m.ptz_cmd(C, {"act": "goto", "token": "1"}); _idle()
ok(code == 200 and GRABS and GRABS[-1][1] == m.preset_thumb_path("c1", "1"), "lần đầu quay tới vị trí chưa có ảnh: chụp ảnh khi tới nơi")
pub = m.ptz_public(C); p1 = next(p for p in pub["presets"] if p["token"] == "1")
ok(p1.get("thumb", "").startswith("/api/ptz/c1/thumb/") and "?v=" in p1["thumb"] and "thumb" not in pub["presets"][1], "danh sách preset có link ảnh (kèm ?v=lúc chụp)")
n = len(GRABS); m.ptz_cmd(C, {"act": "goto", "token": "1"}); _idle()
ok(len(GRABS) == n, "đã có ảnh: quay tới không chụp lại")
r, code = m.ptz_cmd(C, {"act": "rename", "token": "2", "name": "  Cổng   chính "})
p2 = next(p for p in r["presets"] if p["token"] == "2")
ok(code == 200 and p2["name"] == "Cổng chính" and p2["cam_name"] == "Preset3" and not any(a in ("SetPreset", "RemovePreset") for a, _ in CALLS),
   "đổi tên: chỉ lưu trên PhoneNVR, camera giữ tên cũ")
ok(next(p for p in m.ptz_public(C)["presets"] if p["token"] == "2")["name"] == "Cổng chính", "tên đặt lại hiện ở danh sách")
r, code = m.ptz_cmd(C, {"act": "rename", "token": "2", "name": ""})
ok(next(p for p in r["presets"] if p["token"] == "2")["name"] == "Preset3" and "c1" not in m.load(m.PRESET_F, {}), "đổi tên rỗng: về tên trong camera, bỏ ghi chú")
ok(m.ptz_cmd(C, {"act": "rename", "token": "77", "name": "x"})[1] == 404, "đổi tên vị trí không còn: 404")
# snapall: quay lần lượt các vị trí chưa có ảnh, rồi về chỗ cũ (AbsoluteMove tới vị trí lúc bắt đầu)
CAM["pos"] = ["0.3", "-0.4", "0.2"]; CALLS.clear(); GRABS.clear()
_ws = m.ptz_wait_still; m.ptz_wait_still = lambda i, **k: _tt.sleep(0.15)   # camera quay mất một lúc: kịp thấy "busy"
r, code = m.ptz_cmd(C, {"act": "snapall"})
ok(code == 200 and all(p.get("busy") for p in r["presets"] if p["token"] != "1"), "chụp ảnh các vị trí: trả ngay, vị trí chờ chụp có busy")
ok(_idle(), "chụp ảnh các vị trí: chạy nền xong")
for _ in range(100):                                  # lệnh quay về chỗ cũ gửi SAU khi hết busy: chờ tới 2 giây
    if any(a == "AbsoluteMove" for a, _b in CALLS):
        break
    _tt.sleep(0.02)
m.ptz_wait_still = _ws
gotos = [re.search(r"<PresetToken>(\w+)<", b).group(1) for a, b in CALLS if a == "GotoPreset"]
ab = [b for a, b in CALLS if a == "AbsoluteMove"]
ok(gotos == ["2", "4", "9"] and [g[1] for g in GRABS] == [m.preset_thumb_path("c1", t) for t in ("2", "4", "9")], "chỉ quay tới + chụp vị trí chưa có ảnh: " + str(gotos))
ok(len(ab) == 1 and 'x="0.3" y="-0.4"' in ab[0] and '<Zoom' in ab[0] and 'x="0.2"' in ab[0], "xong: quay về đúng vị trí lúc bắt đầu")
CALLS.clear(); r, code = m.ptz_cmd(C, {"act": "snapall"})
ok(code == 200 and not any(a == "GotoPreset" for a, _ in CALLS), "mọi vị trí đã có ảnh: không quay camera")
# người điều khiển camera giữa chừng: việc chụp dừng, không quay về chỗ cũ
import shutil as _sh; _sh.rmtree(m.PTHUMB); GRABS.clear(); CALLS.clear()
m.ptz_wait_still = lambda i, **k: _tt.sleep(0.3)
m.ptz_cmd(C, {"act": "snapall"}); _tt.sleep(0.1)
m.ptz_cmd(C, {"act": "move", "x": 0.5}); _idle()
ok(len(GRABS) == 0 and not any(a == "AbsoluteMove" for a, _ in CALLS), "người bấm quay giữa chừng: dừng chụp, không quay về chỗ cũ")
m.ptz_wait_still = lambda i, **k: None
# chụp lại 1 vị trí
CALLS.clear(); GRABS.clear()
r, code = m.ptz_cmd(C, {"act": "snap", "token": "4"}); _idle()
ok(code == 200 and [a for a, _ in CALLS if a == "GotoPreset"] and GRABS[-1][1] == m.preset_thumb_path("c1", "4"), "chụp lại 1 vị trí: quay tới rồi chụp")
ok(m.ptz_cmd(C, {"act": "snap", "token": "77"})[1] == 404, "chụp vị trí không còn: 404")
# lưu vị trí mới: chụp ngay (camera đang nhìn chỗ đó, không quay); xoá: xoá luôn ảnh + tên
CALLS.clear(); GRABS.clear()
r, code = m.ptz_cmd(C, {"act": "set", "name": "Sân"}); _idle()
ok(code == 200 and GRABS and GRABS[-1][1] == m.preset_thumb_path("c1", "3") and not any(a == "GotoPreset" for a, _ in CALLS), "lưu vị trí mới: chụp ảnh ngay, không quay camera")
m.ptz_cmd(C, {"act": "rename", "token": "4", "name": "Kho"})
import os as _os
ok(_os.path.exists(m.preset_thumb_path("c1", "4")), "(có ảnh vị trí 4)")
m.ptz_cmd(C, {"act": "remove", "token": "4"})
ok(not _os.path.exists(m.preset_thumb_path("c1", "4")) and "4" not in m.load(m.PRESET_F, {}).get("c1", {}), "xoá vị trí: xoá ảnh + tên đặt lại")
# chờ camera tới nơi: vị trí đổi 3 lần rồi đứng yên
CAM["moves"] = [["0.1", "0", "0"], ["0.2", "0", "0"], ["0.3", "0", "0"]]; CALLS.clear()
REAL_WAIT({"_url": f"http://127.0.0.1:{PORT}/onvif/ptz", "_prof": "P0", "_u": "u", "_pw": "p"}, step=0.01)
ok(sum(a == "GetStatus" for a, _ in CALLS) >= 5 and not CAM["moves"], "chờ đứng yên: hỏi vị trí tới khi 2 lần liền không đổi")
ok(m.ptz_status({"_url": f"http://127.0.0.1:{PORT}/onvif/ptz", "_prof": "P0", "_u": "u", "_pw": "p"}) == (["0.3", "0", "0"], False), "đọc vị trí hiện tại")
m.grab_frame, m.ptz_wait_still = REAL_GRAB, REAL_WAIT

m._ptz_cache.clear(); CAM["nodes"] = False; CAM["presets"] = []
ok(not m.ptz_info({"id": "c2", "url": "rtsp://cam.local/x"})["ok"], "camera có dịch vụ PTZ nhưng không báo trục/preset (kiểu Garage): coi là không có PTZ")
CAM["ptz"] = False
ok(m.ptz_info({"id": "c3", "url": "rtsp://cam.local/x"})["why"] == "camera không có PTZ", "camera không có PTZ")
r = m.ptz_info({"id": "c4", "url": "rtsp://other/x"})
ok(not r["ok"] and "ONVIF" in r["why"], "không có ONVIF: báo lý do")
ok(m.ptz_cmd({"id": "c4", "url": "rtsp://other/x"}, {"act": "stop"})[1] == 400, "lệnh tới camera không có PTZ: 400")

# ---- tự dò camera qua ONVIF (Thêm/Sửa camera) ----
CAM["ptz"] = True; CAM["nodes"] = True
r, code = m.onvif_discover({"host": "cam.local", "port": "", "user": "admin", "password": "x"})
ok(code == 200 and r["device"] == "Tenda CP7" and r["firmware"] == "1.2" and r["port"] == PORT, "tự dò: hãng/model/firmware, cổng ONVIF tìm được: " + str({k: r.get(k) for k in ("device", "port")}))
ok(r["main"] == "rtsp://cam.local/stream0" and r["sub"] == "rtsp://cam.local/stream1?x=1&y=2", "tự dò: luồng chính = độ phân giải lớn nhất, phụ = nhỏ nhất; bỏ tài khoản, IP nội bộ -> địa chỉ đã nhập, cổng 554 bỏ đi: " + r["main"] + " | " + r["sub"])
ok(len(r["profiles"]) == 2 and r["profiles"][0]["codec"] == "H.265" and r["profiles"][0]["w"] == 2560 and r["profiles"][1]["fps"] == "15", "tự dò: bỏ hồ sơ trùng link, có codec/độ phân giải/fps")
ok(r["ptz"] and "pw@" not in str(r) and "admin" not in str(r), "tự dò: báo có PTZ, không trả mật khẩu")
ok(m.onvif_discover({"host": "rtsp://cam.local:554/x"})[1] == 200, "ô địa chỉ dán cả link: tự lấy phần host")
ok(m.onvif_discover({"host": "cam.local", "user": "sai", "password": "x"})[1] == 401, "sai tài khoản: 401 + lời khuyên")
r, code = m.onvif_discover({"host": "khongco.local"})
ok(code == 404 and "chuyển cổng" in r["error"], "không thấy ONVIF: 404 + hướng dẫn")
ok(m.onvif_discover({"host": ""})[1] == 400 and m.onvif_discover({"host": "cam.local", "port": "abc"})[1] == 400, "thiếu địa chỉ / cổng sai: 400")
m.save(m.CAMS_F, [{"id": "k", "name": "K", "url": "rtsp://admin:p%40ss@cam.local:554/x"}])
ok(m.onvif_discover({"id": "k", "host": "cam.local"})[1] == 200, "sửa camera, để trống mật khẩu: dùng tài khoản đã lưu")
ok(m.onvif_port_of({"onvif_port": 6688}) == 6688 and m.onvif_port_of({"onvif_port": "x"}) is None and m.onvif_port_of({}) is None, "đọc cổng ONVIF riêng của camera")
# ---- camera kiểu Yoosee: cắt ngang GetNodes (thử thật 17/12: nhận ContinuousMove nhưng không quay) -> không có PTZ ----
CAM.update(nodes="cut", ptz=True)
Yy = {"id": "yy", "url": "rtsp://admin:pw@cam.local:554/onvif1"}
i = m.ptz_info(Yy, fresh=True)
ok(not i["ok"] and "Yoosee" in i["why"], "GetNodes bị cắt ngang (Yoosee): coi là không có PTZ, nói rõ lý do: " + i.get("why", ""))
ok(m.ptz_cmd(Yy, {"act": "move", "x": 1})[1] == 400, "không gửi lệnh quay tới camera kiểu Yoosee")
# ---- camera có PTZ nhưng từ chối lệnh Stop: dừng bằng quay tốc độ 0 ----
CAM.update(nodes=True, stopcut=True)
Y = {"id": "y1", "url": "rtsp://admin:pw@cam.local:554/onvif1"}
ok(m.ptz_info(Y, fresh=True)["ok"], "camera có PTZ (từ chối Stop)")
CALLS.clear(); r, code = m.ptz_cmd(Y, {"act": "stop"})
acts = [a for a, _ in CALLS]
ok(code == 200 and acts == ["Stop", "ContinuousMove"] and 'x="0.00" y="0.00"' in CALLS[-1][1],
   "Stop bị cắt: dừng bằng quay tốc độ 0: " + str(acts))
CALLS.clear(); m.ptz_cmd(Y, {"act": "stop"})
ok([a for a, _ in CALLS] == ["ContinuousMove"], "lần dừng sau gửi thẳng tốc độ 0 (đã nhớ)")
m._ptz_cache.clear(); CALLS.clear(); m.ptz_cmd(Y, {"act": "stop"})
ok([a for a, _ in CALLS] == ["ContinuousMove"], "cách dừng bằng tốc độ 0 được lưu: khởi động lại vẫn gửi thẳng")
lg = open(m.LOG).read()
ok("PTZ y1: stop -> 200" in lg, "ghi nhật ký lệnh dừng (kết quả, thời gian)")
CALLS.clear(); r, code = m.ptz_cmd(Y, {"act": "move", "x": -0.5, "y": 0})
ok(code == 200 and 'x="-0.50" y="0.00"' in CALLS[-1][1], "quay trái")
ok("PTZ y1: move x=-0.50 y=0.00 z=0.00 -> 200" in open(m.LOG).read(), "ghi nhật ký lệnh quay")
CAM.update(nodes=True, stopcut=False); m.ptz_info(C, fresh=True)
CALLS.clear(); r, code = m.ptz_cmd(C, {"act": "stop"})
ok(code == 200 and [a for a, _ in CALLS] == ["Stop"], "camera bình thường: vẫn dùng lệnh Stop")
CAM["nodes"] = False
ok(not m.ptz_info({"id": "y2", "url": "rtsp://cam.local/x"}, fresh=True)["ok"], "camera trả lời GetNodes rỗng: vẫn coi là không có PTZ")
# ---- camera trả lời chậm/không kịp: chỉ nhớ 1 phút; dò sẵn ở nền ----
import time as _t
CAM.update(nodes=True, capcut=True)
S = {"id": "y3", "url": "rtsp://admin:pw@cam.local:554/onvif1"}
i = m.ptz_info(S, fresh=True)
ok(not i["ok"] and i.get("_slow") and "thử lại" in i["why"], "camera không trả lời GetCapabilities kịp: báo 'thử lại sau', đánh dấu chậm")
CAM["capcut"] = False
ok(not m.ptz_info(S)["ok"], "trong 1 phút: dùng kết quả đã nhớ")
m._ptz_cache["y3"] = (_t.time() - 61, m._ptz_cache["y3"][1])
ok(m.ptz_info(S)["ok"], "quá 1 phút: hỏi lại, camera đã trả lời -> có PTZ")
m.save(m.CAMS_F, [S, {"id": "off", "url": "rtsp://cam.local/x", "enabled": False}, {"id": "y4", "url": "rtsp://admin:pw@cam.local:554/onvif1"}])
m._ptz_cache.pop("y4", None)
ok(m.ptz_warm_once() == ["y4"] and m._ptz_cache["y4"][1]["ok"], "dò sẵn: camera chưa dò thì dò; camera đã có kết quả mới, camera tắt thì bỏ qua")
import json as _j
def _age(cid, sec):
    d = _j.load(open(m.PTZ_F)); d[cid]["t"] = int(_t.time() - sec); m.save(m.PTZ_F, d)
_age("y3", 7 * 86400 + 5)
ok(m.ptz_warm_once() == ["y3"], "dò nền: camera có PTZ kiểm lại sau 7 ngày")
ok(m.ptz_warm_once() == [], "dò nền: kết quả còn mới thì không hỏi camera")
st = _j.load(open(m.PTZ_F))["y3"]
ok(st["ok"] and st["_url"].endswith("/onvif/ptz") and "_pw" not in st and "pw" not in _j.dumps(st).replace("PTZ", ""), "lưu kết quả dò: có địa chỉ dịch vụ + hồ sơ, không có mật khẩu")
m._ptz_cache.clear(); CALLS.clear()
i = m.ptz_info(S)
ok(i["ok"] and i["_pw"] == "pw" and i["_url"] == st["_url"] and not CALLS, "khởi động lại (mất bộ nhớ đệm): dùng kết quả đã lưu, không hỏi camera")
m._ptz_cache.clear(); CALLS.clear()
S2 = dict(S, url="rtsp://khac:pw@cam.local:554/onvif1")
m.ptz_info(S2)
ok(any(a == "GetCapabilities" for a, _ in CALLS), "đổi tài khoản/địa chỉ camera: kết quả cũ không dùng, dò lại")
m._ptz_cache.clear(); CAM["ptz"] = False
ok(not m.ptz_info(dict(S, id="np"), fresh=True)["ok"], "camera không có PTZ: lưu 'không có'")
CAM["ptz"] = True; m._ptz_cache.clear(); CALLS.clear()
ok(not m.ptz_info(dict(S, id="np"))["ok"] and not CALLS, "'không có' còn mới (< 1 giờ): dùng luôn")
_age("np", 3700); m._ptz_cache.clear()
ok(m.ptz_info(dict(S, id="np"))["ok"], "'không có' quá 1 giờ: mở xem thì dò lại (lúc lưu camera có thể đang mất mạng)")
CAM.update(nodes=True)
srv.shutdown()

