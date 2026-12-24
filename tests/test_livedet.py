# Phát hiện người trực tiếp (livedet.py): cổng chuyển động, ô người phải có chuyển động bên trong, vùng nhận diện,
# YOLOX xác minh, khoảng cách giữa 2 ảnh, lưu ảnh + index (dạng kho ảnh chuyển động), danh sách camera từ cctv.py,
# và (có ffmpeg) chạy ống giải mã thật trên một clip giả bằng CPU.
# Chạy bằng venv có OpenCV (ảnh giả, không cần PhoneNVR):  python tests/test_livedet.py src/livedet.py
import os, sys, json, time, tempfile, threading, importlib.util, subprocess, shutil
from datetime import datetime
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[1])))
spec = importlib.util.spec_from_file_location("livedet", sys.argv[1]); L = importlib.util.module_from_spec(spec); spec.loader.exec_module(L)
wk = L.wk
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
wk.np, wk.cv2 = np, cv2
T = tempfile.mkdtemp(); wk.META = T + "/meta"; wk.LOG = T + "/log"; wk.APP = T
L.SNAPS = T + "/snaps"; L.WANT_F = T + "/want.json"; L.STATE_F = T + "/state.json"
json.dump([{"id": "cam", "url": "rtsp://x"}, {"id": "zc", "url": "rtsp://y", "zones": [[[0, 0.5], [1, 0.5], [1, 1], [0, 1]]]}],
          open(T + "/cameras.json", "w"))
rng = np.random.default_rng(7)
BASE = cv2.GaussianBlur(rng.integers(0, 255, (360, 640, 3), np.uint8), (7, 7), 0)


def frame(x=None, y=60, h=200):
    """Khung nền + (tuỳ) một "người" là khối sáng tại x."""
    img = BASE.copy()
    if x is not None:
        img[y:y + h, x:x + 60] = 230
    return img


class Det:
    """NanoDet giả: trả ô quanh khối sáng (nếu có) với điểm đặt sẵn; đếm số lần gọi."""
    def __init__(self, score=0.9, fixed=None):
        self.score, self.fixed, self.calls = score, fixed, 0

    def detect(self, img):
        self.calls += 1
        if self.fixed:
            return [self.fixed]
        m = (img[:, :, 0] == 230)
        if not m.any():
            return []
        ys, xs = np.nonzero(m)
        return [(float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()), self.score)]


class Ver:
    def __init__(self, yes):
        self.yes, self.calls = yes, 0

    def people(self, img, min_score=0.1):
        self.calls += 1
        m = (img[:, :, 0] == 230)
        if not self.yes or not m.any():
            return []
        ys, xs = np.nonzero(m)
        return [(float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()), 0.8)]


def run(cam, seq, det, ver=None, t0=1000.0, dt=0.5):
    out = []
    for i, img in enumerate(seq):
        r = L.check(cam, img, det, ver, now=t0 + i * dt)
        if r:
            out.append((i, r))
    return out


# 1. khung đứng yên: không chạy NanoDet
d = Det(); cam = L.Cam({"id": "cam", "gap": 10})
ok(run(cam, [frame()] * 10, d) == [] and d.calls == 0, f"cảnh tĩnh: không chạy NanoDet ({d.calls} lần)")

# 2. người đi qua: có chuyển động -> NanoDet (tối đa 1 lần/giây), một ảnh, rồi chờ khoảng cách
d = Det(); cam = L.Cam({"id": "cam", "gap": 10})
seq = [frame()] + [frame(40 + 25 * i) for i in range(20)]
ev = run(cam, seq, d)
ok(len(ev) == 1 and ev[0][0] == 1, f"người đi qua: 1 lần có người ở khung đầu tiên có chuyển động ({[e[0] for e in ev]})")
ok(d.calls <= 11, f"NanoDet tối đa ~1 lần/giây ở 2 khung/giây ({d.calls} lần / 20 khung)")
ev2 = run(cam, [frame(40 + 25 * i) for i in range(20, 24)], d, t0=1000 + 21 * 0.5 + 10)
ok(len(ev2) == 1, "sau khoảng cách 10 giây: ảnh tiếp theo")

# 3. vật đứng yên bị NanoDet nhận nhầm, chuyển động ở CHỖ KHÁC: không báo
d = Det(fixed=(500.0, 50.0, 560.0, 250.0, 0.9)); cam = L.Cam({"id": "cam", "gap": 3})
seq = [frame()] + [frame(40 + 10 * (i % 2), 200, 60) for i in range(10)]   # khối nhỏ lắc ở bên trái
ok(run(cam, seq, d) == [] and d.calls > 0, f"ô nhầm không có chuyển động bên trong: bỏ (NanoDet chạy {d.calls} lần)")

