# Tối ưu mã hoá camera qua ONVIF theo từng camera (Tắt / Bật / Tự động). Camera ONVIF giả chạy trên 127.0.0.x.
# Dùng: python3 tests/test_enc.py src/cctv.py
import base64, hashlib, json, os, re, sys, tempfile, threading, time, importlib.util
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.ENC_F = T + "/enc_state.json"; m.LOG = T + "/log"; m.PTZ_F = T + "/ptz_state.json"
LOGS = []
m.log = lambda s: LOGS.append(s)
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
USER, PW = "admin", "p@ss:w/rd#1"          # mật khẩu có ký tự đặc biệt


class Cam:
    """Một camera ONVIF giả: media2 (có Media2) hoặc chỉ Media1; gop_sec: camera đếm GovLength theo giây."""
    def __init__(self, host, media2, enc, w, h, br, gop, gop_sec=False):
        self.host, self.media2, self.gop_sec = host, media2, gop_sec
        self.cfg = {"V_ENC_000": {"enc": enc, "w": w, "h": h, "fps": 15, "br": br, "gop": gop, "q": 100},
                    "V_ENC_001": {"enc": enc, "w": 640, "h": 360, "fps": 15, "br": 384, "gop": gop, "q": 100}}
        self.sets = []
        self.port = None


def auth_ok(body):
    m_ = re.search(r"<Username>(.*?)</Username>.*?<Password[^>]*>(.*?)</Password>.*?<Nonce[^>]*>(.*?)</Nonce>.*?<Created[^>]*>(.*?)</Created>", body, re.S)
    if not m_:
        return False
    u, dig, nonce, created = m_.groups()
    u = u.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    want = base64.b64encode(hashlib.sha1(base64.b64decode(nonce) + created.encode() + PW.encode()).digest()).decode()
    return u == USER and dig == want


ENV = ('<?xml version="1.0"?><env:Envelope xmlns:env="http://www.w3.org/2003/05/soap-envelope" xmlns:tt="http://www.onvif.org/ver10/schema" '
       'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" xmlns:tr2="http://www.onvif.org/ver20/media/wsdl" '
       'xmlns:tds="http://www.onvif.org/ver10/device/wsdl"><env:Body>{}</env:Body></env:Envelope>')


