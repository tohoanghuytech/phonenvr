# Vùng nhận diện (trường "zones" của camera): worker chỉ giữ ô người có chân nằm trong vùng, lọc trước YOLOX.
# Chạy bằng venv có OpenCV (ảnh giả, không cần PhoneNVR):
#   python tests/test_worker10.py src/worker.py
import os, sys, json, tempfile, importlib.util
from datetime import date
import numpy as np, cv2
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
w.np, w.cv2 = np, cv2
T = tempfile.mkdtemp(); w.META = T + "/meta"; w.REC = T + "/rec"; w.SD_DIR = T + "/sd"; w.LOG = T + "/log"; w.APP = T
w.probe = lambda p: (1920, 1080, True)
rng = np.random.default_rng(5)
BASE = cv2.GaussianBlur(rng.integers(0, 255, (360, 640, 3), np.uint8), (7, 7), 0)
day = date.today().isoformat(); D = f"{w.META}/cam/{day}"

# 1. điểm trong đa giác
SQ = [(0.0, 0.5), (1.0, 0.5), (1.0, 1.0), (0.0, 1.0)]         # nửa dưới khung
TRI = [(0.1, 0.1), (0.5, 0.1), (0.1, 0.5)]
ok(w.in_poly(0.5, 0.75, SQ) and not w.in_poly(0.5, 0.25, SQ), "in_poly: nửa dưới khung")
ok(w.in_poly(0.2, 0.2, TRI) and not w.in_poly(0.45, 0.45, TRI), "in_poly: tam giác (điểm ngoài cạnh huyền)")
L = [(0.1, 0.1), (0.9, 0.1), (0.9, 0.3), (0.3, 0.3), (0.3, 0.9), (0.1, 0.9)]   # hình chữ L (lõm)
ok(w.in_poly(0.2, 0.8, L) and w.in_poly(0.8, 0.2, L) and not w.in_poly(0.6, 0.6, L), "in_poly: đa giác lõm (chữ L)")

# 2. chân người (giữa cạnh dưới ô) quyết định
Z = [SQ]
ok(w.in_zone((300, 100, 340, 200), Z, 640, 360), "đầu ngoài vùng, chân trong vùng (y=200 > 180): giữ")
ok(not w.in_zone((300, 20, 340, 170), Z, 640, 360), "tâm ô và đầu ngoài vùng, chân ngay trên mép vùng (170 < 180): bỏ")
Zt = [[(0.0, 0.0), (1.0, 0.0), (1.0, 0.5), (0.0, 0.5)]]        # nửa trên khung
ok(not w.in_zone((300, 60, 340, 240), Zt, 640, 360), "đầu trong vùng (nửa trên) nhưng chân ở nửa dưới: bỏ")
# ô bị cắt ở mép dưới khung (đứng sát camera): chân ngoài khung -> xét thêm tâm ô
Z6 = [[(0.0, 0.0), (1.0, 0.0), (1.0, 0.6), (0.0, 0.6)]]        # 60% phía trên khung
ok(w.in_zone((300, 60, 360, 359), Z6, 640, 360), "ô chạm mép dưới khung (chân ngoài khung), tâm ô trong vùng: giữ")
ok(not w.in_zone((300, 60, 360, 300), Z6, 640, 360), "ô không chạm mép dưới, tâm trong vùng nhưng chân ngoài vùng: bỏ (không xét tâm)")
Zb = [[(0.0, 0.7), (1.0, 0.7), (1.0, 1.0), (0.0, 1.0)]]        # vùng chạm mép dưới khung
ok(w.in_zone((300, 200, 340, 365), Zb, 640, 360), "ô vượt quá mép dưới (y2 > cao khung): chân kẹp lại trong khung, giữ")
ok(w.in_zone((300, 100, 340, 300), [TRI, SQ], 640, 360), "nhiều vùng: trong một vùng là đủ")
dets = [(300, 100, 340, 200, 0.9), (300, 20, 340, 170, 0.8)]
k, n = w.zone_filter(dets, Z, np.zeros((360, 640, 3), np.uint8))
ok(k == [dets[0]] and n == 1, f"zone_filter: giữ 1, bỏ 1 ({n})")
ok(w.zone_filter(dets, [], np.zeros((360, 640, 3), np.uint8)) == (dets, 0), "không có vùng: giữ nguyên (cả khung)")

# 3. đọc vùng từ cameras.json (không có -> cả khung; dữ liệu hỏng -> bỏ vùng hỏng)
json.dump([{"id": "cam", "url": "rtsp://x", "zones": [[[0, 0.5], [1, 0.5], [1, 1], [0, 1]], [[0, 0], "x"], [[0, 0], [1, 1]]]},
           {"id": "free", "url": "rtsp://y"}], open(T + "/cameras.json", "w"))
