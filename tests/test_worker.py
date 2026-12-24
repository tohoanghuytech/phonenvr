import os, sys, json, time, tempfile, shutil, importlib.util
from datetime import date
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
# --- lọc vật đứng yên + gộp khoảng ---
poster = (10, 10, 50, 120)            # "người" in trên bao bì: có ở mọi khung
walker = lambda i: (200 + i, 50, 260 + i, 300)
frames = []
for i in range(60):                     # 60 khung khoá, cách 2 giây
    boxes = [poster]
    if 10 <= i <= 14 or 16 <= i <= 17 or 40 <= i <= 41: boxes.append(walker(i))
    frames.append((i * 2.0, boxes))
w.probe = lambda p: (1920, 1080, True)
w.descriptor = lambda img, b: None
w.keyframes = lambda p, vw, vh: iter((t, b) for t, b in frames)
class Det:
    def detect(self, boxes): return [b + (0.9,) for b in boxes]
res, aud = w.find_people("x", Det())
ok(res["static"] == 1, f"bỏ 1 vật đứng yên (static={res['static']})")
ok(res["people"] == [[19.0, 35.0], [79.0, 83.0]], f"gộp khoảng có người: {res['people']}")
frames2 = [(i * 2.0, [poster]) for i in range(60)]
w.keyframes = lambda p, vw, vh: iter(frames2)
ok(w.find_people("x", Det())[0]["people"] == [], "chỉ có vật đứng yên -> không có người")
frames3 = [(i * 2.0, [poster]) for i in range(5)]
w.keyframes = lambda p, vw, vh: iter(frames3)
ok(w.find_people("x", Det())[0]["people"] == [[0.0, 9.0]], "đoạn quá ngắn (<20 khung) không lọc đứng yên")
# --- pending + cleanup ---
T = tempfile.mkdtemp(); w.REC = T + "/rec"; w.META = T + "/meta"; w.SD_DIR = T + "/sd"; w.APP = T; w.LOG = T + "/log"
json.dump([{"id": "a", "name": "A"}, {"id": "v", "name": "V", "mode": "view"}], open(T + "/cameras.json", "w"))
d = date.today().isoformat(); old = "2020-01-01"
for cam, day, names in (("a", d, ["08-00-00-0.mp4", "08-15-00-0.mp4", "08-30-00-0.mp4"]), ("a", old, ["01-00-00-0.mp4"]), ("v", d, ["08-00-00-0.mp4", "08-15-00-0.mp4"])):
    os.makedirs(f"{w.REC}/{cam}/{day}", exist_ok=True)
    for n in names:
        p = f"{w.REC}/{cam}/{day}/{n}"; open(p, "w").write("x"); os.utime(p, (time.time() - 600,) * 2)
q = [os.path.basename(p) for _, _, p in w.pending()]
ok(q == ["08-15-00-0.mp4", "08-00-00-0.mp4"], f"chờ quét: bỏ file đang ghi, camera chỉ xem, ngày quá cũ -> {q}")
w.save(w.meta_file("a", d), {"08-15-00-0.mp4": {"v": w.VERSION}})
ok([os.path.basename(p) for _, _, p in w.pending()] == ["08-00-00-0.mp4"], "file đã quét thì bỏ qua")
os.makedirs(w.SD_DIR); os.makedirs(f"{w.META}/a/{d}"); open(w.audio_file("a", d, "08-15-00-0.mp4"), "w").write("m4a")
w.save(w.meta_file("a", d), {"08-15-00-0.mp4": {"v": 1}, "09-99-00-0.mp4": {"v": 1}})
open(w.audio_file("a", d, "09-99-00-0.mp4"), "w").write("m4a")
w.cleanup()
m = json.load(open(w.meta_file("a", d)))
ok(list(m) == ["08-15-00-0.mp4"] and not os.path.exists(w.audio_file("a", d, "09-99-00-0.mp4")) and os.path.exists(w.audio_file("a", d, "08-15-00-0.mp4")), "dọn: bỏ dữ liệu của file đã mất, giữ file còn")
shutil.rmtree(w.SD_DIR); w.save(w.meta_file("a", d), {"08-15-00-0.mp4": {"v": 1}, "09-99-00-0.mp4": {"v": 1}}); w.cleanup()
ok(len(json.load(open(w.meta_file("a", d)))) == 2, "thẻ chưa gắn: không xoá gì (có thể file đang nằm trên thẻ)")
shutil.rmtree(T)