def handler_for(cam):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            b = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            base = f"http://{cam.host}:{cam.port}"
            def out(x, code=200):
                d = ENV.format(x).encode()
                self.send_response(code); self.send_header("Content-Type", "application/soap+xml"); self.send_header("Content-Length", str(len(d)))
                self.end_headers(); self.wfile.write(d)
            if "GetSystemDateAndTime" in b:
                return out("<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime/></tds:GetSystemDateAndTimeResponse>")
            if not auth_ok(b):
                return out("<env:Fault><env:Reason><env:Text>Sender not authorized</env:Text></env:Reason></env:Fault>", 400)
            v2 = 'xmlns="http://www.onvif.org/ver20/media/wsdl"' in b    # lệnh Media2 (không tính khai báo namespace chép kèm)
            if "GetCapabilities" in b:
                return out(f"<tds:GetCapabilitiesResponse><tds:Capabilities><tt:Media><tt:XAddr>{base}/onvif/media_service</tt:XAddr></tt:Media></tds:Capabilities></tds:GetCapabilitiesResponse>")
            if "GetServices" in b:
                s2 = f"<tds:Service><tds:Namespace>http://www.onvif.org/ver20/media/wsdl</tds:Namespace><tds:XAddr>{base}/onvif/media2</tds:XAddr></tds:Service>" if cam.media2 else ""
                return out(f"<tds:GetServicesResponse><tds:Service><tds:Namespace>http://www.onvif.org/ver10/media/wsdl</tds:Namespace><tds:XAddr>{base}/onvif/media_service</tds:XAddr></tds:Service>{s2}</tds:GetServicesResponse>")
            if v2 and not cam.media2:
                return out("<env:Fault><env:Reason><env:Text>no media2</env:Text></env:Reason></env:Fault>", 400)
            if "GetProfiles" in b:
                if v2:
                    ps = "".join(f'<tr2:Profiles token="P{i}"><tr2:Configurations><tr2:VideoEncoder token="V_ENC_00{i}"/></tr2:Configurations></tr2:Profiles>' for i in (0, 1))
                    return out(f"<tr2:GetProfilesResponse>{ps}</tr2:GetProfilesResponse>")
                ps = "".join(f'<trt:Profiles token="P{i}"><tt:VideoEncoderConfiguration token="V_ENC_00{i}"><tt:Name>x</tt:Name></tt:VideoEncoderConfiguration></trt:Profiles>' for i in (0, 1))
                return out(f"<trt:GetProfilesResponse>{ps}</trt:GetProfilesResponse>")
            if "GetStreamUri" in b:
                i = re.search(r"<ProfileToken>P(\d)</ProfileToken>", b).group(1)
                tag = "tr2" if v2 else "trt"
                inner = f"<{tag}:Uri>rtsp://192.168.0.50:8554/profile{i}</{tag}:Uri>" if v2 else f"<trt:MediaUri><tt:Uri>rtsp://192.168.0.50:8554/profile{i}</tt:Uri></trt:MediaUri>"
                return out(f"<{tag}:GetStreamUriResponse>{inner}</{tag}:GetStreamUriResponse>")
            tok = (re.search(r"<(?:\w+:)?ConfigurationToken>(.*?)<", b) or re.search(r'Configuration token="([^"]+)"', b) or re.search(r'Configuration\b[^>]*token="([^"]+)"', b))
            if "GetVideoEncoderConfiguration" in b:
                c = cam.cfg[tok.group(1)]
                if v2:
                    return out(f'<tr2:GetVideoEncoderConfigurationsResponse><tr2:Configurations token="{tok.group(1)}" GovLength="{c["gop"]}" Profile="Main">'
                               f'<tt:Name>{tok.group(1)}</tt:Name><tt:UseCount>1</tt:UseCount><tt:Encoding>{c["enc"]}</tt:Encoding>'
                               f'<tt:Resolution><tt:Width>{c["w"]}</tt:Width><tt:Height>{c["h"]}</tt:Height></tt:Resolution>'
                               f'<tt:RateControl><tt:FrameRateLimit>{c["fps"]}.0</tt:FrameRateLimit><tt:BitrateLimit>{c["br"]}</tt:BitrateLimit></tt:RateControl>'
                               f'<tt:Quality>{c["q"]}.00</tt:Quality></tr2:Configurations></tr2:GetVideoEncoderConfigurationsResponse>')
                enc1 = "H264"    # Media1 không biết H.265: camera H.265 vẫn báo H264 ở đây (như Hall)
                return out(f'<trt:GetVideoEncoderConfigurationResponse><trt:Configuration token="{tok.group(1)}"><tt:Name>{tok.group(1)}</tt:Name>'
                           f'<tt:UseCount>1</tt:UseCount><tt:Encoding>{enc1}</tt:Encoding><tt:Resolution><tt:Width>{c["w"]}</tt:Width><tt:Height>{c["h"]}</tt:Height></tt:Resolution>'
                           f'<tt:Quality>{c["q"]}</tt:Quality><tt:RateControl><tt:FrameRateLimit>{c["fps"]}</tt:FrameRateLimit><tt:EncodingInterval>1</tt:EncodingInterval>'
                           f'<tt:BitrateLimit>{c["br"]}</tt:BitrateLimit></tt:RateControl><tt:H264><tt:GovLength>{c["gop"]}</tt:GovLength><tt:H264Profile>Main</tt:H264Profile></tt:H264>'
                           f'<tt:Multicast><tt:Address><tt:Type>IPv4</tt:Type><tt:IPv4Address>0.0.0.0</tt:IPv4Address></tt:Address><tt:Port>0</tt:Port><tt:TTL>0</tt:TTL><tt:AutoStart>false</tt:AutoStart></tt:Multicast>'
                           f'<tt:SessionTimeout>PT60S</tt:SessionTimeout></trt:Configuration></trt:GetVideoEncoderConfigurationResponse>')
            if "SetVideoEncoderConfiguration" in b:
                c = cam.cfg[tok.group(1)]
                g = lambda n: re.search(rf"<(?:\w+:)?{n}>([^<]*)<", b).group(1)
                gop = re.search(r'GovLength="(\d+)"', b).group(1) if v2 else g("GovLength")
                cam.sets.append({"v": 2 if v2 else 1, "enc": g("Encoding"), "w": int(g("Width")), "h": int(g("Height")), "br": int(g("BitrateLimit")),
                                 "gop": int(gop), "persist": "ForcePersistence>true" in b, "profile": "H264Profile>Main" in b or not v2,
                                 "multicast": "Multicast" in b or v2})
                if not v2 and c["enc"] != "H264":
                    c["enc"] = "H264"          # đổi qua Media1 sẽ biến camera H.265 thành H.264 (lỗi cần tránh)
                c["br"], c["gop"] = int(g("BitrateLimit")), int(gop)
                return out("<x:SetVideoEncoderConfigurationResponse xmlns:x='a'/>")
            return out("<env:Fault/>", 400)
    return H


