# "Không phải người": worker lưu ô người của ảnh sự kiện (shot_boxes) và bỏ các phát hiện trùng vật quản trị đã đánh dấu
# (META/<cam>/ignore.json + ảnh ignore/<img>.jpg do cctv.py ghi). Chạy bằng Python có OpenCV (không cần PhoneNVR):
#   <venv>/bin/python tests/test_worker9.py src/worker.py
import json, os, shutil, sys, tempfile, time, importlib.util
from datetime import date
import numpy as np, cv2
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
w.np, w.cv2 = np, cv2
T = tempfile.mkdtemp(); w.META = T + "/meta"; w.REC = T + "/rec"; w.SD_DIR = T + "/sd"; w.LOG = T + "/log"
w.probe = lambda p: (1920, 1080, True)
rng = np.random.default_rng(9)
BASE = cv2.GaussianBlur(rng.integers(0, 255, (360, 640, 3), np.uint8), (7, 7), 0)
day = date.today().isoformat(); D = f"{w.META}/cam/{day}"
A = (100, 100, 150, 230)          # "vật" NanoDet nhận nhầm (quần áo phơi): là một phần của cảnh
B = (400, 80, 450, 240)           # người thật (đi qua)
STRIPE = np.zeros((A[3] - A[1], A[2] - A[0], 3), np.uint8); STRIPE[::12] = 230; STRIPE[:, ::9] = 200


def frame(i, other=False, move=None):
    img = BASE.astype(np.int16) + rng.integers(-3, 4, BASE.shape)
    img[300:, (i * 7) % 600:(i * 7) % 600 + 30] += 40      # cảnh đổi mỗi khung (dưới thấp, không đè lên A/B)
    if other:                                             # một người khác đứng đúng chỗ A: trông khác hẳn
        img[A[1]:A[3], A[0]:A[2]] = STRIPE
    if move:                                              # vật A bị xê dịch tới ô move (mang theo hình dạng của nó)
        img[move[1]:move[3], move[0]:move[2]] = BASE[A[1]:A[3], A[0]:A[2]]
    img[B[1]:B[3], B[0]:B[2]] = 60 + (i % 3)              # người: khác cảnh
    return np.clip(img, 0, 255).astype(np.uint8)


# các lượt cách nhau > 50 phút (CTX_SPAN): không có ảnh nền đoạn bên cạnh -> bộ lọc bóng ma không xen vào
def run(name, dets, other=False, cam="cam", move=None):
    fr = [(100.0 + 4 * i, frame(i, other, move)) for i in range(40)]
    seq = iter([dets(i) for i in range(40)])

    class Det:
        def detect(self, img): return next(seq)
    w.keyframes = lambda p, vw, vh: iter(fr)
    return w.find_people("x", Det(), cam, name, (f"{w.META}/{cam}/{day}", name[:-4]))[0]


def mark(cam, src_jpg, boxes, iid="a1b2c3d4e5f6"):
    """Giống cctv.py khi bấm "Không phải người": chép ảnh sự kiện, thêm mục vào ignore.json."""
    os.makedirs(f"{w.META}/{cam}/ignore", exist_ok=True)
    shutil.copy(src_jpg, f"{w.META}/{cam}/ignore/{iid}.jpg")
    f = f"{w.META}/{cam}/ignore.json"
    st = json.load(open(f)) if os.path.exists(f) else {"items": []}
    st["items"].append({"id": iid, "img": iid, "boxes": boxes})
    json.dump(st, open(f, "w"))
    os.utime(f, (time.time() + len(st["items"]), time.time() + len(st["items"])))   # mtime chắc chắn đổi


# khung 5-7: vật A (0,55); khung 20-22: người B (0,9) cùng khung với A (0,5) ở khung 21; khung 30-31: vật A lại
dets = lambda i: ([A + (0.55,)] if 5 <= i <= 7 or 30 <= i <= 31 else []) + ([B + (0.9,)] if 20 <= i <= 22 else []) + \
                 ([A + (0.5,)] if i == 21 else [])
dets0 = dets
dets = lambda i: [b[:4] + (0.95,) if b[:4] == B and i == 21 else b for b in dets0(i)]   # khung 21 rõ nhất: ảnh có cả 2 ô
r0 = run("08-00-00-0.mp4", dets)
ok(len(r0["people"]) == 3 and len(r0["shots"]) == 3, f"chưa đánh dấu: 3 lần có người ({r0['people']})")
sb = r0.get("shot_boxes")
ok(isinstance(sb, list) and len(sb) == len(r0["shots"]), f"shot_boxes song song với shots ({sb})")
ok(sb and sb[0] == [list(A)] and sb[2] == [list(A)], "ô của ảnh: toạ độ khung 640 px, số nguyên")
ok(sb and sb[1] == [list(B), list(A)], f"ảnh có 2 ô: điểm cao trước ({sb[1] if sb else None})")
ok("marked" not in r0, "chưa đánh dấu: không có đếm marked")
shot0 = f"{D}/08-00-00-0-s0.jpg"
ok(os.path.exists(shot0) and cv2.imread(shot0).shape[1] == w.SHOT_W, "ảnh sự kiện 320 px có sẵn để chép")

