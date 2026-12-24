# Bỏ qua NanoDet cho khung y hệt khung vừa nhận diện (dùng lại kết quả). Chạy trên PhoneNVR (venv có OpenCV):
#   /opt/phonenvr/venv/bin/python tests/test_worker7.py /opt/phonenvr/worker.py
import os, sys, tempfile, importlib.util
from datetime import date
import numpy as np, cv2
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
w.np, w.cv2 = np, cv2
T = tempfile.mkdtemp(); w.META = T + "/meta"; w.REC = T + "/rec"; w.SD_DIR = T + "/sd"; w.LOG = T + "/log"
w.probe = lambda p: (1920, 1080, True)
rng = np.random.default_rng(7)
BASE = cv2.GaussianBlur(rng.integers(0, 255, (360, 640, 3), np.uint8), (7, 7), 0)
day = date.today().isoformat(); D = f"{w.META}/cam/{day}"


def frame(bright=0, patch=None, noise=4):
    img = BASE.astype(np.int16) + rng.integers(-noise, noise + 1, BASE.shape) + bright
    if patch:
        x, y, pw, ph = patch
        img[y:y + ph, x:x + pw] = 230
    return np.clip(img, 0, 255).astype(np.uint8)


def small(img):
    return cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (w.GW, 90), interpolation=cv2.INTER_AREA)


ok(w.SKIP["on"] is False, "mặc định tắt (main() mới bật)")
ref = small(frame())
ok(w.same_view(small(frame()), ref), "nhiễu cảm biến nhỏ: coi là y hệt")
ok(w.same_view(small(frame(bright=25)), ref), "cả ảnh sáng lên (mây, đèn): vẫn y hệt (đã bù độ sáng)")
ok(not w.same_view(small(frame(patch=(300, 150, 20, 40))), ref), "người nhỏ 20x40 px (ảnh 640x360) xuất hiện: khác")
ok(not w.same_view(small(frame(patch=(0, 0, 640, 360))), ref), "đổi cả cảnh (bật đèn hồng ngoại): khác")
ok(w.same_view(small(frame(noise=40)), ref), "nhiễu hạt mạnh (đêm, hồng ngoại): thu nhỏ 4 lần thì tự triệt tiêu -> vẫn y hệt")


def run(name, frames, dets):
    calls = []

    class Det:
        def detect(self, img):
            calls.append(1)
            return dets(len(calls) - 1)
    fr = [(100.0 + 4 * i, f) for i, f in enumerate(frames)]
    w.keyframes = lambda p, vw, vh: iter(fr)
    res = w.find_people("x", Det(), "cam", name, (D, name[:-4]))[0]
    return res, len(calls)


w.SKIP["on"] = True
# cảnh tĩnh 24 khung: chỉ nhận diện mỗi SKIP_MAX+1 khung một lần
r, n = run("08-00-00-0.mp4", [frame() for _ in range(24)], lambda k: [])
ok(n == 3 and r["skipped"] == 21 and r["frames"] == 24, f"cảnh tĩnh: NanoDet chạy {n}/24 khung, bỏ qua {r['skipped']}")
# người đi ngang (mỗi khung một chỗ): khung nào cũng nhận diện
walk = [frame(patch=(40 + 25 * i, 150, 30, 80)) for i in range(20)]
r, n = run("08-15-00-0.mp4", walk, lambda k: [(40 + 25 * k, 150, 70 + 25 * k, 230, 0.8)])
ok(n == 20 and r["skipped"] == 0, f"người đi qua: nhận diện đủ 20/20 khung (bỏ {r['skipped']})")
ok(r["people"] and r["people"][0][0] == 0.0, f"người đi qua có trong kết quả: {r['people']}")
# người đứng yên (khung y hệt): dùng lại ô người của lần nhận diện -> không mất khoảng có người
still = [frame(patch=(300, 150, 30, 80)) for _ in range(16)]
box = (300, 150, 330, 230, 0.9)
r, n = run("08-30-00-0.mp4", [frame() for _ in range(4)] + still + [frame() for _ in range(4)],
           lambda k: [box] if 1 <= k <= 2 else [])
ok(n <= 6, f"người đứng yên: NanoDet chỉ chạy {n} lần cho 24 khung")
ok(r["people"] and r["people"][0][0] <= 16.0 and r["people"][0][1] >= 76.0, f"người đứng yên vẫn có đủ thời gian: {r['people']}")
log = open(w.LOG).read() if os.path.exists(w.LOG) else ""
ok(r["skipped"] > 0, f"kết quả ghi số khung bỏ qua ({r['skipped']})")
# tắt: chạy mọi khung như trước
w.SKIP["on"] = False
r, n = run("08-45-00-0.mp4", [frame() for _ in range(10)], lambda k: [])
ok(n == 10 and r["skipped"] == 0, f"tắt: nhận diện mọi khung ({n}/10)")
os.system(f"rm -rf {T}")
