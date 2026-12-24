# Drive giữ lâu hơn ("dọn thưa", 22/12): F ngày gần nhất giữ đầy đủ, các ngày cũ hơn (trong N ngày) chỉ giữ đoạn có người
# (+ đoạn liền trước/sau khi người xuất hiện sát đầu/cuối đoạn). Đoạn chưa quét / quét lỗi: KHÔNG xoá. _meta giữ nguyên.
# rclone giả (tests/fake_rclone.py, Drive = thư mục tạm). Chạy: python3 tests/test_retain.py src/cctv.py
import os, sys, json, shutil, tempfile, time, importlib.util
from datetime import date, timedelta
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"
m.REC = T + "/rec"; m.SD_MNT = T + "/sd"; m.SD_DIR = T + "/sd/cctv"; m.CACHE = T + "/cache"; m.META = T + "/meta"
m.RCLONE_CONF = T + "/rclone.conf"; m.DRIVE_F = T + "/drive_state.json"
LOGS = []
m.log = lambda s: LOGS.append(s)
m.sd_mounted = lambda: False; m.sd_mount = lambda: False
m.mtx_list = lambda cam, a=None, b=None: []
BIN = T + "/bin"; os.makedirs(BIN)
os.symlink(os.path.abspath(os.path.join(os.path.dirname(__file__), "fake_rclone.py")), BIN + "/rclone")
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
DRV = T + "/drive"; os.makedirs(DRV); os.environ["FAKE_DRIVE"] = DRV
open(m.RCLONE_CONF, "w").write("[gdrive]\ntype = drive\n")
ok_n = [0, 0]


def ok(c, msg):
    ok_n[0 if c else 1] += 1; print(("PASS " if c else "FAIL ") + msg)


TODAY = date.today()
DAY = lambda k: (TODAY - timedelta(days=k)).isoformat()
CAMS = [{"id": "a", "name": "A", "url": "rtsp://x", "archive": False, "keep_days": 1, "drive_days": 10, "drive_full_days": 3},
        {"id": "b", "name": "B", "url": "rtsp://x", "archive": False, "keep_days": 1, "drive_days": 10},          # kiểu cũ: đầy đủ
        {"id": "c", "name": "C", "url": "rtsp://x", "archive": False, "keep_days": 1, "drive_days": 10, "drive_full_days": 3, "drive_pad": False}]
m.save(m.CAMS_F, CAMS)
NM = lambda hh, mm=0: f"{hh:02d}-{mm:02d}-00-000001.mp4"
SCAN = lambda *ppl: {"people": [list(x) for x in ppl], "frames": 120, "v": 4}
dlog = lambda: open(DRV + ".log").read().splitlines() if os.path.exists(DRV + ".log") else []
onD = lambda cam, day, n: os.path.exists(os.path.join(DRV, "PhoneNVR", cam, day, n))


def put(cam, day, names, meta=None, size=1000):
    """Đặt sẵn một ngày đã lên Drive (file + drive_state), kèm _meta trên Drive nếu có."""
    d = os.path.join(DRV, "PhoneNVR", cam, day); os.makedirs(d, exist_ok=True)
    for n in names:
        open(os.path.join(d, n), "wb").write(b"x" * size)
        m.drive_mark(cam, day, n, size, 900.0, 10)
    if meta is not None:
        os.makedirs(os.path.join(d, "_meta"), exist_ok=True)
        json.dump(meta, open(os.path.join(d, "_meta", day + ".json"), "w"))
        open(os.path.join(d, "_meta", NM(8)[:-4] + "-s0.jpg"), "wb").write(b"jpg")
        st = m.drive_load(); st["meta"][f"{cam}/{day}"] = {"m": 1, "t": 1}; m.save(m.DRIVE_F, st)


