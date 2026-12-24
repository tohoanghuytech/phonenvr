import os, sys, json, tempfile, shutil, importlib.util
import numpy as np
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
w.np = np
rng = np.random.default_rng(1)
def unit(v): v = v - v.mean(); return v / np.linalg.norm(v)
w.descriptor = lambda img, b: img[b]            # ảnh giả: dict khung -> ảnh thu nhỏ
w.probe = lambda p: (1920, 1080, True)
class Det:
    def detect(self, img): return [b + (0.9,) for b in img]
T = tempfile.mkdtemp(); w.META = T + "/meta"
LAMP, LAMPD = (150, 40, 185, 90), unit(rng.normal(size=288))
COUNTER = (300, 100, 360, 330)                  # chỗ khách đứng mua hàng
def run(k, customer_frames, walker=None, poster=False):
    cust = unit(rng.normal(size=288))           # mỗi đoạn một khách khác
    fr = []
    for i in range(60):
        img = {}
        if i % 5 == 0: img[LAMP] = unit(LAMPD + rng.normal(scale=0.015, size=288))   # đèn: hơi nhiễu
        if customer_frames[0] <= i <= customer_frames[1]: img[COUNTER] = unit(cust + rng.normal(scale=0.015, size=288))
        fr.append((i * 2.0, img))
    w.keyframes = lambda p, vw, vh: iter(fr)
    return w.find_people("x", Det(), "cam", f"s{k}.mp4")[0]
res = [run(k, (20, 25)) for k in range(5)]
lamp_only = lambda r: [s for s in r["people"] if s[0] < 38 or s[0] > 52]   # khoảng ngoài lúc khách đứng (khung 20-25 = 40-50s)
ok(lamp_only(res[0]) != [], "đoạn 1: chưa học, đèn còn bị tính là người")
ok(all(lamp_only(r) == [] for r in res[2:]), f"từ đoạn 3: đèn đã học là đồ vật -> {[lamp_only(r) for r in res[2:]]}")
ok(all([39.0, 51.0] in r["people"] for r in res), f"khách ở quầy (mỗi đoạn một người, cùng chỗ) vẫn được nhận ở mọi đoạn -> {[r['people'] for r in res]}")
st = json.load(open(f"{w.META}/cam/static.json"))
ok(sum(1 for e in st["items"] if len(e["seqs"]) >= 3) == 1, f"chỉ học đúng 1 đồ vật (cái đèn): {[(e['b'], len(e['seqs'])) for e in st['items']]}")
shutil.rmtree(T)
# --- quét lại khi vừa học + dọn không xoá static.json ---
T = tempfile.mkdtemp(); w.META = T + "/meta"; w.REC = T + "/rec"; w.SD_DIR = T + "/sd"; os.makedirs(w.SD_DIR); w.LOG = T + "/log"
for k in range(3):
    os.makedirs(f"{w.REC}/cam/2026-12-09", exist_ok=True); open(f"{w.REC}/cam/2026-12-09/s{k}.mp4", "w").write("x")
for k in range(3):
    r = run(k, (20, 25))
    m = w.load(w.meta_file("cam", "2026-12-09"), {}); m[f"s{k}.mp4"] = dict(r, v=w.VERSION); w.save(w.meta_file("cam", "2026-12-09"), m)
m = w.load(w.meta_file("cam", "2026-12-09"), {})
ok(m["s0.mp4"]["v"] == 0 and m["s1.mp4"]["v"] == 0 and m["s2.mp4"]["v"] == w.VERSION, f"học xong ở đoạn 3 -> đoạn 1, 2 được đánh dấu quét lại: {[(k, v['v']) for k, v in m.items()]}")
w.cleanup()
ok(os.path.exists(f"{w.META}/cam/static.json"), "dọn dữ liệu không xoá static.json")
shutil.rmtree(T)