ok(w.cam_zones("cam") == [SQ], f"cam_zones: đọc vùng hợp lệ, bỏ vùng hỏng / < 3 điểm ({w.cam_zones('cam')})")
ok(w.cam_zones("free") == [] and w.cam_zones("khong") == [] and w.cam_zones("") == [], "camera không có vùng / không có camera: cả khung")


# 4. find_people: lọc trước YOLOX, đếm số ô bỏ
def frame(i):
    img = BASE.astype(np.int16) + rng.integers(-3, 4, BASE.shape)
    img[:, (i * 7) % 600:(i * 7) % 600 + 30] += 40
    return np.clip(img, 0, 255).astype(np.uint8)


class FakeVer:
    def __init__(self):
        self.calls = 0

    def people(self, img, min_score=0.1):
        self.calls += 1
        return [(b[0], b[1], b[2], b[3], 0.9) for b in (IN, OUT)]


IN = (400, 200, 440, 330)          # chân y=330 trong nửa dưới
OUT = (100, 20, 140, 150)          # chân y=150 ngoài vùng


def run(name, cam, dets, ver=None, skip=False):
    fr = [(100.0 + 4 * i, frame(i)) for i in range(40)]
    seq = iter([dets(i) for i in range(40)])

    class Det:
        n = 0

        def detect(self, img):
            Det.n += 1
            return next(seq)
    w.keyframes = lambda p, vw, vh: iter(fr)
    w.SKIP["on"] = skip
    r = w.find_people("x", Det(), cam, name, (D, name[:-4]), ver)[0]
    w.SKIP["on"] = False
    return r


dd = lambda i: ([IN + (0.55,)] if 5 <= i <= 7 else []) + ([OUT + (0.55,)] if 20 <= i <= 22 else [])
r0 = run("08-00-00-0.mp4", "free", dd)
ok(len(r0["people"]) == 2 and "outzone" not in r0, f"camera không có vùng: 2 lần có người như cũ, không có outzone ({r0['people']})")
v = FakeVer()
r = run("10-00-00-0.mp4", "cam", dd, v)
ok(r["people"] == [r0["people"][0]], f"có vùng: chỉ còn lần người trong vùng ({r['people']})")
ok(r["outzone"] == 3, f"đếm số ô bỏ vì ngoài vùng: 3 khung x 1 ô ({r['outzone']})")
ok(v.calls == 1, f"YOLOX chỉ xác minh lần trong vùng, không tốn cho người ngoài vùng ({v.calls} lần gọi)")
ok(len(r.get("shots", [])) == 1, f"ảnh sự kiện chỉ của lần trong vùng ({r.get('shots')})")
r = run("12-00-00-0.mp4", "cam", lambda i: [OUT + (0.9,)] if 10 <= i <= 30 else [])
ok(r["people"] == [] and r["outzone"] == 21 and not r.get("shots"), f"chỉ có người ngoài vùng: không có sự kiện, không ảnh ({r['outzone']})")
# lần chạy có bỏ qua NanoDet cho khung y hệt: kết quả dùng lại cũng được lọc
fr_same = frame(0)
w.keyframes = lambda p, vw, vh: iter([(100.0 + 4 * i, fr_same) for i in range(10)])


class Det1:
    def detect(self, img):
        return [OUT + (0.9,), IN + (0.9,)]
w.SKIP["on"] = True
r = w.find_people("x", Det1(), "cam", "14-00-00-0.mp4", (D, "14-00-00-0"), None)[0]
w.SKIP["on"] = False
ok(r["skipped"] > 0 and r["outzone"] == 10 and len(r["people"]) == 1, f"khung y hệt (dùng lại kết quả NanoDet): vẫn lọc vùng ({r['skipped']} bỏ qua, {r['outzone']} ô ngoài vùng)")

# 5. process ghi outzone vào kết quả + log
w.find_people = lambda *a, **k: ({"people": [[1.0, 5.0]], "frames": 3, "skipped": 0, "rejected": 0, "outzone": 4}, False)
os.makedirs(f"{w.REC}/cam/{day}", exist_ok=True)
w.process(None, "cam", day, f"{w.REC}/cam/{day}/16-00-00-0.mp4")
m = json.load(open(w.meta_file("cam", day)))
ok(m["16-00-00-0.mp4"]["outzone"] == 4, "process: lưu outzone trong dữ liệu quét")
ok("bỏ 4 ô người ngoài vùng" in open(w.LOG).read(), "log có số ô ngoài vùng")
os.system(f"rm -rf {T}")
