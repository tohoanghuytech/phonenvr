#!/usr/bin/env python3
"""hikd giả (cùng giao thức docs/hik-sdk.md) để test phía Python, không cần SDK/camera.

Biến môi trường:
  FAKE_MOTION_EVERY  giây giữa 2 tin {"ev":"motion"} cho mỗi camera đang arm (mặc định: không phát)
  FAKE_HIKD_LOG      file ghi lại các lệnh nhận được (một dòng JSON/lệnh, đã bỏ "pw")
  FAKE_READY_DELAY   giây chờ trước khi in dòng ready (mặc định 0; hikd thật mất 10–60 s)
  FAKE_LOGIN_FAIL    nếu đặt: login với user/pw trùng giá trị "user:pw" này sẽ lỗi (err 1) – để test sai mật khẩu
  FAKE_OFFLINE_DEV   id camera: sau khi login 1 s phát "offline", 2 s sau phát "online"
"""
import json, os, sys, threading, time

VER = "1"
PTZ_CMDS = {"up", "down", "left", "right", "upleft", "upright", "downleft", "downright", "zoomin", "zoomout"}
# JPEG 1×1 hợp lệ
JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c"
    "20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f00000105010101010101000000"
    "00000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1"
    "082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a7374"
    "75767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1"
    "e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbfcffd9")

lock = threading.Lock()
devs = {}          # dev -> {"armed": bool, "ptz": (cmd, deadline) | None}
motion_every = float(os.environ.get("FAKE_MOTION_EVERY") or 0)
log_path = os.environ.get("FAKE_HIKD_LOG")


def out(obj):
    with lock:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def log_cmd(req):
    if not log_path:
        return
    r = {k: v for k, v in req.items() if k != "pw"}
    with open(log_path, "a") as f:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")


def ticker():
    last = {}
    while True:
        time.sleep(0.2)
        now = time.time()
        with lock:
            items = list(devs.items())
        for name, d in items:
            p = d.get("ptz")
            if p and now >= p[1]:
                d["ptz"] = None
                sys.stderr.write("fake_hikd: PTZ %s tự dừng sau 10s\n" % name)
            if motion_every > 0 and d.get("armed") and now - last.get(name, 0) >= max(motion_every, 1.0):
                last[name] = now
                out({"ev": "motion", "dev": name, "t": round(now, 3)})


def flap(name):
    time.sleep(1); out({"ev": "offline", "dev": name})
    time.sleep(2); out({"ev": "online", "dev": name})


def handle(req):
    rid = req.get("id")
    op = req.get("op")

    def ok(**k):
        out(dict({"id": rid, "ok": True}, **k))

    def err(code, msg):
        out({"id": rid, "ok": False, "err": code, "msg": msg})

    if op == "ping":
        return ok()
    name = req.get("dev")
    if not isinstance(name, str) or not name:
        return err(-1, "thiếu dev") if op in ("login", "logout", "ptz", "preset", "snap", "arm", "disarm", "disk") else err(-1, "op không hỗ trợ")
    if op == "login":
        if not req.get("host") or not req.get("user"):
            return err(-1, "thiếu dev/host/user")
        bad = os.environ.get("FAKE_LOGIN_FAIL")
        if bad and bad == "%s:%s" % (req.get("user"), req.get("pw", "")):
            return err(1, "đăng nhập lỗi: User name or password error.")
        devs[name] = {"armed": False, "ptz": None}
        if os.environ.get("FAKE_OFFLINE_DEV") == name:
            threading.Thread(target=flap, args=(name,), daemon=True).start()
        return ok(model="FAKE", serial="FAKE0001", fw="V0.0.0 build 000000", chans=1, start_chan=1, disks=0)
    if op == "logout":
        devs.pop(name, None)
        return ok()
    d = devs.get(name)
    if d is None:
        return err(-2, "chưa đăng nhập")
    if op == "ptz":
        if req.get("cmd") not in PTZ_CMDS:
            return err(-1, "cmd không hợp lệ")
        d["ptz"] = None if req.get("stop") else (req["cmd"], time.time() + 10)
        return ok()
    if op == "preset":
        n = req.get("n")
        if req.get("act") not in ("set", "clear", "goto"):
            return err(-1, "act không hợp lệ")
        if not isinstance(n, int) or not 1 <= n <= 255:
            return err(-1, "n phải 1..255")
        return ok()
    if op == "snap":
        path = req.get("out")
        if not path:
            return err(-1, "thiếu out")
        try:
            with open(path + ".part", "wb") as f:
                f.write(JPEG)
            os.replace(path + ".part", path)
        except OSError:
            return err(-3, "không ghi được file")
        return ok(bytes=len(JPEG))
    if op in ("arm", "disarm"):
        d["armed"] = op == "arm"
        return ok()
    if op == "disk":
        return ok(disks=[])
    return err(-1, "op không hỗ trợ")


def main():
    time.sleep(float(os.environ.get("FAKE_READY_DELAY") or 0))
    threading.Thread(target=ticker, daemon=True).start()
    out({"ev": "ready", "ver": VER})
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
            if not isinstance(req, dict):
                raise ValueError
        except ValueError:
            out({"id": None, "ok": False, "err": -1, "msg": "JSON không hợp lệ"})
            continue
        log_cmd(req)
        handle(req)
    devs.clear()


if __name__ == "__main__":
    main()
