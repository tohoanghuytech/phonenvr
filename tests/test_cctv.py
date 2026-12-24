import os, sys, json, shutil, tempfile, importlib.util
from datetime import datetime, date, timedelta
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T+"/cameras.json"; m.SET_F = T+"/settings.json"; m.ARCH_F = T+"/arch.json"; m.PTZ_F = T + "/ptz_state.json"
m.REC = T+"/rec"; m.SD_MNT = T+"/sd"; m.SD_DIR = T+"/sd/cctv"; m.LOG = T+"/log"; m.MTX = T
open(T+"/mediamtx.base.yml","w").write("x: 1\n")
m.durations_for = lambda cam, day: {}
def mk(root, cam, day, n, data=b"abc"*1000):
    d=os.path.join(root,cam,day); os.makedirs(d,exist_ok=True); p=os.path.join(d,n); open(p,"wb").write(data); return p
def cams(lst): m.save(m.CAMS_F, lst)
ok = lambda c, msg: print(("PASS " if c else "FAIL ")+msg)
old = (date.today()-timedelta(days=5)).isoformat()

# 1a: chép thành công -> file sang thẻ, xoá bản trong máy
cams([{"id":"a","name":"A","url":"rtsp://x","archive":True,"keep_days":2}])
m.sd_mount = lambda: True; os.makedirs(m.SD_DIR, exist_ok=True)
p = mk(m.REC,"a",old,"01-00-00-000000.mp4")
m.archive()
ok(not os.path.exists(p) and os.path.exists(os.path.join(m.SD_DIR,"a",old,"01-00-00-000000.mp4")), "archive: chép đúng thì chuyển sang thẻ")

# 1b: chép sai -> GIỮ bản trong máy (trước đây bị xoá)
p = mk(m.REC,"a",old,"02-00-00-000000.mp4")
real = m.sha256_file
m.sha256_file = lambda f, drop_cache=False: "bad" if drop_cache else real(f)
m.archive()
ok(os.path.exists(p) and not os.path.exists(os.path.join(m.SD_DIR,"a",old,"02-00-00-000000.mp4")) and not os.path.exists(os.path.join(m.SD_DIR,"a",old,"02-00-00-000000.mp4.part")), "archive: chép sai thì giữ bản trong máy, dọn .part")
ok("còn 1 file" in m.state["archive"], "archive: trạng thái báo còn file chưa chuyển: "+m.state["archive"])
m.sha256_file = real

# 1b2: thẻ ghi sai ngẫu nhiên -> chép lại; lần 2 đúng thì chuyển được
LOGS = []; rlog = m.log; m.log = LOGS.append
n = {"k": 0}
def flaky(f, drop_cache=False):
    if drop_cache:
        n["k"] += 1
        if n["k"] == 1:
            return "bad"
    return real(f)
m.sha256_file = flaky
m.archive()
ok(not os.path.exists(p) and os.path.exists(os.path.join(m.SD_DIR,"a",old,"02-00-00-000000.mp4")) and n["k"] == 2,
   "archive: lần 1 chép sai, chép lại lần 2 đúng thì chuyển thẻ")
ok(any("lần 1/3" in x for x in LOGS) and any("chép lại lần 2 thì đúng" in x for x in LOGS), "log ghi rõ lần sai và lần chép lại đúng")

# 1b3: bộ nhớ trong sắp đầy (force) mà chép mãi vẫn sai -> giữ bản trên thẻ, không mất cả đoạn
p = mk(m.REC,"a",old,"02-30-00-000000.mp4"); LOGS.clear(); n["k"] = 0
m.sha256_file = lambda f, drop_cache=False: (n.__setitem__("k", n["k"]+1) or "bad") if drop_cache else real(f)
m.evict("a", old, [p], "test", force=True)
q = os.path.join(m.SD_DIR,"a",old,"02-30-00-000000.mp4")
ok(not os.path.exists(p) and os.path.exists(q) and not os.path.exists(q+".part") and n["k"] == 3,
   "guard(force): chép 3 lần vẫn sai thì giữ bản trên thẻ (còn hơn xoá)")