# quản trị đánh dấu ảnh s0 (vật A) -> quét lại: không còn lần có vật A, người B vẫn còn, đếm số ô bỏ
mark("cam", shot0, sb[0])
it = w.np_items("cam")
ok(len(it) == 1 and it[0]["b"] == list(A) and it[0]["dv"] is not None, "đọc được mục bỏ qua + ảnh mẫu từ ảnh 320 px")
r = run("09-00-00-0.mp4", dets)
ok(len(r["people"]) == 1 and r["people"][0] == r0["people"][1], f"vật A bị bỏ, chỉ còn người B ({r['people']})")
ok(r.get("marked") == 6, f"đếm ô đã bỏ: 3 + 1 + 2 = 6 ({r.get('marked')})")
ok(r["shot_boxes"] == [[list(B)]], f"ảnh còn lại chỉ có ô người B ({r['shot_boxes']})")

# cùng chỗ nhưng trông khác (một người khác đứng đúng chỗ A) -> vẫn báo
r = run("10-00-00-0.mp4", lambda i: [A + (0.6,)] if 5 <= i <= 7 else [], other=True)
ok(len(r["people"]) == 1 and not r.get("marked"), f"người khác đứng đúng chỗ vật: vẫn báo ({r['people']}, marked={r.get('marked')})")

# vật xê dịch chút (IoU ~0,7) vẫn bỏ; lệch nhiều (IoU < NP_IOU) thì không coi là vật đó
A2 = (A[0] + 8, A[1] + 6, A[2] + 8, A[3] + 6)
ok(w.NP_IOU <= w.iou(A2, A) < w.LEARN_IOU, f"dựng ô xê dịch: IoU {w.iou(A2, A):.2f} (dưới ngưỡng học đồ vật {w.LEARN_IOU})")
r = run("11-00-00-0.mp4", lambda i: [A2 + (0.55,)] if 5 <= i <= 7 else [], move=A2)
ok(r["people"] == [] and r.get("marked") == 3, f"vật xê dịch chút: vẫn bỏ ({r['people']})")
A3 = (A[0] + 40, A[1], A[2] + 40, A[3])
ok(w.iou(A3, A) < w.NP_IOU, "dựng ô lệch xa: IoU dưới ngưỡng")
r = run("12-00-00-0.mp4", lambda i: [A3 + (0.55,)] if 5 <= i <= 7 else [])
ok(len(r["people"]) == 1 and not r.get("marked"), "ô lệch xa chỗ vật đã đánh dấu: vẫn báo")

# camera khác không bị ảnh hưởng
r = run("13-00-00-0.mp4", dets, cam="cam2")
ok(len(r["people"]) == 3 and not r.get("marked"), "camera khác: không áp mục bỏ qua của camera này")

# bỏ đánh dấu (cctv.py xoá mục) -> worker đọc lại theo mtime, lại báo vật A
f = f"{w.META}/cam/ignore.json"
json.dump({"items": []}, open(f, "w")); os.utime(f, (time.time() + 99, time.time() + 99))
r = run("14-00-00-0.mp4", dets)
ok(len(r["people"]) == 3 and not r.get("marked"), "bỏ đánh dấu: báo lại như cũ")

# mục hỏng (thiếu ảnh / ô quá nhỏ) không làm worker lỗi
json.dump({"items": [{"id": "000000000000", "img": "000000000000", "boxes": [list(A)]},
                     {"id": "a1b2c3d4e5f6", "img": "a1b2c3d4e5f6", "boxes": [[10, 10, 14, 14]]}]}, open(f, "w"))
os.utime(f, (time.time() + 199, time.time() + 199))
ok(w.np_items("cam") == [], "thiếu ảnh / ô nhỏ hơn phần cắt lõm: bỏ qua mục đó")
json.dump(["sai dạng"], open(f, "w")); os.utime(f, (time.time() + 299, time.time() + 299))
try:
    bad = w.np_items("cam")
except Exception as e:  # noqa
    bad = e
ok(bad == [], f"ignore.json sai dạng: coi như không có ({bad})")
ok(w.np_items("khongco") == [], "camera chưa có ignore.json: rỗng")

# dọn ảnh ngày cũ: bỏ cả shot_boxes
m = {"08-00-00-0.mp4": dict(r0)}
ok(w.prune_images("cam", day, m) and "shot_boxes" not in m["08-00-00-0.mp4"] and "shots" not in m["08-00-00-0.mp4"],
   "prune_images bỏ cả shot_boxes cùng ảnh")
shutil.rmtree(T)