def start(cam):
    srv = ThreadingHTTPServer((cam.host, PORT), handler_for(cam))
    cam.port = PORT
    threading.Thread(target=srv.serve_forever, daemon=True).start()


import socket
s_ = socket.socket(); s_.bind(("127.0.0.1", 0)); PORT = s_.getsockname()[1]; s_.close()
m.ONVIF_PORTS = [PORT]
A = Cam("127.0.0.2", True, "H265", 2560, 1440, 2048, 30)            # như Hall
B = Cam("127.0.0.3", False, "H264", 1920, 1080, 1280, 30)           # như Garden (chỉ Media1)
C = Cam("127.0.0.4", False, "H264", 2304, 1296, 1536, 4, True)      # như Garage: GovLength theo giây
for c_ in (A, B, C):
    start(c_)
url = lambda host, path="profile0": f"rtsp://{USER}:{PW}@{host}:8554/{path}"
cam = lambda cid, host, **kw: dict({"id": cid, "name": cid, "url": url(host), "mode": "record", "stream": "main", "enc_opt": "on"}, **kw)

# 1. Mức tối ưu tính theo độ phân giải / codec, chỉ hạ
t = m.enc_target({"enc": "H265", "w": 2560, "h": 1440, "fps": 15, "bitrate": 2048, "gop": 30})
ok(t == {"bitrate": 1280, "gop": 30}, f"1440p H.265 2048 kbps -> {t} (GOP 2 giây)")
t = m.enc_target({"enc": "H264", "w": 1920, "h": 1080, "fps": 15, "bitrate": 1280, "gop": 30})
ok(t == {"bitrate": 896, "gop": 30}, f"1080p H.264 1280 kbps -> {t}")
t = m.enc_target({"enc": "H264", "w": 1920, "h": 1080, "fps": 15, "bitrate": 600, "gop": 90})
ok(t == {"bitrate": 600, "gop": 90}, f"camera đã thấp hơn mức tối ưu: không tăng bitrate, không giảm GOP {t}")
t = m.enc_target({"enc": "H264", "w": 2304, "h": 1296, "fps": 15, "bitrate": 1536, "gop": 4})
ok(t["gop"] == 4 and t["bitrate"] < 1536, f"GOP đếm theo giây (4 < fps): giữ GOP, vẫn hạ bitrate {t}")
ok(m.enc_target({"enc": "MJPEG", "w": 1, "h": 1, "fps": 15, "bitrate": 1, "gop": 1}) is None, "codec lạ: không chỉnh")

# 2. Bật, camera Media2 H.265: đổi qua Media2, giữ H.265/độ phân giải
r = m.enc_sync(cam("a", A.host))
ok(A.cfg["V_ENC_000"]["br"] == 1280 and A.cfg["V_ENC_000"]["gop"] == 30, f"Media2: đặt 1280 kbps, GOP 30 ({r})")
ok(A.sets and A.sets[-1]["v"] == 2 and A.cfg["V_ENC_000"]["enc"] == "H265" and A.sets[-1]["w"] == 2560, "đổi qua Media2, vẫn H.265 2560x1440 (không bị biến thành H.264)")
ok(A.cfg["V_ENC_001"]["br"] == 384, "không đụng luồng phụ")
ok(r.startswith("đang tối ưu: 1280 kbps (gốc 2048)"), "trạng thái: " + r)
n = len(A.sets); m.enc_sync(cam("a", A.host))
ok(len(A.sets) == n, "đã đúng mức: không gửi lại cấu hình")