ok(any("giữ bản trên thẻ" in x for x in LOGS), "log báo đã giữ bản chép sai trên thẻ")
m.sha256_file = real; m.log = rlog
p = mk(m.REC,"a",old,"02-45-00-000000.mp4")   # cho 1c: một file còn trong máy

# 1c: thiếu thẻ -> giữ; camera tắt lưu thẻ -> xoá; guard (force) -> xoá
m.sd_mount = lambda: False
m.archive(); ok(os.path.exists(p), "archive: không có thẻ thì giữ")
m.evict("a", old, [p], "test", force=True); ok(not os.path.exists(p), "guard(force): không có thẻ thì xoá để còn chỗ ghi")
cams([{"id":"a","name":"A","url":"rtsp://x","archive":False,"keep_days":2}])
p = mk(m.REC,"a",old,"03-00-00-000000.mp4"); m.archive(); ok(not os.path.exists(p), "archive: camera tắt lưu thẻ thì xoá theo số ngày giữ")

# 1d: lỗi I/O khi chép -> giữ
cams([{"id":"a","name":"A","url":"rtsp://x","archive":True,"keep_days":2}]); m.sd_mount = lambda: True
p = mk(m.REC,"a",old,"04-00-00-000000.mp4")
orig = m.shutil.copyfileobj
def boom(*a, **k): raise OSError(5, "I/O error")
m.shutil.copyfileobj = boom; m.archive(); m.shutil.copyfileobj = orig
ok(os.path.exists(p), "archive: lỗi I/O khi chép thì giữ")

# 4: archive_due
m.save(m.SET_F, {"archive_at":"01:00"}); 
if os.path.exists(m.ARCH_F): os.remove(m.ARCH_F)
d0 = datetime.now().replace(hour=0, minute=59); d1 = d0.replace(hour=1, minute=3)
ok(not m.archive_due(d0), "archive_due: trước 01:00 thì chưa chạy")
ok(m.archive_due(d1), "archive_due: 01:03 mà chưa chạy (lỡ phút 01:00) thì vẫn chạy")
m.save(m.ARCH_F, {"last": d1.date().isoformat()}); ok(not m.archive_due(d1.replace(hour=15)), "archive_due: đã chạy hôm nay thì không chạy lại")

# 5: guard bỏ qua khi archive đang giữ store_lock
m.store_lock.acquire(); ok(not m.store_lock.acquire(blocking=False), "store_lock: guard không chạy chồng archive"); m.store_lock.release()
ok(m.archive() is None, "archive: chạy được sau khi khoá được thả")

# 3: reconcile sửa theo trạng thái thật
calls = []
live = {"a": {"record": False}}
def fake(method, path, body=None):
    calls.append((method, path, body)); name = path.rsplit("/",1)[1]
    if method == "GET": return dict(live[name]) if name in live else {"error":"HTTP Error 404: Not Found"}
    if method == "PATCH": live.setdefault(name,{}).update(body); return {}
    if method == "POST": live[name] = dict(body); return {}
    return {}
m.mtx = fake
cams([{"id":"a","name":"A","url":"rtsp://x","schedule":"00:00-24:00"}])
m.reconcile(); ok(live["a"]["record"] is True, "reconcile: MediaMTX đang tắt ghi (đọc lại yml cũ) thì bật lại")
n = len(calls); m.reconcile(); ok(all(c[0]=="GET" for c in calls[n:]), "reconcile: đúng rồi thì không PATCH")
ok("record: true" in open(T+"/mediamtx.yml").read(), "reconcile: viết lại mediamtx.yml khớp thực tế")
live.pop("a"); m.reconcile(); ok("a" in live and live["a"]["record"] is True, "reconcile: mất path thì thêm lại")
live["a"]={"record":False}; m.mtx = lambda *a, **k: {"error":"<urlopen error [Errno 111] Connection refused>"}
m.reconcile(); ok(True, "reconcile: MediaMTX tắt thì bỏ qua, không lỗi")
shutil.rmtree(T)
