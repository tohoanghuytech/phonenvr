import os, sys, json, socket, threading, tempfile, hashlib, re, importlib.util, subprocess, types
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.NAT_F = T + "/nat.json"; m.LOG = T + "/log"; m.SET_F = T + "/s.json"; m.PTZ_F = T + "/ptz_state.json"
md5 = lambda x: hashlib.md5(x.encode()).hexdigest()

# ---- camera RTSP giả: bắt Digest, SDP có control, SETUP trả source nội bộ ----
seen = []
def cam_server(sock, source="192.168.1.3"):
    while True:
        c, _ = sock.accept()
        f = c.makefile("rb")
        while True:
            line = f.readline().decode()
            if not line:
                break
            hdr = {}
            while True:
                l = f.readline().decode().strip()
                if not l:
                    break
                k, _, v = l.partition(":"); hdr[k.lower()] = v.strip()
            method, uri, _ = line.split()
            seen.append((method, uri))
            a = hdr.get("authorization", "")
            want = md5(md5("admin:IPC:p@ss/1") + ":abc123:" + md5(f"{method}:{uri}"))
            if f'response="{want}"' not in a:
                c.sendall(f"RTSP/1.0 401 Unauthorized\r\nCSeq: {hdr['cseq']}\r\nWWW-Authenticate: Basic realm=\"IPC\"\r\nWWW-Authenticate: Digest realm=\"IPC\", nonce=\"abc123\"\r\n\r\n".encode()); continue
            if method == "DESCRIBE":
                sdp = "v=0\r\nm=video 0 RTP/AVP 96\r\na=control:track1\r\nm=audio 0 RTP/AVP 8\r\na=control:track2\r\n"
                c.sendall(f"RTSP/1.0 200 OK\r\nCSeq: {hdr['cseq']}\r\nContent-Base: {uri}/\r\nContent-Length: {len(sdp)}\r\n\r\n{sdp}".encode())
            elif method == "SETUP":
                c.sendall(f"RTSP/1.0 200 OK\r\nCSeq: {hdr['cseq']}\r\nSession: 77;timeout=60\r\nTransport: RTP/AVP;unicast;destination=1.2.3.4;source={source};client_port=50000-50001;server_port=6970-6971\r\n\r\n".encode())
            else:
                c.sendall(f"RTSP/1.0 200 OK\r\nCSeq: {hdr['cseq']}\r\n\r\n".encode())
        c.close()
srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5); PORT = srv.getsockname()[1]
threading.Thread(target=cam_server, args=(srv,), daemon=True).start()
URL = f"rtsp://admin:p%40ss%2F1@127.0.0.1:{PORT}/onvif1"
ok(m.rtsp_source(URL) == "192.168.1.3", "hỏi được IP nội bộ camera tự khai (Digest, mật khẩu có ký tự đặc biệt)")
ok([x[0] for x in seen][-3:] == ["DESCRIBE", "SETUP", "TEARDOWN"] and any(u.endswith("/onvif1/track1") for _, u in seen), f"SETUP đúng luồng hình (track1), có TEARDOWN: {seen[-3:]}")

# ---- nat_sync với iptables giả ----
RULES = []
def fake_run(cmd, **k):
    if cmd[:4] == ["IPT", "-t", "nat", "-S"]:
        out = "-P OUTPUT ACCEPT\n" + "".join(f'-A OUTPUT -d {s}/32 -p udp -m comment --comment {m.NAT_TAG}{c} -j DNAT --to-destination {p}\n' for s, p, c in RULES)
        return types.SimpleNamespace(stdout=out, stderr="", returncode=0)
    a = cmd[3]; s, c, p = cmd[cmd.index("-d") + 1], cmd[cmd.index("--comment") + 1][len(m.NAT_TAG):], cmd[-1]
    if a == "-I": RULES.append((s, p, c))
    if a == "-D": RULES.remove((s, p, c))
    return types.SimpleNamespace(stdout="", stderr="", returncode=0)
m.subprocess = types.SimpleNamespace(run=fake_run, TimeoutExpired=subprocess.TimeoutExpired)
m.iptables = lambda: "IPT"
DNS = {"cam.ddns.net": "1.0.0.7", "lan": "192.168.0.50"}
import socket as _s
real_ghbn = _s.gethostbyname
_s.gethostbyname = lambda h: DNS[h]
SRC = {"cam.ddns.net": "192.168.1.3"}
calls = []
def fake_src(url):
    calls.append(url); h = re.search(r"@([^:/]+)", url).group(1)
    if SRC.get(h) is None: raise OSError("timed out")
    return SRC[h]