# 4. vùng nhận diện: chân ngoài vùng (nửa dưới) -> bỏ
d = Det(); cam = L.Cam({"id": "zc", "gap": 3})
seq = [frame()] + [frame(40 + 25 * i, 20, 120) for i in range(8)]          # người ở nửa trên (chân y=140 < 180)
ok(run(cam, seq, d) == [], "chân ngoài vùng nhận diện: bỏ")
seq = [frame()] + [frame(40 + 25 * i, 100, 200) for i in range(8)]         # chân y=300: trong vùng
ok(len(run(L.Cam({"id": "zc", "gap": 3}), seq, Det())) >= 1, "chân trong vùng: báo")

# 5. YOLOX: điểm thấp phải được xác minh
seq = [frame()] + [frame(40 + 25 * i) for i in range(6)]
v = Ver(False)
ok(run(L.Cam({"id": "cam", "gap": 3}), seq, Det(score=0.55), v) == [] and v.calls >= 1, "điểm 0,55 + YOLOX không thấy: bỏ")
v = Ver(True)
ok(len(run(L.Cam({"id": "cam", "gap": 3}), seq, Det(score=0.55), v)) >= 1, "điểm 0,55 + YOLOX thấy: báo")
v = Ver(False)
ok(len(run(L.Cam({"id": "cam", "gap": 3}), seq, Det(score=0.9), v)) >= 1 and v.calls == 0, "điểm 0,9: không cần YOLOX")

# 6. đổi sáng toàn khung (đèn hồng ngoại bật): không tính là chuyển động
d = Det(); cam = L.Cam({"id": "cam", "gap": 3})
br = [np.clip(BASE.astype(np.int16) + k * 30, 0, 255).astype(np.uint8) for k in range(4)]
run(cam, br, d)
ok(d.calls == 0, f"cả khung sáng lên đều: không chạy NanoDet ({d.calls})")

# 7. lưu ảnh + index
now = time.time()
f = L.store("cam", frame(100), [(100.0, 60.0, 160.0, 260.0, 0.88)], now)
day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
idx = json.load(open(f"{L.SNAPS}/cam/{day}/index.json"))
ok(f and os.path.exists(f"{L.SNAPS}/cam/{day}/{f}") and idx[-1] == {"t": int(now), "f": f, "p": 1, "s": 0.88}, f"lưu ảnh + index: {idx[-1]}")
f2 = L.store("cam", frame(100), [(100.0, 60.0, 160.0, 260.0, 0.7)], now)
ok(f2 != f and f2.startswith(f[:6] + "_"), f"trùng giây: thêm hậu tố ({f2})")
im = cv2.imread(f"{L.SNAPS}/cam/{day}/{f}")
ok(im is not None and im.shape[1] == 640, "ảnh đọc được, rộng 640")
L.DAY_MAX = 2
ok(L.store("cam", frame(100), [(1, 1, 5, 5, 0.9)], now) is None, "đủ ảnh trong ngày: ngừng lưu")
L.DAY_MAX = 3000

# 8. danh sách camera từ cctv.py: quá hạn / khung giờ
json.dump({"t": time.time(), "cams": [{"id": "a", "path": "a_alt", "hours": ""}, {"id": "b", "path": "b", "hours": "00:00-00:01"},
                                       {"id": "c", "path": ""}]}, open(L.WANT_F, "w"))
w = L.wanted(now=datetime(2026, 12, 22, 12, 0).timestamp())
ok(set(w) == {"a"}, f"wanted: đúng khung giờ, bỏ mục thiếu path ({sorted(w)})")
json.dump({"t": time.time() - 3600, "cams": [{"id": "a", "path": "a_alt"}]}, open(L.WANT_F, "w"))
ok(L.wanted() == {}, "danh sách cũ 1 giờ (cctv.py chết): không theo dõi gì")
ok(L.in_hours("22:00-06:00", datetime(2026, 1, 1, 23, 0)) and L.in_hours("22:00-06:00", datetime(2026, 1, 1, 5, 0))
   and not L.in_hours("22:00-06:00", datetime(2026, 1, 1, 12, 0)), "khung giờ qua nửa đêm")

# 9. ống giải mã thật (CPU) trên clip giả: ra ~2 khung/giây đúng cỡ
if shutil.which("ffmpeg"):
    clip = T + "/c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10", "-t", "5", "-c:v", "libx264",
                    "-preset", "ultrafast", "-pix_fmt", "yuv420p", clip], check=True)
    stop = threading.Event()
    got = [img.shape for _, img in L.frames("x", ("h264", 640, 360, "yuv420p"), stop, hw=False, src=clip)]
    ok(8 <= len(got) <= 12 and all(s == (360, 640, 3) for s in got), f"ống giải mã: {len(got)} khung / 5 giây, cỡ {got[0] if got else None}")
    stop.set()
    got = list(L.frames("x", ("h264", 640, 360, "yuv420p"), stop, hw=False, src=clip))
    ok(got == [], "stop đã đặt: không ra khung, dừng ngay")
else:
    print("(bỏ qua ống giải mã: thiếu ffmpeg)")
