# Xác minh lại bằng YOLOX những lần "có người" NanoDet không chắc. Chạy trên PhoneNVR (venv có OpenCV):
#   /opt/phonenvr/venv/bin/python tests/test_worker8.py /opt/phonenvr/worker.py [/opt/phonenvr/models/yolox_s.onnx]
import os, sys, tempfile, importlib.util
from datetime import date
import numpy as np, cv2
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
w.np, w.cv2 = np, cv2
T = tempfile.mkdtemp(); w.META = T + "/meta"; w.REC = T + "/rec"; w.SD_DIR = T + "/sd"; w.LOG = T + "/log"
w.probe = lambda p: (1920, 1080, True)
rng = np.random.default_rng(3)
BASE = cv2.GaussianBlur(rng.integers(0, 255, (360, 640, 3), np.uint8), (7, 7), 0)
day = date.today().isoformat(); D = f"{w.META}/cam/{day}"
A = (100, 100, 140, 220)          # một "vật" NanoDet nhận nhầm
B = (400, 80, 450, 240)           # một người thật


def frame(i):
    img = BASE.astype(np.int16) + rng.integers(-3, 4, BASE.shape)
    img[:, (i * 7) % 600:(i * 7) % 600 + 30] += 40         # cảnh đổi mỗi khung: không bị bỏ qua NanoDet
    return np.clip(img, 0, 255).astype(np.uint8)


class FakeVer:
    """YOLOX giả: chỉ thấy người ở chỗ B."""
    def __init__(self):
        self.calls = 0

    def people(self, img, min_score=0.1):
        self.calls += 1
        assert img.shape == (360, 640, 3), img.shape
        return [(B[0] + 2, B[1] + 3, B[2] - 1, B[3] + 2, 0.8), (500, 300, 520, 330, 0.15)]


def run(name, dets, ver):
    # các lượt cách nhau > 50 phút (CTX_SPAN): không có ảnh nền đoạn bên cạnh -> bộ lọc bóng ma không xen vào
    fr = [(100.0 + 4 * i, frame(i)) for i in range(40)]
    seq = iter([dets(i) for i in range(40)])

    class Det:
        def detect(self, img): return next(seq)
    w.keyframes = lambda p, vw, vh: iter(fr)
    return w.find_people("x", Det(), "", name, (D, name[:-4]), ver)[0]


# khung 5-7: vật A (điểm 0,55, không chắc); khung 20-22: người B (0,58); khung 30-31: người điểm cao 0,85 ở chỗ A
dets = lambda i: ([A + (0.55,)] if 5 <= i <= 7 else []) + ([B + (0.58,)] if 20 <= i <= 22 else []) + \
                 ([A + (0.85,)] if 30 <= i <= 31 else [])
r0 = run("08-00-00-0.mp4", dets, None)
ok(len(r0["people"]) == 3 and r0["rejected"] == 0, f"không có YOLOX: giữ cả 3 lần như cũ ({r0['people']})")
v = FakeVer()
r = run("10-00-00-0.mp4", dets, v)
ok(r["people"] == [r0["people"][1], r0["people"][2]], f"YOLOX không thấy người ở chỗ vật A -> bỏ lần đó ({r['people']})")
ok(r["rejected"] == 1, f"đếm số lần bị bỏ ({r['rejected']})")
ok(v.calls == 2, f"chỉ xác minh lần không chắc (2 lần < {w.VERIFY_BELOW}), lần điểm cao 0,85 thì không ({v.calls} lần gọi)")
ok(len(r.get("shots", [])) == 2, f"ảnh sự kiện chỉ còn của 2 lần giữ lại ({r.get('shots')})")
# YOLOX có thấy người nhưng điểm thấp (< VERIFY_MIN) ở chỗ A -> vẫn bỏ
class LowVer(FakeVer):
    def people(self, img, min_score=0.1):
        self.calls += 1
        return [(A[0], A[1], A[2], A[3], 0.15)]
r = run("12-00-00-0.mp4", lambda i: [A + (0.55,)] if 5 <= i <= 7 else [], LowVer())
ok(r["people"] == [] and r["rejected"] == 1, f"YOLOX điểm thấp (0,15 < {w.VERIFY_MIN}): bỏ ({r['people']})")
# trùng chỗ quá ít (IoU < 0,3) -> không tính là xác nhận
class FarVer(FakeVer):
    def people(self, img, min_score=0.1):
        return [(A[0] + 35, A[1], A[2] + 35, A[3], 0.9)]
ok(w.iou((A[0] + 35, A[1], A[2] + 35, A[3]), A) < w.VERIFY_IOU, "dựng ô lệch chỗ có IoU < ngưỡng")
r = run("14-00-00-0.mp4", lambda i: [A + (0.55,)] if 5 <= i <= 7 else [], FarVer())
ok(r["people"] == [], f"người YOLOX thấy ở chỗ khác: không xác nhận ô của NanoDet ({r['people']})")
ok("YOLOX bỏ" not in (open(w.LOG).read() if os.path.exists(w.LOG) else ""), "find_people không tự ghi log (log ở process)")
ok(w.confirmed(FakeVer(), frame(0), [B]) and not w.confirmed(FakeVer(), frame(0), [A]), "confirmed(): đúng chỗ thì có, sai chỗ thì không")

# YOLOX thật (nếu có file mô hình): chạy được, ảnh không có người thì không ra người điểm cao
model = sys.argv[2] if len(sys.argv) > 2 else w.VERIFY_MODEL
if os.path.exists(model):
    real = w.Verifier(model)
    ppl = real.people(BASE)
    ok(isinstance(ppl, list) and all(len(p) == 5 for p in ppl), f"YOLOX thật chạy được ({len(ppl)} ô >= 0,1)")
    ok(not any(p[4] >= w.VERIFY_MIN for p in ppl), f"ảnh hoa văn ngẫu nhiên: không có người >= {w.VERIFY_MIN}")
    tall = real.people(np.zeros((720, 1280, 3), np.uint8))
    ok(isinstance(tall, list), "ảnh 16:9 bất kỳ cỡ nào cũng chạy (tự co về 640)")
else:
    print(f"(không có {model}: bỏ phần YOLOX thật)")
os.system(f"rm -rf {T}")
