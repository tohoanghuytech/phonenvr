import sys, types, importlib.util, urllib.parse
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
PWS = ["Abc@123", "Abc@123!", "a:b/c#d?e", "100%x", "x&y=z", "p@ss:w/rd#1?%25 !", "!@#$%^&*()"]
for pw in PWS:
    u = m.build_url("rtsp://192.168.0.117:554/onvif1", "admin", pw)
    s = urllib.parse.urlsplit(u)
    ok(s.hostname == "192.168.0.117" and s.port == 554 and s.path == "/onvif1" and urllib.parse.unquote(s.password) == pw
       and urllib.parse.unquote(s.username) == "admin", f"ô mật khẩu {pw!r}: link mã hoá đúng, urlsplit đọc lại đúng")
    ok(m.split_url(u)[:2] == ("admin", pw), f"split_url đọc lại {pw!r}")
    ok(pw not in m.mask(u) and m.mask(u) == "rtsp://admin:***@192.168.0.117:554/onvif1", f"mask che hết {pw!r}")
    ok(m.creds({}, {"url": u}) == ("admin", pw), f"để trống mật khẩu khi sửa = giữ đúng {pw!r}")
    ok(m.build_url(m.mask(u), "admin", m.creds({}, {"url": u})[1]) == u, f"sửa camera (link đã che ***) giữ nguyên link {pw!r}")
# dán thẳng mật khẩu chưa mã hoá vào link
for pw in ["Abc@123!", "a:b/c#d?e", "x&y=z", "p@ss:w/rd"]:
    u = m.build_url(f"rtsp://admin:{pw}@cam.local:8554/live/ch0?x=1", "", "")
    ok(m.split_url(u)[:2] == ("admin", pw) and urllib.parse.urlsplit(u).hostname == "cam.local" and urllib.parse.urlsplit(u).path == "/live/ch0"
       and urllib.parse.urlsplit(u).query == "x=1", f"dán link có mật khẩu thô {pw!r}: tách đúng")
ok(m.build_url("rtsp://admin:Abc%40123@h/x", "", "") == "rtsp://admin:Abc%40123@h/x", "link đã mã hoá sẵn: không mã hoá 2 lần")
ok(m.build_url("rtsp://user%40x:pw@h/x", "", "") == "rtsp://user%40x:pw@h/x", "tên đăng nhập có @ đã mã hoá: không mã hoá 2 lần")
ok(m.build_url("rtsp://h/x", "ad@m", "p") == "rtsp://ad%40m:p@h/x", "tên đăng nhập có @ ở ô tên")
ok(m.build_url("rtsp://[fe80::1]:554/x", "a", "b@c") == "rtsp://a:b%40c@[fe80::1]:554/x", "IPv6 giữ ngoặc vuông")
ok(m.build_url("rtsp://H.local/x", "", "") == "rtsp://h.local/x", "không có tài khoản: giữ nguyên link")
for bad in ("rtsp://admin:pw@/x", "rtsp://h:99999/x", "rtsp://h:abc/x", "http://h/x"):
    try: m.build_url(bad, "", ""); ok(False, f"báo lỗi {bad}")
    except ValueError: ok(True, f"báo lỗi link hỏng {bad}")
# che mật khẩu trong thông báo lỗi ffprobe
line = "[tcp @ 0x1] Connection to tcp://h:554 failed; rtsp://admin:a/b@c!@h:554/x: Server returned 400 Bad Request"
ok("a/b@c!" not in m.mask(line) and "rtsp://admin:***@h:554/x: Server" in m.mask(line) and "tcp://h:554 failed" in m.mask(line), "mask trong dòng lỗi")
m.subprocess.run = lambda *a, **k: types.SimpleNamespace(stdout="", stderr="rtsp://admin:Abc%40123@h/x: Server returned 400 Bad Request", returncode=1)
r = m.probe_rtsp("rtsp://admin:Abc%40123@h/x")
ok(not r["ok"] and "400" in r["error"] and "Abc" not in r["error"], "lỗi 400 (Yoosee sai mật khẩu) có lời khuyên, không lộ mật khẩu")