# 3. Bật, camera chỉ Media1 H.264: gửi lại nguyên cấu hình, chỉ đổi bitrate/GOP, lưu vĩnh viễn
r = m.enc_sync(cam("b", B.host))
s = B.sets[-1] if B.sets else {}
ok(B.cfg["V_ENC_000"]["br"] == 896 and B.cfg["V_ENC_000"]["gop"] == 30 and s.get("v") == 1, f"Media1: đặt 896 kbps, GOP 30 ({r})")
ok(s.get("persist") and s.get("profile") and s.get("multicast") and s.get("enc") == "H264", "Media1: giữ H264Profile, Multicast, ForcePersistence")

# 3b. Bản trước đặt GOP 4 giây (60 khung): lượt sau đưa về 2 giây, giữ bitrate đã hạ
B.cfg["V_ENC_000"]["gop"] = 60
st = m.load(m.ENC_F, {}); st["cams"]["b"]["applied"]["gop"] = 60; m.save(m.ENC_F, st)
r = m.enc_sync(cam("b", B.host))
ok(B.cfg["V_ENC_000"]["gop"] == 30 and B.cfg["V_ENC_000"]["br"] == 896 and not any("đổi tay" in x for x in LOGS), f"GOP 60 của bản trước -> 30, không coi là đổi tay ({r})")

# 4. GOP theo giây: chỉ hạ bitrate
m.enc_sync(cam("c", C.host))
ok(C.cfg["V_ENC_000"]["gop"] == 4 and C.cfg["V_ENC_000"]["br"] < 1536, f"GOP theo giây giữ 4, bitrate {C.cfg['V_ENC_000']['br']}")

# 5. Tắt: hệ thống đã hạ thì trả về mức gốc; sau đó không đụng nữa
r = m.enc_sync(cam("a", A.host, enc_opt="off"))
ok(A.cfg["V_ENC_000"]["br"] == 2048 and A.cfg["V_ENC_000"]["gop"] == 30 and "trả camera về mức gốc" in r, f"tắt: trả 2048 kbps, GOP 30 ({r})")
n = len(A.sets); r = m.enc_sync(cam("a", A.host, enc_opt="off"))
ok(len(A.sets) == n and r.startswith("tắt"), "tắt lần sau: không đổi gì")

# 6. Tự động: bộ nhớ đủ -> giữ nguyên; thiếu chỗ -> tối ưu; hết thiếu ENC_RELAX_H giờ -> trả lại
m.enc_sync_all = lambda: None      # không chạy luồng nền trong test
r = m.enc_sync(cam("a", A.host, enc_opt="auto"))
ok(A.cfg["V_ENC_000"]["br"] == 2048 and r.startswith("tự động: bộ nhớ đủ"), "tự động + đủ chỗ: giữ nguyên camera")
m.enc_mark_pressure()
ok(m.enc_pressure(), "guard đẩy bớt bản ghi -> đánh dấu thiếu chỗ")
r = m.enc_sync(cam("a", A.host, enc_opt="auto"))
ok(A.cfg["V_ENC_000"]["br"] == 1280 and r.startswith("đang tối ưu"), "tự động + thiếu chỗ: tối ưu")
st = m.load(m.ENC_F, {}); st["pressure_t"] = time.time() - (m.ENC_RELAX_H + 1) * 3600; m.save(m.ENC_F, st)
r = m.enc_sync(cam("a", A.host, enc_opt="auto"))
ok(A.cfg["V_ENC_000"]["br"] == 2048 and "trả camera về mức gốc" in r, f"tự động + hết thiếu chỗ {m.ENC_RELAX_H} giờ: trả về gốc ({r})")

# 7. Đổi tay trên app sau khi hệ thống chỉnh: lấy làm mức gốc mới, tắt thì trả về mức đó
m.enc_sync(cam("a", A.host))                       # bật: 1280
A.cfg["V_ENC_000"]["br"] = 1600                    # chủ nhà đổi trong app
m.enc_sync(cam("a", A.host))
ok(m.load(m.ENC_F, {})["cams"]["a"]["orig"]["bitrate"] == 1600 and any("đổi tay" in x for x in LOGS), "phát hiện đổi tay, lấy 1600 làm gốc mới")
m.enc_sync(cam("a", A.host, enc_opt="off"))
ok(A.cfg["V_ENC_000"]["br"] == 1600, "tắt: trả về mức người dùng đặt (1600), không phải 2048 cũ")

