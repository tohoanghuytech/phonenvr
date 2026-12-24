#!/usr/bin/env python3
"""rclone giả cho test Drive: "gdrive:<đường dẫn>" = thư mục $FAKE_DRIVE/<đường dẫn>.
Lệnh: copyto, copy (--include), purge, size --json, mkdir, lsf, deletefile, cat, delete (--files-from-raw). File $FAKE_DRIVE.fail có thì mọi lệnh lỗi."""
import os, sys, json, shutil, fnmatch, time
root = os.environ["FAKE_DRIVE"]
open(root + ".log", "a").write(" ".join(sys.argv[1:]) + "\n")
if os.path.exists(root + ".fail"):
    sys.stderr.write("Failed to copy: googleapi: Error 403: fake\n"); sys.exit(1)
VAL = {"--config", "--retries", "--low-level-retries", "--drive-chunk-size", "--stats", "--bwlimit", "--include", "--stats-log-level", "--addr", "--dir-cache-time", "--format", "--files-from-raw", "--max-depth"}
args, inc, ffr, i, a = [], None, None, 0, sys.argv[1:]
while i < len(a):
    if a[i] in VAL:
        if a[i] == "--include":
            inc = a[i + 1]
        if a[i] == "--files-from-raw":
            ffr = a[i + 1]
        i += 2; continue
    if a[i].startswith("--") or a[i] == "-R":
        i += 1; continue
    args.append(a[i]); i += 1
loc = lambda r: os.path.join(root, r.split(":", 1)[1]) if r.startswith("gdrive:") else r
cmd = args[0]
if cmd == "authorize":     # giống rclone: in link 127.0.0.1:<cổng>/auth, chờ Google chuyển về /?state&code, in token
    import http.server, urllib.parse
    port = int(os.environ.get("FAKE_AUTH_PORT", "53682"))
    res = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path); q = urllib.parse.parse_qs(u.query)
            if u.path == "/auth":
                self.send_response(307)
                self.send_header("Location", "https://accounts.google.com/o/oauth2/auth?scope=drive.file&state=st123&redirect_uri=http%3A%2F%2F127.0.0.1%3A" + str(port) + "%2F")
                self.end_headers(); return
            res["q"] = q
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    srv = http.server.HTTPServer(("127.0.0.1", port), H)
    print("NOTICE: Please go to the following link: http://127.0.0.1:%d/auth?state=st123" % port, flush=True)
    print("NOTICE: Waiting for code...", flush=True)
    while "q" not in res:
        srv.handle_request()
    q = res["q"]
    import time; time.sleep(float(os.environ.get("FAKE_AUTH_DELAY", "0")))
    if q.get("state") != ["st123"] or q.get("code") != ["good"]:
        print("Failed to get token: oauth2: invalid_grant", flush=True); sys.exit(1)
    import base64      # như rclone thật khi gọi kèm cấu hình: base64 URL (không "=") của {"token": "<json token>"}
    tok = json.dumps({"access_token": "ya29.fake", "token_type": "Bearer", "refresh_token": "1//fake", "expiry": "2026-12-18T12:00:00Z"})
    print("Paste the following into your remote machine --->")
    print(base64.urlsafe_b64encode(json.dumps({"token": tok}).encode()).decode().rstrip("="))
    print("<---End paste", flush=True)
    sys.exit(0)