# ---------- 1. chia đoạn (thin_plan) ----------
names = [NM(8, 0), NM(8, 15), NM(8, 30), NM(8, 45), NM(9, 0), NM(9, 15), NM(9, 30), NM(9, 40), NM(9, 45), NM(10, 0), NM(11, 0), NM(11, 15)]
meta = {NM(8, 0): SCAN(), NM(8, 15): SCAN((30, 50)),          # người vào lúc 30 s: giữ thêm 08:00
        NM(8, 30): SCAN(), NM(8, 45): SCAN((400, 890)),       # người còn lúc 890 s: giữ thêm 09:00
        NM(9, 0): SCAN(), NM(9, 15): SCAN(),
        # NM(9,30): chưa quét
        NM(9, 45): {"people": [], "frames": 0, "error": "không đọc được hình", "v": 4},
        NM(9, 40): {"people": [], "frames": 0, "v": 4},      # không đọc được khung nào
        NM(10, 0): SCAN(),
        NM(11, 0): SCAN((5, 20)),                            # đoạn trước cách 60 phút: không coi là liền nhau
        NM(11, 15): SCAN()}
k, d, w = m.thin_plan(names, meta, True)
ok(k == {NM(8, 0), NM(8, 15), NM(8, 45), NM(9, 0), NM(11, 0)}, f"giữ đoạn có người + đoạn liền trước/sau khi người sát đầu/cuối: {sorted(k)}")
ok(d == {NM(8, 30), NM(9, 15), NM(10, 0), NM(11, 15)}, f"bỏ đoạn đã quét không có người: {sorted(d)}")
ok(w == {NM(9, 30), NM(9, 40), NM(9, 45)}, f"chưa quét / quét lỗi / không đọc được khung: giữ (chờ): {sorted(w)}")
ok(NM(10, 0) in d, "đoạn trước khoảng trống 60 phút không bị giữ thêm vì đoạn sau có người")
k2, d2, _ = m.thin_plan(names, meta, False)
ok(k2 == {NM(8, 15), NM(8, 45), NM(11, 0)} and NM(8, 0) in d2 and NM(9, 0) in d2, "tắt giữ đoạn liền kề: chỉ đoạn có người")
k3, _, _ = m.thin_plan([NM(8, 0), NM(8, 15)], {NM(8, 0): SCAN((100, 260)), NM(8, 15): SCAN()}, True, {NM(8, 0): 300.0})
ok(NM(8, 15) in k3, "đoạn ngắn (300 s): theo thời lượng thật khi xét sát cuối")
ok(m.thin_plan([], {}, True) == (set(), set(), set()), "ngày trống")
ok(not m.thin_on({"drive_days": 10}) and not m.thin_on({"drive_days": 10, "drive_full_days": 0})
   and not m.thin_on({"drive_days": 3, "drive_full_days": 3}) and m.thin_on({"drive_days": 10, "drive_full_days": 3}),
   "chỉ bật khi 0 < drive_full_days < drive_days (mặc định: giữ đầy đủ như cũ)")
ok(m.drive_pad_of({}) is True and m.drive_pad_of({"drive_pad": False}) is False, "giữ đoạn liền kề: mặc định bật")
ok(m.thin_from({"drive_full_days": 3}, TODAY) == DAY(2), "3 ngày đầy đủ: hôm nay, hôm qua, hôm kia")

