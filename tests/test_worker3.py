import os, sys, json, tempfile, shutil, importlib.util, time
from datetime import date
import numpy as np, cv2
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
w.np, w.cv2 = np, cv2
T = tempfile.mkdtemp(); w.META = T + "/meta"; w.REC = T + "/rec"; w.SD_DIR = T + "/sd"; w.LOG = T + "/log"
w.probe = lambda p: (1920, 1080, True)
rng = np.random.default_rng(3)
PERSON = (200, 60, 260, 300)

def frames(n, people):
    out = []
    for i in range(n):
        img = rng.integers(0, 255, (360, 640, 3), np.uint8)
        out.append((100.0 + i * 2.0, img, people(i)))      # pts bắt đầu từ 100: phải tính lại từ 0
    return out

class Det:
    def __init__(self, fr): self.m = {id(img): b for _, img, b in fr}
    def detect(self, img): return [b + (s,) for b, s in self.m[id(img)]]

def run(fr, out):
    w.keyframes = lambda p, vw, vh: iter((t, img) for t, img, _ in fr)
    return w.find_people("x", Det(fr), "cam", "08-00-00-0.mp4", out)[0]

day = date.today().isoformat(); D = f"{w.META}/cam/{day}"; out = (D, "08-00-00-0")
# 60 khung (2 phút): người ở khung 5-8 (điểm cao nhất ở khung 7) và 40-41
fr = frames(60, lambda i: [(PERSON, 0.9 if i == 7 else 0.6)] if 5 <= i <= 8 or 40 <= i <= 41 else [])
r = run(fr, out)
ok(r["people"] == [[9.0, 17.0], [79.0, 83.0]], f"khoảng có người {r['people']}")
th = r.get("thumb") or {}
ok(th.get("t") == [float(x) for x in range(0, 120, 10)] and th["w"] == 160 and th["h"] == 90, f"dải ảnh 10 giây một ảnh: {th.get('t')} {th.get('w')}x{th.get('h')}")
sheet = cv2.imread(f"{D}/08-00-00-0.jpg")
ok(sheet is not None and sheet.shape[:2] == (2 * 90, 10 * 160), f"ảnh dải đúng kích thước {None if sheet is None else sheet.shape}")
ok(r.get("shots") == [14.0, 80.0], f"ảnh lúc có người lấy khung điểm cao nhất: {r.get('shots')}")
s0 = cv2.imread(f"{D}/08-00-00-0-s0.jpg")
ok(s0 is not None and s0.shape[:2] == (180, 320), f"ảnh lúc có người 320x180 {None if s0 is None else s0.shape}")
px = s0[int(60 * .5) + 30, int(200 * .5)].astype(int)
ok(abs(px[0] - 60) < 40 and abs(px[2] - 251) < 40, f"có khung cam quanh người (BGR {px.tolist()})")
# quét lại, ít lần có người hơn -> ảnh cũ thừa bị xoá
fr2 = frames(60, lambda i: [(PERSON, 0.8)] if 5 <= i <= 6 else [])
r2 = run(fr2, out)
ok(len(r2["shots"]) == 1 and not os.path.exists(f"{D}/08-00-00-0-s1.jpg"), "quét lại: bỏ ảnh của lần trước")
# không có người: không có shots, vẫn có dải ảnh
r3 = run(frames(30, lambda i: []), out)
ok("shots" not in r3 and r3["thumb"]["t"][-1] == 50.0 and not w.shot_files(out), "không có người: chỉ có dải ảnh")
# không truyền out (gọi như test cũ): không ghi ảnh
r4 = run(frames(10, lambda i: [(PERSON, 0.9)]), None)
ok("thumb" not in r4 and "shots" not in r4, "không truyền thư mục: không ghi ảnh")
# dọn: file ghi đã mất -> xoá cả .jpg
run(fr, out)
os.makedirs(w.SD_DIR); w.save(w.meta_file("cam", day), {"08-00-00-0.mp4": {"v": w.VERSION}})
w.cleanup()
left = os.listdir(D) if os.path.isdir(D) else []
ok(left == [], f"dọn: file ghi mất thì xoá ảnh xem trước + ảnh có người ({left})")
# ảnh của ngày cũ hơn 7 ngày: xoá ảnh, giữ khoảng có người
old = "2020-01-02"; OD = f"{w.META}/cam/{old}"; os.makedirs(OD); os.makedirs(f"{w.REC}/cam/{old}")
open(f"{w.REC}/cam/{old}/08-00-00-0.mp4", "w").write("x"); open(f"{OD}/08-00-00-0.jpg", "w").write("j"); open(f"{OD}/08-00-00-0-s0.jpg", "w").write("j")
open(f"{OD}/08-00-00-0.m4a", "w").write("a")
w.save(w.meta_file("cam", old), {"08-00-00-0.mp4": {"v": w.VERSION, "people": [[1, 2]], "thumb": {"t": [0]}, "shots": [1.0]}})
w.cleanup()
mm = json.load(open(w.meta_file("cam", old)))["08-00-00-0.mp4"]
ok(sorted(os.listdir(OD)) == ["08-00-00-0.m4a"] and mm["people"] == [[1, 2]] and "thumb" not in mm and "shots" not in mm, f"ngày cũ: xoá ảnh, giữ tiếng + khoảng có người ({os.listdir(OD)}, {mm})")
td = json.load(open(w.meta_file("cam", day))) if os.path.exists(w.meta_file("cam", day)) else None
shutil.rmtree(T)
