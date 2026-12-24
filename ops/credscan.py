import json, re, sys, os
real = set()
for c in json.load(open(sys.argv[1])):
    for k in ("url", "url_sub"):
        m = re.match(r"rtsp://([^@/]+)@", c.get(k) or "")
        if m:
            real.add(m.group(1).split(":", 1)[-1])
for f in sys.argv[2:]:
    s = open(f, errors="replace").read()
    hits = [p for p in real if p and p in s]
    print(f, "CHỨA MẬT KHẨU THẬT" if hits else "sạch")
