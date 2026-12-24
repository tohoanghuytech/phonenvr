# Trang Sự kiện – phía cctv.py: /api/snaps?day= trả thêm "p": 1 cho ảnh có người do livedet.py chụp
# (trang Sự kiện tách "Có người" / "Chuyển động"); ảnh chuyển động của camera SDK không có "p"; trường cũ giữ nguyên.
# Dùng: python3 tests/test_events.py src/cctv.py
import sys, os, json, tempfile, importlib.util
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.SNAPS = T + "/snaps"; m.log = lambda s: None
fails = 0


def ok(c, msg):
    global fails
    fails += not c
    print(("PASS " if c else "FAIL ") + msg)


DAY = "2026-12-22"
# camera có PhoneNVR tự phát hiện người: index có "p"
D = f"{m.SNAPS}/yoo1/{DAY}"; os.makedirs(D)
for f in ("100000.jpg", "100100.jpg", "100200.jpg"):
    open(f"{D}/{f}", "wb").write(b"\xff\xd8x")
json.dump([{"t": 1000, "f": "100000.jpg", "p": 1, "s": 0.8}, {"t": 1060, "f": "100100.jpg", "p": 1}, {"t": 1120, "f": "100200.jpg"}],
          open(f"{D}/index.json", "w"))
it = m.snap_items("yoo1", DAY)
ok([x["t"] for x in it] == [1120, 1060, 1000], "mới nhất trước: " + str([x["t"] for x in it]))
ok([x.get("p") for x in it] == [None, 1, 1], "ảnh có người có \"p\": 1, ảnh khác không có trường p: " + str([x.get("p") for x in it]))
ok(all(set(x) <= {"t", "url", "p"} and x["url"] == f"/snap/yoo1/{DAY}/{f}" for x, f in zip(it, ("100200.jpg", "100100.jpg", "100000.jpg"))),
   "trường cũ t / url giữ nguyên: " + json.dumps(it[0]))
# camera SDK (ảnh chuyển động, index không có p) + ảnh không có trong index (lấy giờ theo file)
D = f"{m.SNAPS}/hik1/{DAY}"; os.makedirs(D)
for f in ("080000.jpg", "080500.jpg"):
    open(f"{D}/{f}", "wb").write(b"\xff\xd8x")
json.dump([{"t": 500, "f": "080000.jpg"}], open(f"{D}/index.json", "w"))
os.utime(f"{D}/080500.jpg", (900, 900))
it = m.snap_items("hik1", DAY)
ok([x["t"] for x in it] == [900, 500] and all("p" not in x for x in it), "ảnh chuyển động: không có \"p\" (kể cả ảnh ngoài index): " + json.dumps(it))
ok(m.snap_items("../x", DAY) == [] and m.snap_items("yoo1", "x") == [], "tham số xấu: rỗng")
print(f"\n{'TẤT CẢ ĐẠT' if not fails else str(fails) + ' LỖI'}")
sys.exit(1 if fails else 0)
