"""hikd giả cho tests/test_hik.py: cùng giao thức JSON từng dòng (docs/hik-sdk.md), không cần SDK.
Ghi mọi yêu cầu nhận được vào file $FAKE_HIKD_LOG (dòng đầu: argv). Quy ước riêng cho test:
- dev "slow": không trả lời (để thử timeout); pw "sai": lỗi 1; host "unreach": lỗi 7
- op "_emit" {"ev": {...}}: in tin tự phát đó ra stdout; op "_exit": thoát với mã 3
- user "nopreset": preset set lỗi 11 (Ezviz C6N)
- $FAKE_HIKD_SNAPFAIL=1: snap lỗi; $FAKE_READY_DELAY: chờ bao nhiêu giây mới báo ready"""
import json, os, sys

LOG = os.environ.get("FAKE_HIKD_LOG")


def rec(o):
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")


def out(o):
    sys.stdout.write(json.dumps(o, ensure_ascii=False) + "\n")
    sys.stdout.flush()


rec({"argv": sys.argv, "cwd": os.getcwd()})
import time
time.sleep(float(os.environ.get("FAKE_READY_DELAY") or 0))   # hikd thật: 25–45 giây mới ready
out({"ev": "ready", "ver": "fake-1"})
devs = {}
for line in sys.stdin:
    try:
        q = json.loads(line)
    except ValueError:
        out({"id": 0, "ok": False, "err": -1, "msg": "JSON không hợp lệ"})
        continue
    rec(q)
    op, rid, dev = q.get("op"), q.get("id"), q.get("dev")
    if dev == "slow":
        continue
    if op == "_exit":
        sys.exit(3)
    if op == "_emit":
        out(q["ev"])
        out({"id": rid, "ok": True})
        continue
    if op == "ping":
        out({"id": rid, "ok": True})
        continue
    if op == "login":
        if q.get("pw") == "sai":
            out({"id": rid, "ok": False, "err": 1, "msg": "NET_DVR_PASSWORD_ERROR"})
        elif q.get("host") == "unreach":
            out({"id": rid, "ok": False, "err": 7, "msg": "NET_DVR_NETWORK_FAIL_CONNECT"})
        else:
            devs[dev] = q
            out({"id": rid, "ok": True, "model": "CS-C6N", "serial": "X1", "fw": "V5.3.2", "chans": 1, "start_chan": 1, "disks": 0})
        continue
    if dev not in devs:
        out({"id": rid, "ok": False, "err": -2, "msg": "chưa đăng nhập"})
        continue
    if op == "logout":
        devs.pop(dev, None)
        out({"id": rid, "ok": True})
    elif op == "snap":
        if os.environ.get("FAKE_HIKD_SNAPFAIL"):
            out({"id": rid, "ok": False, "err": 23, "msg": "capture failed"})
        else:
            b = b"\xff\xd8fakejpeg\xff\xd9" * 50
            with open(q["out"], "wb") as f:
                f.write(b)
            out({"id": rid, "ok": True, "bytes": len(b)})
    elif op == "preset" and q.get("act") == "set" and devs[dev].get("user") == "nopreset":   # như Ezviz C6N
        out({"id": rid, "ok": False, "err": 11, "msg": "The data sent to the device is illegal"})
    elif op == "preset" and not 1 <= int(q.get("n") or 0) <= 255:
        out({"id": rid, "ok": False, "err": -1, "msg": "n phải 1..255"})
    else:
        out({"id": rid, "ok": True})
