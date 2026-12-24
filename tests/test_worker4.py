import os, sys, tempfile, importlib.util
from datetime import date
import numpy as np, cv2
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
w.np, w.cv2 = np, cv2
T = tempfile.mkdtemp(); w.META = T + "/meta"; w.REC = T + "/rec"; w.SD_DIR = T + "/sd"; w.LOG = T + "/log"
w.probe = lambda p: (1920, 1080, True)
rng = np.random.default_rng(5)
BASE = cv2.GaussianBlur(rng.integers(0, 255, (360, 640, 3), np.uint8), (7, 7), 0)   # cảnh cố định có hoa văn
CLOTH = (430, 100, 470, 200)          # quần áo treo: là một phần của cảnh, lúc được lúc không bị nhận là người
SIT = (100, 200, 160, 340)            # người ngồi yên ở đoạn B (2/3 thời gian -> thành nền của đoạn B)
day = date.today().isoformat(); D = f"{w.META}/cam/{day}"


def frame(i, n, sit=False, walk=False, bright=0):
    img = BASE.astype(np.int16) + rng.integers(-4, 5, BASE.shape) + bright
    if sit and i < n * 2 // 3:
        img[SIT[1]:SIT[3], SIT[0]:SIT[2]] = 40 + (i % 3)        # người: khác hẳn cảnh
    if walk and 15 <= i <= 30:
        x = 250 + i * 4
        img[150:300, x:x + 50] = 220
    return np.clip(img, 0, 255).astype(np.uint8)


def run(name, n, dets, **kw):
    fr = [(100.0 + 2 * i, frame(i, n, **kw)) for i in range(n)]
    seq = iter([dets(i) for i in range(n)])

    class Det:
        def detect(self, img): return next(seq)
    w.keyframes = lambda p, vw, vh: iter(fr)
    w.GHOST_LOG = []
    return w.find_people("x", Det(), "cam", name, (D, name[:-4]))[0]


cloth = lambda i: [CLOTH + (0.53,)] if i % 9 == 4 else []
# đoạn đầu tiên: chưa có ảnh nền đoạn bên cạnh -> chưa lọc bóng ma (giữ lại cho chắc)
r = run("08-00-00-0.mp4", 60, cloth)
ok(len(r["people"]) > 0 and r["ghost"] == 0 and r["ctx"] == 0, f"chưa có đoạn bên cạnh: không lọc {r['people']} ghost={r['ghost']}")
ok(os.path.exists(f"{D}/08-00-00-0-bg.png"), "lưu ảnh nền của đoạn")
# đoạn sau (sáng hơn 25 mức: vẫn nhận ra là cùng cảnh): quần áo bị bỏ, người ngồi yên và người đi qua được giữ
dB = lambda i: cloth(i) + ([SIT + (0.52,)] if i < 40 and i % 2 == 0 else [])
r = run("08-15-00-0.mp4", 60, dB, sit=True, walk=False, bright=25)
boxes = [g[2] for g in w.GHOST_LOG]
ok(r["ctx"] == 1 and boxes and all(b == list(CLOTH) for b in boxes), f"bỏ quần áo treo ({len(boxes)} lần), ctx={r['ctx']}")
ok(r["people"] and r["people"][0][0] == 0.0 and r["people"][0][1] == 77.0, f"giữ người ngồi yên: {r['people']}")
# người đi qua (khung 20-24) phải còn
fr_walk = lambda i: [(250 + i * 4, 150, 300 + i * 4, 300, 0.6)] if 20 <= i < 25 else []
r = run("08-30-00-0.mp4", 60, lambda i: cloth(i) + fr_walk(i), walk=True)
ok(r["people"] == [[39.0, 49.0]], f"giữ người đi qua, bỏ quần áo: {r['people']} (ghost={r['ghost']}, ctx={r['ctx']})")
# điểm cao (>= 0.7) thì không bao giờ bị coi là bóng ma (vùng giống nền)
r = run("08-45-00-0.mp4", 60, lambda i: [(300, 50, 340, 150, 0.8)] if i == 30 else [])
ok(r["people"] == [[59.0, 61.0]] and r["ghost"] == 0, f"điểm cao giữ nguyên: {r['people']}")
# người bán hàng ngồi yên cả buổi (có ở mọi đoạn) nhưng tay vẫn cử động: giữ lại
SELLER = (520, 220, 600, 340)       # khung 80x120 -> ảnh nhỏ 20x30; mỗi khung đổi một mảng nhỏ (~4%) ở vị trí khác


def seller_frame(i):
    img = frame(i, 60)
    img[SELLER[1]:SELLER[3], SELLER[0]:SELLER[2]] = 60
    y = SELLER[1] + 8 * (i % 12)
    img[y:y + 8, SELLER[0] + 20:SELLER[0] + 40] = 200   # cánh tay
    return img


def run_seller(name):
    fr = [(100.0 + 2 * i, seller_frame(i)) for i in range(60)]
    seq = iter([[SELLER + (0.55,)] if i % 3 == 0 else [] for i in range(60)])

    class Det:
        def detect(self, img): return next(seq)
    w.keyframes = lambda p, vw, vh: iter(fr)
    w.GHOST_LOG = []
    return w.find_people("x", Det(), "cam", name, (D, name[:-4]))[0]


run_seller("10-00-00-0.mp4")
r = run_seller("10-15-00-0.mp4")
ok(r["ctx"] >= 1 and r["ghost"] == 0 and r["people"], f"giữ người ngồi yên có cử động dù có ở cả đoạn bên cạnh: ghost={r['ghost']} {r['people'][:2]}")
# đoạn quét lúc chưa có ảnh nền bên cạnh (ctx 0) mà có người: khi đã có thì quét lại đúng một lần
import json, time
w.APP = T
R = f"{w.REC}/cam/{day}"; os.makedirs(R)
for n in ("07-45-00-0.mp4", "08-00-00-0.mp4", "08-15-00-0.mp4", "09-00-00-0.mp4"):
    open(f"{R}/{n}", "w").close(); os.utime(f"{R}/{n}", (time.time() - 600,) * 2)
w.save(w.meta_file("cam", day), {"07-45-00-0.mp4": {"v": w.VERSION, "ctx": 0, "people": [[1, 2]]},
                                  "08-00-00-0.mp4": {"v": w.VERSION, "ctx": 0, "people": [[1, 2]], "retry": 1},
                                  "08-15-00-0.mp4": {"v": w.VERSION, "ctx": 1, "people": []}})
todo = [os.path.basename(p) for _, _, p in w.pending()]
ok(todo == ["07-45-00-0.mp4"], f"chỉ quét lại đoạn ctx=0 chưa thử lại: {todo}")
fr0 = [(100.0 + 2 * i, frame(i, 30)) for i in range(30)]
w.keyframes = lambda p, vw, vh: iter(fr0)
w.make_audio = lambda p, o: False


class D0:
    def detect(self, img): return []
w.process(D0(), "cam", day, f"{R}/07-45-00-0.mp4")
e = json.load(open(w.meta_file("cam", day)))["07-45-00-0.mp4"]
ok(e.get("retry") == 1 and e["ctx"] >= 1 and not [p for _, _, p in w.pending()], f"quét lại xong thì đánh dấu, không lặp: retry={e.get('retry')} ctx={e['ctx']}")
# ảnh nền bị dọn cùng ảnh khi quá IMG_DAYS
m = {"08-00-00-0.mp4": {"thumb": 1}}
w.prune_images("cam", day, m)
ok(not os.path.exists(f"{D}/08-00-00-0-bg.png"), "dọn ảnh nền cùng ảnh")