# ---------- 2. dọn thưa trên Drive ----------
D5 = [NM(8, 0), NM(8, 15), NM(8, 30), NM(8, 45), NM(9, 0), NM(9, 15)]
M5 = {NM(8, 0): SCAN(), NM(8, 15): SCAN(), NM(8, 30): SCAN((300, 400)), NM(8, 45): SCAN(), NM(9, 0): SCAN()}  # 09:15 chưa quét
put("a", DAY(5), D5, M5)
put("a", DAY(1), D5, M5)                                     # trong 3 ngày gần nhất: giữ đầy đủ
put("b", DAY(5), D5, M5)                                     # camera không bật: giữ đầy đủ
put("c", DAY(5), D5, M5)                                     # không giữ đoạn liền kề
put("a", DAY(6), D5)                                         # Drive chưa có _meta (chưa quét): không xoá gì
put("a", DAY(7), D5, {NM(8, 0): SCAN()})                     # _meta thiếu nhiều đoạn
m.drive_st["used"] = 10 ** 6; m.drive_st["used_t"] = time.time()
byid = m.cam_by_id()
n = m.drive_thin(byid, {})
ok(n == 4, f"xét 4 ngày (a: 5, 6, 7; c: 5): {n}")
left = lambda cam, day: sorted(x for x in os.listdir(os.path.join(DRV, "PhoneNVR", cam, day)) if x.endswith(".mp4"))
ok(left("a", DAY(5)) == [NM(8, 30), NM(9, 15)], f"a/ngày 5: còn đoạn có người + đoạn chưa quét ({left('a', DAY(5))})")
ok(left("c", DAY(5)) == [NM(8, 30), NM(9, 15)], "c (không giữ liền kề): như trên")
ok(left("a", DAY(1)) == D5, "trong F ngày gần nhất: giữ đầy đủ")
ok(left("b", DAY(5)) == D5, "camera không đặt drive_full_days: giữ đầy đủ như cũ")
ok(left("a", DAY(6)) == D5, "ngày chưa có kết quả quét trên Drive: KHÔNG xoá")
ok(left("a", DAY(7)) == sorted(set(D5) - {NM(8, 0)}), "_meta thiếu đoạn nào thì giữ đoạn đó, chỉ bỏ đoạn đã quét không có người")
mt = os.path.join(DRV, "PhoneNVR", "a", DAY(5), "_meta")
ok(sorted(os.listdir(mt)) == sorted([DAY(5) + ".json", NM(8)[:-4] + "-s0.jpg"]), "_meta (json + ảnh) giữ nguyên")
st = m.drive_load(); key = f"a/{DAY(5)}"
ok(sorted(st["up"][key]) == [NM(8, 30), NM(9, 15)] and sorted(st["dur"][key]) == [NM(8, 30), NM(9, 15)], "drive_state: bỏ các đoạn đã xoá")
ok(sorted(st["thin"][key]["drop"]) == sorted(set(D5) - {NM(8, 30), NM(9, 15)}) and st["thin"][key]["keep"] == 1 and st["thin"][key]["wait"] == 1,
   f"ghi nhận đoạn đã bỏ, số giữ, số chờ ({st['thin'][key].get('keep')}, {st['thin'][key].get('wait')})")
ok(any(x.startswith(f"Drive: dọn thưa a/{DAY(5)}: xoá 4 đoạn không có người, giữ 1") and "1 đoạn chưa quét (giữ)" in x for x in LOGS),
   "log: " + next((x for x in LOGS if x.startswith(f"Drive: dọn thưa a/{DAY(5)}")), "?"))
dl = [x for x in dlog() if " delete " in f" {x} "]
ok(dl and all("--drive-use-trash=false" in x and "--files-from-raw" in x and "--max-depth 1" in x for x in dl),
   "xoá hẳn (không qua Thùng rác), chỉ đúng danh sách file trong thư mục ngày")
ok(m.drive_st["used"] == 10 ** 6 - 9000, f"dung lượng đang dùng trừ phần đã xoá ({m.drive_st['used']})")
dc = [x for x in dlog() if x.split()[-1:] and " cat " in f" {x} "]
ok(len(dc) == 4, f"đọc _meta trên Drive khi trong máy không có ({len(dc)} lần)")

# lượt sau: không có gì mới -> không gọi Drive
n0 = len(dlog())
ok(m.drive_thin(byid, {}) == 0 and len(dlog()) == n0, "lượt sau: ngày đã xét không gọi lại Drive")
# _meta trên Drive đổi (đồng bộ lại) -> xét lại
st = m.drive_load(); st["meta"][f"a/{DAY(6)}"] = {"m": 5, "t": 5}; m.save(m.DRIVE_F, st)
os.makedirs(os.path.join(DRV, "PhoneNVR", "a", DAY(6), "_meta"), exist_ok=True)
json.dump({x: SCAN() for x in D5}, open(os.path.join(DRV, "PhoneNVR", "a", DAY(6), "_meta", DAY(6) + ".json"), "w"))
ok(m.drive_thin(byid, {}) == 1 and left("a", DAY(6)) == [], "kết quả quét mới: ngày không ai cả -> bỏ hết đoạn video")
ok(DAY(6) not in [x["date"] for x in m.days("a")], "ngày không còn đoạn nào: không hiện trong danh sách ngày xem lại")

# ---------- 3. xem lại từ Drive ngày đã thưa: dòng thời gian có khoảng trống ----------
m.drive_meta_get = lambda cam, day: M5 if day == DAY(5) else {}
dd = {x["date"]: x["where"] for x in m.days("a")}
ok(dd.get(DAY(5)) == ["drive"], f"ngày đã thưa vẫn có trong danh sách ngày ({dd.get(DAY(5))})")
sg = m.segments("a", DAY(5))
ok([x["url"].split("/")[-1].split("?")[0] for x in sg] == [NM(8, 30), NM(9, 15)] and all(x["src"] == "drive" for x in sg),
   "đoạn trả về: chỉ đoạn còn trên Drive")