m.rtsp_source = fake_src
cams = [{"id": "n3", "name": "N3", "transport": "udp", "url": "rtsp://a:b@cam.ddns.net:33855/onvif1", "url_sub": "rtsp://a:b@cam.ddns.net:33855/onvif2"},
        {"id": "lanc", "name": "LAN", "transport": "udp", "url": "rtsp://a:b@lan:554/x"},
        {"id": "tcpc", "name": "TCP", "transport": "tcp", "url": "rtsp://a:b@cam.ddns.net:1/x"}]
m.save(m.CAMS_F, cams)
m.nat_sync()
ok(RULES == [("192.168.1.3", "1.0.0.7", "n3")], f"thêm đúng 1 luật cho camera ở xa dùng UDP (bỏ camera trong nhà, camera TCP): {RULES}")
n = len(calls); m.nat_sync()
ok(len(calls) == n and len(RULES) == 1, "phút sau: không hỏi lại camera, không thêm trùng luật")
DNS["cam.ddns.net"] = "14.1.1.1"; m.nat_sync()
ok(RULES == [("192.168.1.3", "14.1.1.1", "n3")], f"DDNS đổi IP: cập nhật luật {RULES}")
K = "n3|cam.ddns.net:33855"
ok(len([c for c in calls if "cam.ddns.net:33855" in c]) == 1, f"url và url_sub cùng máy: chỉ hỏi camera 1 lần ({len(calls)})")
def age(sec, key=K):
    st = m.load(m.NAT_F, {}); st[key]["t"] -= sec; m.save(m.NAT_F, st)
SRC["cam.ddns.net"] = None; age(m.NAT_RELEARN); m.nat_sync()
ok(RULES == [("192.168.1.3", "14.1.1.1", "n3")], "camera tạm mất mạng khi hỏi lại: giữ địa chỉ đã biết")
LOGN = lambda: open(m.LOG).read().count("chưa hỏi được IP nội bộ") if os.path.exists(m.LOG) else 0
n = len(calls); age(30); m.nat_sync()
ok(len(calls) == n, "đang lỗi: chưa tới 1 phút thì chưa hỏi lại")
age(61); m.nat_sync()
ok(len(calls) == n + 1 and m.load(m.NAT_F, {})[K]["fails"] == 2, "đang lỗi: sau 1 phút hỏi lại (không phải đợi 1 giờ)")
n = len(calls); age(100); m.nat_sync()
ok(len(calls) == n, "lỗi lần 2: giãn ra 2 phút")
for _ in range(6): age(10_000); m.nat_sync()
age(599); n = len(calls); m.nat_sync()
ok(len(calls) == n, "lỗi lâu: giãn tối đa 10 phút")
ok(LOGN() == 1, f"lỗi kéo dài chỉ ghi log 1 lần ({LOGN()})")
# ---- sự cố 18/12: sửa link (đổi mật khẩu) đúng lúc camera mất mạng -> trước đây mất luật NAT ----
cams[0]["url"] = "rtsp://a:NEW@cam.ddns.net:33855/onvif1"; m.save(m.CAMS_F, cams); m.nat_sync(force=True, only={"n3"})
ok(RULES == [("192.168.1.3", "14.1.1.1", "n3")], f"sửa link lúc camera mất mạng: vẫn giữ luật NAT {RULES}")
cams[0]["url"] = "rtsp://a:NEW@cam.ddns.net:554/onvif1"; cams[0]["url_sub"] = "rtsp://a:NEW@cam.ddns.net:554/onvif2"; m.save(m.CAMS_F, cams); m.nat_sync()
ok(RULES == [("192.168.1.3", "14.1.1.1", "n3")], f"đổi sang cổng khác lúc camera mất mạng: vẫn giữ IP nội bộ cũ {RULES}")
cams[0]["url"] = "rtsp://a:b@cam.ddns.net:33855/onvif1"; cams[0]["url_sub"] = "rtsp://a:b@cam.ddns.net:33855/onvif2"; m.save(m.CAMS_F, cams)
SRC["cam.ddns.net"] = "192.168.1.3"; age(10_000, "n3|cam.ddns.net:554") if "n3|cam.ddns.net:554" in m.load(m.NAT_F, {}) else None; m.nat_sync()
ok(m.load(m.NAT_F, {})[K]["fails"] == 0 and RULES == [("192.168.1.3", "14.1.1.1", "n3")], "camera sống lại, link về cổng cũ: hết lỗi, luật đúng")
# DDNS tạm không phân giải được: giữ luật với IP internet đã biết
DNS.pop("cam.ddns.net"); _s.gethostbyname = lambda h: (_ for _ in ()).throw(OSError("dns")) if h not in DNS else DNS[h]
m.nat_sync()
ok(RULES == [("192.168.1.3", "14.1.1.1", "n3")], f"DDNS tạm lỗi: giữ luật {RULES}")
DNS["cam.ddns.net"] = "14.1.1.1"
# camera trả 401 (sai mật khẩu) -> lỗi, không coi là "không khai source"
def src401(url):
    calls.append(url); raise ValueError("camera trả RTSP/1.0 401 Unauthorized")