# 8. Không áp dụng: ghi luồng phụ / chỉ xem; đã hạ rồi mới chuyển sang luồng phụ thì trả về gốc
r = m.enc_sync(cam("x", A.host, stream="sub"))
ok(r == "không áp dụng: đang ghi luồng phụ", r)
r = m.enc_sync(cam("y", A.host, mode="view"))
ok(r == "không áp dụng: camera chỉ xem", r)
m.enc_sync(cam("b", B.host, enc_opt="off")); B.cfg["V_ENC_000"]["br"] = 1280
m.enc_sync(cam("b", B.host)); ok(B.cfg["V_ENC_000"]["br"] == 896, "b: bật lại 896")
r = m.enc_sync(cam("b", B.host, stream="sub"))
ok(B.cfg["V_ENC_000"]["br"] == 1280, f"chuyển sang ghi luồng phụ: trả luồng chính về gốc ({r})")

# 9. Lỗi: không có ONVIF / sai mật khẩu / link không khớp profile
r = m.enc_sync(cam("n", "127.0.0.9"))
ok(r.startswith("không chỉnh được: camera không có ONVIF"), r)
r = m.enc_sync(dict(cam("w", B.host), url=f"rtsp://{USER}:sai@{B.host}:8554/profile0"))
ok(r.startswith("không chỉnh được") and ("từ chối" in r), "sai mật khẩu: " + r)
r = m.enc_sync(dict(cam("p", B.host), url=url(B.host, "khac")))
ok(r.startswith("không chỉnh được: không thấy profile"), r)

# 10. Thay camera (đổi độ phân giải): lấy lại mức gốc
m.enc_sync(cam("a", A.host, enc_opt="off")); m.enc_sync(cam("a", A.host))
A.cfg["V_ENC_000"].update({"w": 1920, "h": 1080, "br": 3000})
r = m.enc_sync(cam("a", A.host))
o = m.load(m.ENC_F, {})["cams"]["a"]["orig"]
ok(o["w"] == 1920 and o["bitrate"] == 3000 and A.cfg["V_ENC_000"]["br"] == 704, f"đổi camera/độ phân giải: gốc mới 3000, đặt {A.cfg['V_ENC_000']['br']} ({r})")

# 11. Chạy thử: không đổi camera, không ghi trạng thái
B.cfg["V_ENC_000"]["br"] = 1280; before = json.dumps(m.load(m.ENC_F, {}), sort_keys=True); n = len(B.sets)
r = m.enc_sync(cam("zz", B.host), dry=True)
ok(r.startswith("[thử] sẽ đặt 896") and len(B.sets) == n and json.dumps(m.load(m.ENC_F, {}), sort_keys=True) == before, "dry: " + r)

# 12. Trạng thái + chế độ mặc định
ok(m.enc_mode({}) == "auto" and m.enc_mode({"enc_opt": "lạ"}) == "auto" and m.enc_mode({"enc_opt": "off"}) == "off", "mặc định Tự động; giá trị lạ -> Tự động")
ok(m.enc_status("a").startswith("đang tối ưu") and m.enc_status("khong-co") == "", "enc_status theo camera")
ok("p@ss" not in "".join(LOGS) and PW not in open(m.ENC_F).read(), "không ghi mật khẩu vào log / enc_state.json")

# 13. Lưu camera: enc_opt hợp lệ được lưu, giá trị lạ giữ chế độ cũ, rồi đồng bộ camera ngay
m.write_yml = lambda: None; m.apply_cam = lambda c: None; m.nat_sync = lambda **k: None
synced = []
m.enc_sync = lambda c, dry=False: synced.append((c["id"], c.get("enc_opt")))
m.save(m.CAMS_F, [])
r, code = m.save_cam({"name": "Cong", "url": "rtsp://192.168.0.9/x", "enc_opt": "on"})
time.sleep(0.3)
ok(code == 200 and m.cams()[0]["enc_opt"] == "on" and synced == [("cong", "on")], f"lưu camera với Luôn bật, đồng bộ ngay {synced}")
m.save_cam({"id": "cong", "name": "Cong", "url": "rtsp://192.168.0.9/x", "enc_opt": "bừa"})
ok(m.cams()[0]["enc_opt"] == "on", "giá trị lạ: giữ chế độ cũ")
m.save_cam({"name": "Mới", "url": "rtsp://192.168.0.8/x"})
ok(m.cams()[1]["enc_opt"] == "auto", "camera mới không chọn: Tự động")