ok(sg[0]["start"].endswith("08:30:00.000001") and sg[1]["start"].endswith("09:15:00.000001") and sg[0]["dur"] == 900.0
   and sg[0]["people"] == [[300, 400]], "giờ bắt đầu đúng, giữa hai đoạn là khoảng trống; dữ liệu có người từ _meta")

# ---------- 4. xoá lỗi giữa chừng ----------
put("a", DAY(8), D5, M5)
open(DRV + ".delfail", "w").close(); m.drive_st["sync_t"] = 123
ok(m.drive_thin(byid, {}) == 1 and left("a", DAY(8)) == D5, "Drive lỗi khi xoá: file vẫn còn")
st = m.drive_load(); key8 = f"a/{DAY(8)}"
ok(sorted(st["up"][key8]) == D5 and "sig" not in st["thin"][key8] and len(st["thin"][key8]["drop"]) == 4, "state giữ nguyên danh sách trên Drive; chưa đánh dấu đã xét")
ok(m.drive_st["sync_t"] == 0 and "xoá trên Drive lỗi" in m.drive_st["err"], "báo lỗi + lượt sau đối chiếu với Drive")
os.remove(DRV + ".delfail")
ok(m.drive_thin(byid, {}) == 1 and left("a", DAY(8)) == [NM(8, 30), NM(9, 15)], "lượt sau: xoá lại được")

# ---------- 5. đoạn còn trong máy của ngày cũ: không tải lên đoạn sẽ bị bỏ ----------
d9 = DAY(9); os.makedirs(os.path.join(m.REC, "a", d9)); os.makedirs(os.path.join(m.META, "a"), exist_ok=True)
loc = {}
for x in D5:
    p = loc[x] = os.path.join(m.REC, "a", d9, x); open(p, "wb").write(b"y" * 500); os.utime(p, (time.time() - 7200,) * 2)
m.write_index(os.path.join(m.REC, "a", d9), {x: 900.0 for x in D5})
m.save(os.path.join(m.META, "a", d9 + ".json"), M5)
ok(not any(m.drive_has("a", d9, p) for p in loc.values()), "trước khi xét: chưa đoạn nào coi là đã lên Drive")
n0 = len(dlog())
ok(m.drive_thin(byid, {"a": [d9]}) == 1, "xét ngày còn trong máy")
ok(not [x for x in dlog()[n0:] if " cat " in f" {x} " or " delete " in f" {x} "], "kết quả quét trong máy đủ: không đọc Drive, không có gì để xoá trên Drive")
ok(all(m.drive_has("a", d9, loc[x]) for x in (NM(8, 0), NM(8, 15), NM(8, 45), NM(9, 0))), "đoạn không có người: coi như xong (không tải lên)")
ok(not m.drive_has("a", d9, loc[NM(8, 30)]) and not m.drive_has("a", d9, loc[NM(9, 15)]), "đoạn có người / chưa quét: vẫn phải lên Drive")
q = m.drive_queue(byid, {"a": [d9]})
ok(sorted(os.path.basename(x[3]) for x in q) == [NM(8, 30), NM(9, 15)], f"hàng đợi tải lên chỉ còn 2 đoạn ({len(q)})")
ok(not m.guard_pending("a", loc[NM(8, 0)], byid) and m.guard_pending("a", loc[NM(8, 30)], byid), "bảo vệ ổ: được xoá đoạn đã bỏ, chờ đoạn có người lên Drive")
ok(any(f"dọn thưa a/{d9}: xoá 0 đoạn" in x and "4 đoạn trong máy khỏi tải lên" in x for x in LOGS), "log ghi số đoạn khỏi tải lên")

# ---------- 6. ngoài N ngày / purge / trần dung lượng ----------
put("a", DAY(12), D5, M5)
n0 = len(dlog())
m.drive_thin(byid, {})
ok(left("a", DAY(12)) == D5 and not [x for x in dlog()[n0:] if DAY(12) in x], "ngày ngoài N ngày: không dọn thưa (housekeep xoá cả ngày như cũ)")
m.drive_housekeep(byid, {})
st = m.drive_load()
ok(f"a/{DAY(12)}" not in st["up"] and not os.path.exists(os.path.join(DRV, "PhoneNVR", "a", DAY(12))), "housekeep: ngày ngoài N ngày xoá cả ngày như cũ")
ok(m.drive_purge(key) and key not in m.drive_load()["thin"], "xoá cả ngày (hết hạn / trần dung lượng): bỏ luôn mục dọn thưa")

