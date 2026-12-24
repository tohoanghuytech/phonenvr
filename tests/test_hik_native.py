"""Chọn bản hikd (android / qemu) + dự phòng. Không cần root: "chroot" giả trong PATH, hikd giả là script shell.
python3 tests/test_hik_native.py src/cctv.py"""
import json, os, shlex, sys, tempfile, time, importlib.util
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.PTZ_F = T + "/ptz_state.json"
FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_hikd.py")
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)


def wait(f, t=5.0):
    t0 = time.time()
    while time.time() - t0 < t:
        if f():
            return True
        time.sleep(0.02)
    return False


def lg():
    return open(m.LOG).read() if os.path.exists(m.LOG) else ""


def put(path, text, mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


ADEF, DDEF = (m.HIK_AROOT, m.HIK_ADIR), m.HIK_DIR
ok(ADEF == ("/proc/1/root", "/data/local/phonenvr-hik") and m.HIK_NATIVE_FAILS == 2, "mặc định: gốc Android, thư mục hikd arm64, 2 lần thì bỏ")

# ---- lệnh bản android ----
cmd = m.hik_native_cmd()
ok(cmd == ["chroot", "/proc/1/root", "/system/bin/sh", "-c",
           "cd /data/local/phonenvr-hik && LD_LIBRARY_PATH=/data/local/phonenvr-hik exec ./hikd"], "lệnh android: chroot, cd, LD_LIBRARY_PATH, exec: " + cmd[-1])
m.HIK_ADIR = "/data/co dau cach/it's"
sc = m.hik_native_cmd()[-1]
ok(shlex.split(sc) == ["cd", m.HIK_ADIR, "&&", "LD_LIBRARY_PATH=" + m.HIK_ADIR, "exec", "./hikd"], "đường dẫn có dấu cách/nháy được trích dẫn đúng: " + sc)

# ---- môi trường giả: AROOT rỗng, ADIR là thư mục tạm (tên có dấu cách), "chroot" giả bỏ đối số gốc ----
BIN, ADIR, QDIR = T + "/bin", T + "/android dir", T + "/qemu"
PIDS = T + "/native.log"
put(BIN + "/chroot", '#!/bin/sh\nshift; shift\nexec /bin/sh "$@"\n')
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]
m.HIK_AROOT, m.HIK_ADIR, m.HIK_DIR = "", ADIR, QDIR
m.HIK_QEMU = sys.executable                       # "qemu" có sẵn
m.hik_cmd = lambda: [sys.executable, FAKE]        # bản qemu giả
m.HIK_BACK0, m.HIK_BACKMAX = 0.05, 0.1


def native(mode):
    """hikd android giả: ok | die (chết trước ready) | hang (không bao giờ ready)."""
    run = {"ok": f"exec {shlex.quote(sys.executable)} {shlex.quote(FAKE)}", "die": "exit 9", "hang": "exec sleep 30"}[mode]
    put(ADIR + "/hikd", f'#!/bin/sh\necho "$$|$LD_LIBRARY_PATH|$PWD" >> {shlex.quote(PIDS)}\n{run}\n')


def runs():
    return [x.rstrip("\n").split("|") for x in open(PIDS)] if os.path.exists(PIDS) else []


def fresh():
    m.HIK.stop("test")
    m.HIK = m.Hik()
    for f in (PIDS, m.LOG):
        if os.path.exists(f):
            os.remove(f)


def start():
    m.HIK.next_start = 0
    r = m.HIK.start()
    return r[0], m.HIK.proc


def die_once():
    """Bật, chờ tiến trình chết và được xử lý."""
    good, p = start()
    return good and wait(lambda: m.HIK.proc is None and "hikd: chết" in lg())


# ---- không có bản nào ----
u, why = m.hik_usable()
ok(not u and "chưa cài" in why and ADIR + "/hikd" in why and QDIR + "/hikd" in why, "không có bản nào: lỗi nêu cả hai đường dẫn: " + why)
ok(m.HIK.start()[0] is False and not m.HIK.alive(), "không có bản nào: không bật")

# ---- chỉ có qemu ----
put(QDIR + "/hikd", "x"); os.makedirs(QDIR + "/lib")
good, p = start()
ok(good and not p.native and p.rdy.wait(5) and "bản qemu)" in lg() and not runs(), "không có file android: chạy bản qemu")
fresh()

# ---- chỉ có android ----
os.rename(QDIR, QDIR + ".off")
native("ok")
ok(m.hik_usable() == (True, ""), "chỉ có bản android: dùng được")
good, p = start()
ok(good and p.native and p.rdy.wait(5) and p.was_ready and f"pid {p.pid}, bản android)" in lg(), "có file android: chạy bản android")
r = runs()
ok(r and r[0] == [str(p.pid), ADIR, ADIR], "exec: PID của Popen là hikd, LD_LIBRARY_PATH và cwd đúng: " + str(r))
ok(m.HIK.req("ping").get("ok"), "bản android trả lời lệnh")