m.rtsp_source = src401; m.nat_sync(force=True)
ok(RULES == [("192.168.1.3", "14.1.1.1", "n3")], "camera trả 401: giữ luật cũ")
m.rtsp_source = fake_src
SRC["cam.ddns.net"] = "192.168.1.9"; m.nat_sync(force=True)
ok(RULES == [("192.168.1.9", "14.1.1.1", "n3")] and "kết nối lại sau 1 lần lỗi" in open(m.LOG).read(), f"camera sống lại với IP nội bộ mới: cập nhật, ghi log kết nối lại {RULES}")
# force chỉ cho camera vừa lưu
cams.append({"id": "vl", "name": "VL", "transport": "udp", "url": "rtsp://a:b@vl.ddns.net:8554/onvif1"}); DNS["vl.ddns.net"] = "1.0.0.8"; SRC["vl.ddns.net"] = "192.168.1.5"
m.save(m.CAMS_F, cams); m.nat_sync(); n = len(calls); m.nat_sync(force=True, only={"vl"})
ok(len(calls) == n + 1 and calls[-1].find("vl.ddns") > 0, "lưu 1 camera: chỉ hỏi lại camera đó")
ok(sorted(RULES) == [("192.168.1.5", "1.0.0.8", "vl"), ("192.168.1.9", "14.1.1.1", "n3")], f"hai nơi khác nhau: 2 luật {RULES}")
# chuyển trạng thái kiểu cũ (id:url + sig) sang kiểu mới, không mất IP đã biết dù camera đang mất mạng
SRC["vl.ddns.net"] = None
m.save(m.NAT_F, {"vl:url": {"sig": hashlib.sha1(cams[-1]["url"].encode()).hexdigest()[:12], "src": "192.168.1.5", "t": 0}}); m.nat_sync()
st = m.load(m.NAT_F, {})
ok(("192.168.1.5", "1.0.0.8", "vl") in RULES and "vl:url" not in st and st["vl|vl.ddns.net:8554"]["src"] == "192.168.1.5", "nâng cấp trạng thái cũ: giữ IP nội bộ")
# DESCRIBE bị từ chối -> rtsp_source báo lỗi
seen.clear()
try:
    real = importlib.util.module_from_spec(spec); spec.loader.exec_module(real)
    real.rtsp_source(f"rtsp://admin:sai@127.0.0.1:{PORT}/onvif1"); ok(False, "sai mật khẩu phải báo lỗi")
except ValueError as ex:
    ok("401" in str(ex), f"rtsp_source sai mật khẩu: ValueError ({ex})")
m.save(m.CAMS_F, cams[1:3]); m.nat_sync()
ok(RULES == [] and not any(k.startswith("n3") for k in m.load(m.NAT_F, {})), "xoá camera / đổi sang TCP: bỏ luật")
# vòng lịch không bị chặn khi camera ở xa treo
import time as _t
m.save(m.CAMS_F, cams); m.rtsp_source = lambda u: (_t.sleep(1.5), "192.168.1.9")[1]; m.save(m.NAT_F, {})
t0 = _t.time(); m._nat_lock.acquire(); th = threading.Thread(target=m.nat_sync); th.start(); _t.sleep(0.1)
ok(m._nat_lock.locked() and _t.time() - t0 < 0.5, "nat_sync dùng khoá: lưu camera và vòng lịch không chạy chồng")
m._nat_lock.release(); th.join()
m.log = lambda *a, **k: None
_s.gethostbyname = real_ghbn