# ---------- 7. drive_pass: dọn thưa chạy trong lượt Drive, giữ khoá drive_run ----------
put("c", DAY(4), D5, M5)
seen = []
_dt = m.drive_thin
m.drive_thin = lambda b, p=None, today=None: seen.append(m.drive_run.locked()) or _dt(b, p, today)
m.drive_st["sync_t"] = time.time()
m.drive_pass()
m.drive_thin = _dt
ok(seen == [True] and left("c", DAY(4)) == [NM(8, 30), NM(9, 15)], "drive_pass gọi dọn thưa khi đang giữ khoá (không chồng với tải lên)")
ok(m.drive_run.acquire(blocking=False) and (m.drive_run.release() or True), "xong lượt: nhả khoá")

# ---------- 8. ước lượng cho trang Cài đặt ----------
m._thin_pub["t"] = 0
for k_ in (1, 2):
    m.save(os.path.join(m.META, "a", DAY(k_) + ".json"), {NM(8, 0): SCAN((10, 20)), NM(8, 30): SCAN(), NM(9, 0): SCAN(), NM(9, 30): SCAN()})
tp = m.thin_public()
ca = next(x for x in tp["cams"] if x["id"] == "a")
ok(tp["saved"] > 0 and tp["drop"] > 0, f"đã bỏ: {tp['drop']} đoạn, {tp['saved']} byte")
ok(ca["on"] and ca["full"] == 3 and ca["days"] == 10 and ca["day_b"] == 6000, f"camera a: bật, 3/10 ngày, 1 ngày đầy đủ ~6000 byte ({ca})")
ok(ca["keep"] is not None and 0 < ca["keep"] < 1, f"tỉ lệ phải giữ theo kết quả quét trong máy: {ca['keep']}")
cb = next(x for x in tp["cams"] if x["id"] == "b")
ok(not cb["on"] and cb["full"] == 0, "camera b: chưa bật (vẫn có ước lượng để chủ nhà quyết)")
ok("thin" in m.drive_public(), "drive_public có mục thin")

# ---------- 9. lưu camera ----------
m.write_yml = lambda: None; m.apply_cam = lambda c: None; m.nat_sync = lambda **k: None
m.enc_sync = lambda c, dry=False: None; m.ptz_info = lambda c, fresh=False: None; m.HIK.sync = lambda: None
r, code = m.save_cam({"id": "b", "name": "B", "url": "rtsp://192.168.0.9/x", "drive_days": 30, "drive_full_days": 3, "drive_pad": False})
cb = m.cam_by_id()["b"]
ok(code == 200 and cb["drive_full_days"] == 3 and cb["drive_pad"] is False and cb["drive_days"] == 30, f"lưu drive_full_days + drive_pad ({code})")
r, code = m.save_cam({"id": "b", "name": "B", "url": "rtsp://192.168.0.9/x", "drive_full_days": 31})
ok(code == 400 and "0 đến 30" in r["error"], "từ chối quá 30")
r, code = m.save_cam({"id": "b", "name": "B", "url": "rtsp://192.168.0.9/x", "drive_full_days": ""})
ok(code == 200 and m.cam_by_id()["b"]["drive_full_days"] == 0 and m.cam_by_id()["b"]["drive_pad"] is False, "để trống = 0 (giữ đầy đủ); không gửi drive_pad thì giữ nguyên")
r, code = m.save_cam({"id": "a", "name": "A", "url": "rtsp://192.168.0.9/x"})
ok(m.cam_by_id()["a"]["drive_full_days"] == 3, "không gửi drive_full_days: giữ nguyên")
ok(m.drive_full_of({"drive_full_days": "x"}) == 0 and m.drive_full_of({"drive_full_days": 99}) == 30, "đọc giá trị hỏng an toàn")

shutil.rmtree(T, ignore_errors=True)
print(f"{ok_n[0]} PASS, {ok_n[1]} FAIL")