if cmd == "copyto":                # tải lên (tệp máy -> gdrive:) hoặc tải về (gdrive: -> tệp máy)
    d = loc(args[2]); os.makedirs(os.path.dirname(d), exist_ok=True)
    args[1] = loc(args[1])
    if not os.path.isfile(args[1]):
        sys.stderr.write("object not found\n"); sys.exit(3)
    sz = os.path.getsize(args[1])
    if "--use-json-log" in a:   # như rclone thật: thống kê JSON trên stderr
        sys.stderr.write(json.dumps({"level": "warning", "msg": "x", "stats": {"bytes": sz // 2, "totalBytes": sz, "speed": 1e6, "eta": 1}}) + "\n")
    if os.path.exists(root + ".stall"):     # giả thẻ đọc treo: báo nửa file rồi đứng
        sys.stderr.flush(); time.sleep(60); sys.exit(1)
    shutil.copyfile(args[1], d)
    if "--use-json-log" in a:
        sys.stderr.write(json.dumps({"level": "warning", "msg": "x", "stats": {"bytes": sz, "totalBytes": sz, "speed": 1e6, "eta": 0}}) + "\n")
elif cmd == "copy":
    d = loc(args[2]); os.makedirs(d, exist_ok=True)
    for n in os.listdir(args[1]):
        if os.path.isfile(os.path.join(args[1], n)) and (not inc or fnmatch.fnmatch(n, inc)):
            shutil.copyfile(os.path.join(args[1], n), os.path.join(d, n))
elif cmd == "purge":
    d = loc(args[1])
    if not os.path.isdir(d):
        sys.stderr.write("directory not found\n"); sys.exit(3)
    shutil.rmtree(d)
elif cmd == "lsf":
    d = loc(args[1])
    if not os.path.isdir(d):
        sys.stderr.write("directory not found\n"); sys.exit(3)
    if "-R" in sys.argv:     # -R --files-only --format ps: "đường/dẫn;cỡ"
        for dp, _, fs in sorted(os.walk(d)):
            for f in sorted(fs):
                v = {"p": os.path.relpath(os.path.join(dp, f), d), "s": str(os.path.getsize(os.path.join(dp, f)))}
                print(";".join(v[c] for c in a[a.index("--format") + 1]))   # đúng thứ tự như rclone: p = đường dẫn, s = cỡ
        sys.exit(0)
    for n in sorted(os.listdir(d)):
        if "--files-only" in a:            # lsf --files-only <thư mục>: chỉ tên file
            if os.path.isfile(os.path.join(d, n)):
                print(n)
        elif os.path.isdir(os.path.join(d, n)):
            print(n + "/")
elif cmd == "moveto":
    a, b = loc(args[1]), loc(args[2])
    os.makedirs(os.path.dirname(b), exist_ok=True); shutil.move(a, b)
elif cmd == "deletefile":
    d = loc(args[1])
    if not os.path.isfile(d):
        sys.stderr.write("object not found\n"); sys.exit(4)
    os.remove(d)
elif cmd == "rmdirs":
    pass
elif cmd == "serve":         # serve http <remote> --addr 127.0.0.1:<cổng>: phục vụ file kèm Range
    import http.server, functools
    port = int([x for x in a if x.startswith("127.0.0.1:")][0].split(":")[1])
    base = loc(args[2])
    class SH(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *x):
            pass
        def do_GET(self):
            import urllib.parse as up
            fp = os.path.join(base, up.unquote(self.path.lstrip("/")))
            if not os.path.isfile(fp):
                self.send_response(404); self.end_headers(); return
            data = open(fp, "rb").read(); rng = self.headers.get("Range")
            if rng:
                s0, _, e0 = rng[6:].partition("-"); s0 = int(s0); e0 = int(e0) if e0 else len(data) - 1
                self.send_response(206); self.send_header("Content-Range", f"bytes {s0}-{e0}/{len(data)}"); body = data[s0:e0 + 1]
            else:
                self.send_response(200); body = data
            self.send_header("Content-Length", str(len(body))); self.send_header("Accept-Ranges", "bytes"); self.end_headers(); self.wfile.write(body)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), SH).serve_forever()
elif cmd == "cat":           # dọn thưa: đọc _meta/<ngày>.json trên Drive
    f = loc(args[1])
    if not os.path.isfile(f):
        sys.stderr.write("error: object not found\n"); sys.exit(3)
    sys.stdout.write(open(f).read())
elif cmd == "delete":        # dọn thưa: delete <thư mục> --files-from-raw <danh sách> --max-depth 1 (chỉ file liệt kê)
    d = loc(args[1])
    if not ffr:
        sys.stderr.write("fake: delete không có --files-from-raw (sẽ xoá cả thư mục!)\n"); sys.exit(9)
    if os.path.exists(root + ".delfail"):
        sys.stderr.write("Failed to delete: googleapi: Error 500: fake\n"); sys.exit(1)
    for n in open(ffr).read().split("\n"):
        if n and "/" not in n and os.path.isfile(os.path.join(d, n)):
            os.remove(os.path.join(d, n))
elif cmd == "mkdir":
    os.makedirs(loc(args[1]), exist_ok=True)
elif cmd == "size":
    d = loc(args[1])
    if not os.path.isdir(d):
        sys.stderr.write("directory not found\n"); sys.exit(3)
    tot = sum(os.path.getsize(os.path.join(p, f)) for p, _, fs in os.walk(d) for f in fs)
    tot = int(os.environ.get("FAKE_SIZE_ADD", "0")) + tot
    print(json.dumps({"count": 0, "bytes": tot}))
else:
    sys.exit(2)