# ảnh: hikd ghi vào HIK_ADIR (phía Android), cctv.py chuyển về thư mục ảnh
ok(m.HIK.req("login", dev="c", host="h", port=1, user="u", pw="p").get("ok"), "(đăng nhập giả)")
out = T + "/shot.jpg"
r = m.HIK.req("snap", dev="c", out=out, q=2)
ok(r.get("ok") and os.path.getsize(out) > 100 and not [f for f in os.listdir(ADIR) if f.startswith(".snap-")], "snap bản android: ảnh về đúng chỗ, không còn file tạm")
os.environ["FAKE_HIKD_SNAPFAIL"] = "1"
fresh(); start(); m.HIK.req("login", dev="c", host="h", port=1, user="u", pw="p")
r = m.HIK.req("snap", dev="c", out=T + "/shot2.jpg", q=2)
ok(not r.get("ok") and r.get("err") == 23 and not os.path.exists(T + "/shot2.jpg"), "snap lỗi: giữ mã lỗi SDK, không tạo file")
os.environ.pop("FAKE_HIKD_SNAPFAIL")
fresh()

# ---- dự phòng ----
os.rename(QDIR + ".off", QDIR)
native("die")
ok(die_once() and not m.HIK.no_native and m.HIK.nfails == 1, "android chết trước ready lần 1: chưa bỏ")
os.remove(m.LOG)
ok(die_once() and wait(lambda: m.HIK.no_native) and "bản Android không chạy được, quay về bản qemu" in lg() and len(runs()) == 2, "lần 2 liền: quay về qemu, ghi log")
good, p = start()
ok(good and not p.native and p.rdy.wait(5) and p.was_ready and len(runs()) == 2 and "bản qemu)" in lg(), "sau đó chạy bản qemu (dù file android còn)")
fresh()

# ready rồi chết: không tính, và xoá bộ đếm
native("die"); die_once()
ok(m.HIK.nfails == 1, "(1 lần hỏng)")
native("ok"); os.remove(m.LOG)
good, p = start()
ok(good and p.rdy.wait(5) and m.HIK.nfails == 0, "android ready: đếm lại từ 0")
p.kill()
ok(wait(lambda: m.HIK.proc is None) and m.HIK.nfails == 0 and not m.HIK.no_native, "đã ready rồi chết 1 lần: chưa bỏ, không tính vào bộ đếm trước ready")
native("die"); os.remove(m.LOG)
ok(die_once() and m.HIK.nfails == 1 and not m.HIK.no_native, "hỏng 1 lần sau đó: chưa bỏ")
fresh()

# lần nào cũng ready rồi mới chết (vd chết lúc đăng nhập): 3 lần trong 1 giờ -> qemu
def crash():
    if os.path.exists(m.LOG):
        os.remove(m.LOG)
    good, p = start()
    if not (good and p.native and p.rdy.wait(5) and p.was_ready):
        return False
    n = len(m.HIK.ncrash)
    p.kill()
    return wait(lambda: m.HIK.proc is None and "hikd: chết" in lg() and (len(m.HIK.ncrash) != n or m.HIK.no_native))


native("ok")
ok(crash() and not m.HIK.no_native, "ready rồi chết lần 1: vẫn bản android")
ok(crash() and not m.HIK.no_native, "ready rồi chết lần 2: vẫn bản android")
ok(crash() and wait(lambda: m.HIK.no_native) and wait(lambda: "bản Android chết 3 lần trong 60 phút, quay về bản qemu" in lg()), "lần 3: quay về qemu, ghi log")
good, p = start()
ok(good and not p.native and p.rdy.wait(5) and p.was_ready and m.HIK.req("ping").get("ok"), "sau đó bản qemu chạy và trả lời lệnh")
p.kill(); wait(lambda: m.HIK.proc is None); time.sleep(0.1)
ok(len(m.HIK.ncrash) == 3, "bản qemu chết: không tính cho bản android")
fresh()
crash(); m.HIK.ncrash = [time.time() - 3700, time.time() - 3650]
start()[1].rdy.wait(5); m.HIK.proc.kill()
ok(wait(lambda: len(m.HIK.ncrash) == 1) and not m.HIK.no_native, "các lần chết cũ hơn 1 giờ: không tính")
fresh()
for _ in range(4):
    start()[1].rdy.wait(5); m.HIK.stop("thử")
time.sleep(0.2)
ok(not m.HIK.ncrash and not m.HIK.no_native, "tắt chủ động nhiều lần: không tính")
fresh()

# tắt chủ động lúc chưa ready: không tính
native("hang"); start(); m.HIK.stop("thử")
time.sleep(0.2)
ok(m.HIK.nfails == 0, "tắt chủ động trước ready: không tính")
fresh()

# treo không ready: quá HIK_READY_WAIT thì giết, 2 lần -> qemu
m.HIK_READY_WAIT = 0.4
native("hang")
for n in (1, 2):
    start()
    ok(wait(lambda: m.HIK.proc is None) and wait(lambda: m.HIK.nfails == n), f"android treo lần {n}: bị dừng, tính một lần hỏng")
ok(m.HIK.no_native and "không sẵn sàng sau 0.4 giây" in lg(), "treo 2 lần: quay về qemu")
m.HIK_READY_WAIT = 90
fresh()

# không có qemu: cứ thử lại android, chờ tăng dần
os.rename(QDIR, QDIR + ".off")
native("die")
for _ in range(3):
    if os.path.exists(m.LOG):
        os.remove(m.LOG)
    die_once()
good, p = start()
ok(m.HIK.nfails >= 3 and not m.HIK.no_native and good and p.native and m.HIK.fails >= 3, "không có qemu: vẫn thử lại bản android")
fresh(); native("ok")
ok(all([crash() for _ in range(4)]) and not m.HIK.no_native, "không có qemu, ready rồi chết 4 lần: vẫn thử lại bản android")
m.HIK.stop("thử")
