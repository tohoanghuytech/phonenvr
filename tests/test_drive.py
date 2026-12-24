# Dự phòng Google Drive (song song với thẻ nhớ): mọi đoạn đã ghi xong của N ngày gần nhất lên Drive, tiến trình tải,
# _meta, Drive giữ N ngày gần nhất + trần dung lượng, xoá hẳn khỏi PhoneNVR chỉ khi đã lên Drive, xem lại từ Drive.
# Dùng rclone giả (tests/fake_rclone.py). Chạy: python3 tests/test_drive.py src/cctv.py
import os, sys, json, shutil, tempfile, time, importlib.util, socket
from datetime import date, timedelta
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"
m.REC = T + "/rec"; m.SD_MNT = T + "/sd"; m.SD_DIR = T + "/sd/cctv"; m.CACHE = T + "/cache"; m.META = T + "/meta"
m.RCLONE_CONF = T + "/rclone.conf"; m.DRIVE_F = T + "/drive_state.json"
LOGS = []
m.log = lambda s: LOGS.append(s)
SDM0, SDMT0 = m.sd_mounted, m.sd_mount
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


def free_port():
    k = socket.socket(); k.bind(("127.0.0.1", 0)); n = k.getsockname()[1]; k.close(); return n
m.DRIVE_SERVE_PORT = free_port()

TODAY = date.today()
D = [(TODAY - timedelta(days=k)).isoformat() for k in (2, 1, 0)]   # D[0] cũ nhất (ngoài 2 ngày), D[1] hôm qua, D[2] hôm nay
m.save(m.CAMS_F, [{"id": "a", "name": "A", "url": "rtsp://x", "archive": False, "keep_days": 2, "drive_days": 2},
                  {"id": "b", "name": "B", "url": "rtsp://x", "archive": False, "keep_days": 2}])
old = time.time() - 7200


def seg(cam, day, hh, slim=True, age=7200, size=1000):
    d = os.path.join(m.REC, cam, day); os.makedirs(d, exist_ok=True)
    n = f"{hh}-00-00-000001.mp4"; p = os.path.join(d, n)
    open(p, "wb").write(os.urandom(size)); t = time.time() - age; os.utime(p, (t, t))
    if slim:
        m.write_index(d, {n: 900.0})
    return p


onD = lambda cam, day, n: os.path.exists(os.path.join(DRV, "PhoneNVR", cam, day, n))
A0 = [seg("a", D[0], "08")]                                 # ngoài N ngày gần nhất
A1 = [seg("a", D[1], h) for h in ("08", "09")]
A1new = seg("a", D[1], "10", slim=False, age=600)           # chưa làm bản gọn, mới ghi xong
A2 = [seg("a", D[2], "08")]
A2rec = seg("a", D[2], "09", slim=False, age=30)            # đang ghi
B1 = [seg("b", D[1], "08")]
for day in (D[1], D[2]):
    os.makedirs(os.path.join(m.META, "a", day)); m.save(os.path.join(m.META, "a", day + ".json"), {"08-00-00-000001.mp4": {"people": [[10, 20]], "shots": [15]}})
    open(os.path.join(m.META, "a", day, "08-00-00-000001-s0.jpg"), "wb").write(b"jpg-" + day.encode()); open(os.path.join(m.META, "a", day, "x.m4a"), "wb").write(b"a")

ok(m.drive_ready(), "có rclone + rclone.conf: sẵn sàng")
seen = []
_up = m.drive_upload
def spy(cam, day, p):
    seen.append(dict(m.drive_st["q"] or {})); return _up(cam, day, p)
m.drive_upload = spy
n = m.drive_pass()
m.drive_upload = _up
ok(n == 3 and all(onD("a", D[1], os.path.basename(p)) for p in A1) and onD("a", D[2], os.path.basename(A2[0])), f"tải mọi đoạn đã ghi xong của 2 ngày gần nhất, cả hôm nay ({n})")
ok(not onD("a", D[0], os.path.basename(A0[0])), "ngày ngoài N ngày gần nhất: không tải")
ok(not onD("a", D[1], os.path.basename(A1new)) and not onD("a", D[2], os.path.basename(A2rec)), "đoạn chưa làm bản gọn / đang ghi: chờ")
ok(not os.path.exists(os.path.join(DRV, "PhoneNVR", "b")), "camera không bật Drive: không tải")
ok(seen and seen[0]["files"] == 3 and seen[0]["bytes"] == 3000 and seen[0]["done_files"] == 0 and seen[-1]["done_files"] == 2 and seen[-1]["done_bytes"] == 2000,
   f"tiến trình chung: tổng 3 file 3000 byte, đếm dần ({seen[-1] if seen else None})")
ok(m.drive_st["q"] is None and m.drive_st["cur"] is None, "xong lượt: xoá tiến trình")
cur_seen = []
_rp = m.rclone_progress
def rp(args, timeout, cur):
    r = _rp(args, timeout, cur); cur_seen.append(dict(cur)); return r
m.rclone_progress = rp
A1b = seg("a", D[1], "11", size=4000); m.drive_pass(); m.rclone_progress = _rp
ok(cur_seen and cur_seen[-1]["bytes"] == 4000 and cur_seen[-1]["total"] == 4000 and cur_seen[-1]["speed"] == 1e6 and cur_seen[-1]["file"] == f"a/{D[1]}/11-00-00-000001.mp4",
   f"tiến trình từng file: đọc thống kê JSON của rclone ({cur_seen[-1] if cur_seen else None})")
st = m.drive_load()
ok(st["dur"][f"a/{D[1]}"]["08-00-00-000001.mp4"] == 900.0 and st["n"][f"a/{D[1]}"] == 2, "ghi kèm thời lượng + số ngày giữ")
log = open(DRV + ".log").read()
ok("--drive-use-trash=false" in log and "--bwlimit 5.00M" in log and "--use-json-log" in log, "không qua Thùng rác; 40 Mbit/s mặc định; thống kê JSON")
ok(all(m.drive_has("a", D[1], p) for p in A1) and not m.drive_has("a", D[1], A1new), "ghi nhận đúng đoạn đã lên")
# _meta: json + jpg (không m4a), cả hôm nay; hôm nay đổi thì tối đa 30 phút/lần, ngày cũ đổi là đồng bộ lại
mt = os.path.join(DRV, "PhoneNVR", "a", D[1], "_meta")
ok(os.path.isdir(mt) and sorted(os.listdir(mt)) == sorted([D[1] + ".json", "08-00-00-000001-s0.jpg"]), "_meta: dữ liệu sự kiện + ảnh (không kèm tiếng)")
ok(os.path.exists(os.path.join(DRV, "PhoneNVR", "a", D[2], "_meta", D[2] + ".json")), "hôm nay cũng có _meta")
for day in (D[1], D[2]):
    m.save(os.path.join(m.META, "a", day + ".json"), {"08-00-00-000001.mp4": {"people": [[10, 30]], "shots": [15]}, "v": 2}); os.utime(os.path.join(m.META, "a", day + ".json"), (time.time() + 5, time.time() + 5))
m.drive_pass()
rj = lambda day: json.load(open(os.path.join(DRV, "PhoneNVR", "a", day, "_meta", day + ".json")))
ok(rj(D[1]).get("v") == 2 and rj(D[2]).get("v") is None, "json đổi: ngày cũ đồng bộ ngay, hôm nay chờ 30 phút")
ok(m.drive_pass() == 0, "lượt sau: không tải lại")

# chuyển ngày cũ: đã lên Drive -> xoá, không tải lại
m.write_index(os.path.dirname(A1new), {os.path.basename(A1new): 900.0}); os.utime(A1new, (old, old)); m.drive_pass()
logn = len(open(DRV + ".log").read().splitlines())
kept = m.evict("a", D[1], A1 + [A1new, A1b], "chuyển ngày cũ")
ok(kept == 0 and not any(os.path.exists(p) for p in A1), "đã lên Drive: xoá khỏi PhoneNVR")
ok(len(open(DRV + ".log").read().splitlines()) == logn, "không tải lại đoạn đã có")
# ngoài N ngày: Drive cũng không giữ -> xoá như cũ, không tải
kept = m.evict("a", D[0], A0, "chuyển ngày cũ")
ok(kept == 0 and not os.path.exists(A0[0]) and not onD("a", D[0], os.path.basename(A0[0])), "ngày ngoài N ngày: xoá, không tải")
# chưa lên Drive, Drive lỗi -> giữ lại
A1c = seg("a", D[1], "12")
open(DRV + ".fail", "w").close()
kept = m.evict("a", D[1], [A1c], "chuyển ngày cũ")
ok(kept == 1 and os.path.exists(A1c), "chưa lên Drive mà Drive lỗi: GIỮ lại trong máy")
ok(m.drive_st["err"] and "403" in m.drive_st["err"], f"báo lỗi Drive: {m.drive_st['err'][:60]}")
kept = m.evict("a", D[1], [A1c], "bộ nhớ gần đầy", force=True)
ok(kept == 0 and not os.path.exists(A1c) and m.drive_st["lost"] == 1, "bộ nhớ sắp đầy: xoá luôn, ghi nhận 1 file chưa kịp lên Drive")
ok(any("chưa kịp lên Drive" in x for x in LOGS), "log ghi rõ")
os.remove(DRV + ".fail"); m.drive_bad.clear()
A1d = seg("a", D[1], "13")
kept = m.evict("a", D[1], [A1d], "chuyển ngày cũ")
ok(kept == 0 and not os.path.exists(A1d) and onD("a", D[1], os.path.basename(A1d)), "chưa lên Drive: tải ngay rồi mới xoá")
m.DRIVE_EVICT_MAX = 0
A1t = seg("a", D[1], "14"); logn = len(open(DRV + ".log").read().splitlines())
kept = m.evict("a", D[1], [A1t], "chuyển ngày cũ")
ok(kept == 1 and os.path.exists(A1t) and len(open(DRV + ".log").read().splitlines()) == logn, "hết giờ tải bù: giữ lại, không tải thêm")
os.remove(A1t); m.DRIVE_EVICT_MAX = 600
ok(m.evict("b", D[1], B1, "chuyển ngày cũ") == 0 and not os.path.exists(B1[0]), "camera không bật Drive: xoá như cũ")

# xem lại từ Drive: ngày đã rời PhoneNVR
shutil.rmtree(os.path.join(m.REC, "a", D[1]), ignore_errors=True)
os.remove(os.path.join(m.META, "a", D[1] + ".json")); shutil.rmtree(os.path.join(m.META, "a", D[1]))
dd = {x["date"]: x["where"] for x in m.days("a")}
ok(dd.get(D[1]) == ["drive"] and "int" in dd.get(D[2], []), f"danh sách ngày: hôm qua chỉ còn trên Drive ({dd})")
sg = m.segments("a", D[1])
ok([x["name"] if "name" in x else x["url"].split("/")[-1].split("?")[0][:2] for x in sg] and len(sg) == 5 and all(x["src"] == "drive" and x["url"].startswith(f"/media/drive/a/{D[1]}/") for x in sg), f"đoạn của ngày chỉ còn trên Drive: {len(sg)} đoạn, phát từ /media/drive")
ok(sg[0]["dur"] == 900.0 and sg[0]["people"] == [[10, 30]] and sg[0]["shots"] == [15], "thời lượng + dữ liệu có người lấy từ _meta trên Drive")
o = m.drive_open(f"a/{D[1]}/08-00-00-000001.mp4", "bytes=0-9")
r, c = o; body = r.read(); c.close()
ok(r.status == 206 and len(body) == 10 and r.getheader("Content-Range", "").endswith("/1000"), "phát từ Drive: tua được (Range)")
ok(m.drive_thumb("a", D[1], "08-00-00-000001-s0.jpg") == b"jpg-" + D[1].encode(), "ảnh sự kiện lấy từ _meta trên Drive")
ok(m.drive_thumb("a", D[1], "khong-co.jpg") is None, "ảnh không có: None")
st = m.drive_load(); st["meta"].pop(f"a/{D[1]}"); m.save(m.DRIVE_F, st)     # như đối chiếu lỗi 18/12 làm mất mục _meta
ok(m.drive_thumb("a", D[1], "08-00-00-000001-s0.jpg") == b"jpg-" + D[1].encode(), "mất mục _meta trong state: ảnh vẫn lấy từ Drive")
m.drive_reconcile()
ok(f"a/{D[1]}" in m.drive_load()["meta"], "đối chiếu: thêm lại mục _meta theo Drive thật")
ok(m.drive_thumb("x", D[1], "08-00-00-000001-s0.jpg") is None, "ngày không có trên Drive: không hỏi Drive")
sg2 = m.segments("a", D[2])
ok(sg2[0]["src"] == "int" and sg2[0].get("alt", "").startswith(f"/media/drive/a/{D[2]}/08-00-00-000001.mp4"), "đoạn còn trên PhoneNVR mà đã lên Drive: có bản dự phòng (alt)")
ok(not sg2[1].get("alt"), "đoạn chưa lên Drive: không có alt")
p0 = m.drive_srv["p"]; m.drive_srv["t"] = 0

# Drive giữ N ngày gần nhất theo ngày ghi
byid = m.cam_by_id()
m.drive_housekeep(byid, today=TODAY)
ok(onD("a", D[1], "08-00-00-000001.mp4"), "trong 2 ngày gần nhất: giữ")
m.drive_housekeep(byid, today=TODAY + timedelta(days=1))
ok(not os.path.exists(os.path.join(DRV, "PhoneNVR", "a", D[1])) and f"a/{D[1]}" not in m.drive_load()["up"] and f"a/{D[1]}" not in m.drive_load()["meta"],
   "quá 2 ngày gần nhất: xoá hẳn trên Drive (cả _meta)")
ok(onD("a", D[2], "08-00-00-000001.mp4"), "hôm nay: giữ")
# trần dung lượng: xoá ngày cũ nhất trước
A1e = seg("a", D[1], "15"); m.drive_pass()
m.save(m.SET_F, m.settings() | {"drive_max_gb": 5})
os.environ["FAKE_SIZE_ADD"] = str(6 * 10**9); m.drive_st["used_t"] = 0
m.drive_housekeep(byid, today=TODAY)
vl = [x for x in LOGS if "vượt" in x]
ok(len(vl) >= 1 and D[1] in vl[0], f"vượt trần: xoá ngày cũ nhất trước ({vl[:1]})")
os.environ["FAKE_SIZE_ADD"] = "0"; m.save(m.SET_F, m.settings() | {"drive_max_gb": 300}); os.remove(A1e)
for p in A2:
    m.drive_pass()

# thẻ nhớ đọc lỗi: file đó bỏ qua (sau 2 lần lỗi), tải tiếp file khác; lỗi ở bộ nhớ trong (mạng) thì dừng lượt
m.sd_mounted = lambda: True
sdd = os.path.join(m.SD_DIR, "a", D[2]); os.makedirs(sdd, exist_ok=True)
SDp = []
for h in ("05", "06"):
    pth = os.path.join(sdd, f"{h}-00-00-000001.mp4"); open(pth, "wb").write(os.urandom(500)); os.utime(pth, (old, old)); SDp.append(pth)
os.chmod(SDp[0], 0)                                    # đọc không được, như sector thẻ hỏng
n = m.drive_pass()
ok(onD("a", D[2], os.path.basename(SDp[1])) and not onD("a", D[2], os.path.basename(SDp[0])), "file thẻ đọc lỗi: bỏ qua, tải tiếp file sau")
m.drive_pass()
ok(m.drive_bad[SDp[0]][0] == 2 and m.drive_public()["bad"] >= 1 and "thẻ nhớ" in m.drive_st["err"], "lỗi 2 lần: đếm, báo rõ ở thẻ nhớ")
logn = len(open(DRV + ".log").read().splitlines()); m.drive_pass()
ok(not any("copyto " + SDp[0] in x for x in open(DRV + ".log").read().splitlines()[logn:]), "lượt sau: không thử lại file hỏng (6 giờ)")
os.chmod(SDp[0], 0o644); m.drive_bad[SDp[0]] = (2, time.time() - 7 * 3600); m.drive_pass()
ok(onD("a", D[2], os.path.basename(SDp[0])) and SDp[0] not in m.drive_bad, "quá 6 giờ: thử lại, được thì xoá khỏi danh sách lỗi")
shutil.rmtree(os.path.join(m.SD_DIR, "a")); m.sd_mounted = lambda: False

# đối chiếu với Drive thật: bản do mã ứng dụng cũ tải lên không còn thấy -> bỏ khỏi state, tải lại
k2 = f"a/{D[2]}"; n0 = os.path.basename(A2[0])
os.remove(os.path.join(DRV, "PhoneNVR", "a", D[2], n0))
open(os.path.join(DRV, "PhoneNVR", "a", D[2], "07-00-00-000001.mp4"), "wb").write(b"x" * 77)
ok(m.drive_has("a", D[2], A2[0]), "trước đối chiếu: state vẫn tưởng đã có")
ok(m.drive_reconcile() == (1, 1), "đối chiếu: bỏ 1 đoạn không còn, thêm 1 đoạn state chưa biết")
st = m.drive_load()
ok(n0 not in st["up"][k2] and st["up"][k2]["07-00-00-000001.mp4"] == 77 and n0 not in st["dur"].get(k2, {}), "state khớp Drive")
ok(any("đối chiếu" in x for x in LOGS), "log ghi số đoạn bỏ/thêm")
m.drive_st["sync_t"] = time.time(); m.drive_pass()
ok(onD("a", D[2], n0) and m.drive_has("a", D[2], A2[0]), "lượt sau: tải lại đoạn bị thiếu")
open(DRV + ".fail", "w").close(); ok(m.drive_reconcile() is None and n0 in m.drive_load()["up"][k2], "Drive lỗi: không đụng state"); os.remove(DRV + ".fail")
m.drive_st["sync_t"] = 0; logn = len(open(DRV + ".log").read().splitlines()); m.drive_pass()
ok(any(" lsf -R " in " " + x + " " for x in open(DRV + ".log").read().splitlines()[logn:]) and m.drive_st["sync_t"] > 0, "sync_t = 0 (vừa kết nối): lượt tới đối chiếu")

# rclone mồ côi từ lần chạy trước: chỉ dừng rclone dùng rclone.conf này mà cha đã chết (PPid 1)
import subprocess
P = T + "/proc"
def fproc(pid, cmd, ppid):
    os.makedirs(f"{P}/{pid}"); open(f"{P}/{pid}/cmdline", "wb").write(b"\0".join(x.encode() for x in cmd) + b"\0")
    open(f"{P}/{pid}/status", "w").write(f"Name:\trclone\nPPid:\t{ppid}\n")
sl = subprocess.Popen(["sleep", "30"]); sl2 = subprocess.Popen(["sleep", "30"])
fproc(sl.pid, ["rclone", "--config", m.RCLONE_CONF, "serve", "http"], 1)
fproc(sl2.pid, ["rclone", "--config", m.RCLONE_CONF, "copyto"], 4242)          # cha còn sống: không đụng
fproc(999999, ["rclone", "--config", "/khac/rclone.conf", "copyto"], 1)       # rclone khác: không đụng
os.makedirs(P + "/self")
ok(m.drive_orphans(P) == [sl.pid] and sl.wait(5) == -15 and sl2.poll() is None, "dừng đúng rclone mồ côi của PhoneNVR, theo PID")
sl2.kill(); sl2.wait()

# thứ tự: bộ nhớ trong trước (đầy thì bị xoá hẳn), thẻ nhớ sau; thẻ đọc treo: dừng file sau DRIVE_STALL giây, bỏ qua 6 giờ
m.sd_mounted = lambda: True
sdd = os.path.join(m.SD_DIR, "a", D[1]); os.makedirs(sdd, exist_ok=True)
SO = os.path.join(sdd, "03-00-00-000001.mp4"); open(SO, "wb").write(os.urandom(800)); os.utime(SO, (old, old))
IN = seg("a", D[2], "10")
q = m.drive_queue(m.cam_by_id(), m.local_days())
ok([x[3] for x in q] == [IN, SO], f"hàng đợi: bộ nhớ trong (dù mới hơn) trước thẻ nhớ ({[os.path.basename(x[3]) for x in q]})")
m.DRIVE_STALL = 3; open(DRV + ".stall", "w").close()
t0 = time.time(); r = m.drive_upload("a", D[1], SO); dt = time.time() - t0
ok(not r and dt < 15, f"thẻ đọc treo: dừng file sau ~{m.DRIVE_STALL} giây ({dt:.1f}s), không chờ hạn 10 phút")
ok(m.drive_bad[SO][0] == 2 and "đứng" in m.drive_st["err"] and "thẻ nhớ" in m.drive_st["err"], "treo trên thẻ: bỏ qua ngay 6 giờ, báo rõ")
ok(m.drive_st["cur"] is None, "xoá tiến trình file sau khi dừng")
t0 = time.time(); r = m.drive_upload("a", D[2], IN)
ok(not r and m.drive_bad[IN][0] == 1, "treo ở bộ nhớ trong: đếm 1 lần như lỗi thường")
os.remove(DRV + ".stall"); m.DRIVE_STALL = 120; m.drive_bad.clear()
ok(m.drive_upload("a", D[2], IN) and onD("a", D[2], os.path.basename(IN)), "hết treo: tải bình thường")
shutil.rmtree(os.path.join(m.SD_DIR, "a")); m.sd_mounted = lambda: False
# thẻ hỏng tới mức không liệt kê được thư mục (Input/output error): vẫn tải phần bộ nhớ trong
_sd = m.SD_DIR; m.SD_DIR = T + "/sdhong"; open(m.SD_DIR, "w").close(); m.sd_mounted = lambda: True
IN2 = seg("a", D[2], "11")
ok("a" in m.local_days() and D[2] in m.local_days()["a"], "thẻ không đọc được: vẫn thấy ngày trong bộ nhớ trong")
ok(m.drive_pass() >= 1 and onD("a", D[2], os.path.basename(IN2)), "thẻ không đọc được: lượt tải không hỏng, tải phần bộ nhớ trong")
dd = {x["date"]: x["where"] for x in m.days("a")}
ok("int" in dd.get(D[2], []) and "drive" in dd.get(D[2], []), f"thẻ không đọc được: danh sách ngày vẫn trả bộ nhớ trong + Drive ({dd})")
m.SD_DIR = _sd; m.sd_mounted = lambda: False

# tắt dùng thẻ nhớ (sd_on): coi như không có thẻ; camera "lưu thẻ" quá hạn -> lên Drive rồi xoá, không chuyển thẻ
_mnt = m.SD_MNT; m.SD_MNT = "/proc"; m.sd_mounted, m.sd_mount = SDM0, SDMT0   # /proc luôn đang gắn: thấy rõ công tắc
ok(m.sd_on() and m.sd_mounted(), "mặc định: dùng thẻ nhớ")
m.save(m.SET_F, m.settings() | {"sd_on": False})
ok(not m.sd_on() and not m.sd_mounted() and not m.sd_mount(), "tắt dùng thẻ: coi như không có thẻ, không gắn thẻ")
os.makedirs(os.path.join(m.SD_DIR, "a", D[1]), exist_ok=True)
SDx = os.path.join(m.SD_DIR, "a", D[1], "04-00-00-000001.mp4"); open(SDx, "wb").write(b"x" * 300)
ok("sd" not in sum((x["where"] for x in m.days("a")), []) and SDx not in [p for _, p in m.local_files("a", D[1])], "tắt dùng thẻ: không liệt kê/tải từ thẻ")
cs = m.cams(); [c.update(archive=True) for c in cs if c["id"] == "a"]; m.save(m.CAMS_F, cs)
E1 = seg("a", D[1], "16"); LOGS.clear()
kept = m.evict("a", D[1], [E1], "chuyển ngày cũ")
ok(kept == 0 and not os.path.exists(E1) and onD("a", D[1], os.path.basename(E1)) and not os.path.exists(os.path.join(m.SD_DIR, "a", D[1], os.path.basename(E1))),
   "camera bật lưu thẻ + tắt dùng thẻ: tải lên Drive rồi xoá, không chuyển thẻ")
ok(not any("không gắn được thẻ" in x for x in LOGS), "không báo lỗi thiếu thẻ")
open(DRV + ".fail", "w").close(); E2 = seg("a", D[1], "17")
ok(m.evict("a", D[1], [E2], "chuyển ngày cũ") == 1 and os.path.exists(E2), "Drive lỗi: giữ lại trong máy chờ tải"); os.remove(DRV + ".fail"); m.drive_bad.clear(); os.remove(E2)
[c.update(archive=False) for c in cs if c["id"] == "a"]; m.save(m.CAMS_F, cs)
m.save(m.SET_F, m.settings() | {"sd_on": True}); shutil.rmtree(os.path.join(m.SD_DIR, "a"))
m.SD_MNT = _mnt; m.sd_mounted = lambda: False; m.sd_mount = lambda: False

# đổi thư mục trên Drive
ok(m.drive_root() == "PhoneNVR", "thư mục mặc định: PhoneNVR")
ok(m.drive_root_check(" Camera / Nhà ") == "Camera/Nhà", "tên lồng nhau, bỏ khoảng trắng thừa")
bad = 0
for v in ("", "/", "a/../b", "a:b", "x" * 130, 'a"b', "a\\b"):
    try:
        m.drive_root_check(v)
    except ValueError:
        bad += 1
ok(bad == 7, f"tên sai bị từ chối ({bad}/7)")
src_dir = os.path.join(DRV, "PhoneNVR")
os.makedirs(os.path.join(src_dir, "a", D[2]), exist_ok=True); open(os.path.join(src_dir, "a", D[2], "x.mp4"), "w").write("x")
ok(m.drive_rename("PhoneNVR", "Camera/Nhà") is None and os.path.exists(os.path.join(DRV, "Camera", "Nhà", "a", D[2], "x.mp4")) and not os.path.exists(src_dir),
   "đổi tên: chuyển nguyên thư mục trên Drive")
os.makedirs(os.path.join(DRV, "Khác", "a"), exist_ok=True)
err = m.drive_rename("Camera/Nhà", "Khác")
ok(err and "đã có thư mục" in err and os.path.exists(os.path.join(DRV, "Camera", "Nhà", "a")), "tên mới đã có thư mục: từ chối, không chuyển")
ok(m.drive_rename("Chưa có", "Mới") is None, "thư mục cũ chưa có trên Drive: chỉ đổi cài đặt")
m.save(m.SET_F, m.settings() | {"drive_root": "Camera/Nhà"})
ok(m.drive_dir("a", D[2]) == f"gdrive:Camera/Nhà/a/{D[2]}" and m.drive_public()["root"] == "Camera/Nhà", "tải/xoá dùng thư mục mới")
m.drive_run.acquire()
ok("đang tải" in (m.drive_rename("Camera/Nhà", "Z") or ""), "đang tải lên: không đổi, báo thử lại sau")
m.drive_run.release()
m.save(m.SET_F, m.settings() | {"drive_root": "PhoneNVR"})

# đọc token: base64 (rclone thật khi gọi kèm cấu hình) và JSON thô (kiểu cũ)
import base64 as _b64
_tok = {"access_token": "ya29.a", "token_type": "Bearer", "refresh_token": "1//b", "expiry": "2026-12-18T19:31:20+07:00"}
_blob = _b64.urlsafe_b64encode(json.dumps({"token": json.dumps(_tok)}).encode()).decode().rstrip("=")
ok(m.drive_token_parse(f"NOTICE: Got code\nPaste the following into your remote machine --->\n{_blob}\n<---End paste\n") == _tok, "token dạng base64 giữa ---> <--- (như rclone thật)")
ok(m.drive_token_parse(_blob) == _tok and m.drive_token_parse("  " + _blob + "\n") == _tok, "chỉ dán chuỗi base64")
ok(m.drive_token_parse(json.dumps(_tok)) == _tok, "JSON thô kiểu cũ")
ok(m.drive_token_parse("NOTICE: Waiting for code...\nError: failed") is None and m.drive_token_parse("") is None, "không có token: None")

# mã ứng dụng Google riêng (mã chung của rclone hay bị 403 rateLimitExceeded)
CID, SEC = "123456789012-abcdefghij.apps.googleusercontent.com", "GOCSPX-abcDEF_123"
for bad in ({"client_id": "abc", "client_secret": "x"}, {"client_id": CID}, {"client_id": CID, "client_secret": "a b"}, {"client_secret": SEC}):
    try:
        m.drive_client(bad); ok(False, f"mã ứng dụng sai phải bị từ chối: {bad}")
    except ValueError:
        pass
ok(m.drive_client({"client_id": CID, "client_secret": SEC}) == (CID, SEC), "mã ứng dụng đúng")
arg = m.drive_auth_arg(CID, SEC)
ok("=" not in arg and json.loads(_b64.urlsafe_b64decode(arg + "=" * (-len(arg) % 4))) == {"scope": "drive.file", "client_id": CID, "client_secret": SEC}, "tham số authorize: base64 URL không '=', có scope + client")
ok(m.drive_auth_arg() == m.DRIVE_AUTH_ARG0, "không có mã riêng: như cũ")

# kết nối: token
r, c = m.drive_connect({"token": "abc"})
ok(c == 400 and "Mã không đúng" in r["error"], "mã sai: báo lỗi")
r, c = m.drive_connect({"token": 'Paste the following into your remote machine --->\n' + _b64.urlsafe_b64encode(json.dumps({"token": '{"access_token":"ya29.x","token_type":"Bearer","refresh_token":"1//y","expiry":"2026-12-18T12:00:00Z"}'}).encode()).decode().rstrip("=") + '\n<---End paste'})
conf = open(m.RCLONE_CONF).read()
ok(c == 200 and '"refresh_token":"1//y"' in conf and "scope = drive.file" in conf, "dán nguyên đoạn rclone in ra: lưu token, quyền drive.file")
ok(oct(os.stat(m.RCLONE_CONF).st_mode & 0o777) == "0o600", "rclone.conf quyền 600")
ok("client_id" not in conf and m.drive_public()["own_client"] is False, "chưa có mã riêng: dùng mã chung của rclone")
r, c = m.drive_connect({"token": json.dumps(_tok), "client_id": CID, "client_secret": SEC})
conf = open(m.RCLONE_CONF).read()
ok(c == 200 and f"client_id = {CID}" in conf and f"client_secret = {SEC}" in conf and m.drive_public()["own_client"], "kết nối kèm mã riêng: ghi client_id/secret")
r, c = m.drive_connect({"token": json.dumps(_tok)})
ok(c == 200 and f"client_id = {CID}" in open(m.RCLONE_CONF).read(), "kết nối lại không nhập mã: giữ mã riêng đang dùng")
ok(CID not in json.dumps(m.drive_public()) and SEC not in json.dumps(m.drive_public()), "trạng thái không lộ mã riêng")
r, c = m.drive_connect({"token": json.dumps(_tok), "client_id": "sai", "client_secret": SEC})
ok(c == 400 and "Client ID" in r["error"], "mã riêng sai: báo lỗi")
open(DRV + ".fail", "w").close()
r, c = m.drive_connect({"token": '{"access_token":"bad","refresh_token":"bad2"}'})
ok(c == 400 and '"refresh_token":"1//b"' in open(m.RCLONE_CONF).read(), "kết nối thử lỗi: giữ token cũ")
os.remove(DRV + ".fail")
# kết nối không cần máy tính: PhoneNVR chạy rclone authorize, Người dùng dán địa chỉ 127.0.0.1 sau khi bấm Cho phép
import socket
def free_port():
    k = socket.socket(); k.bind(("127.0.0.1", 0)); n = k.getsockname()[1]; k.close(); return n
m.drive_disconnect()
m.DRIVE_AUTH_PORT = free_port(); os.environ["FAKE_AUTH_PORT"] = str(m.DRIVE_AUTH_PORT)
r, c = m.drive_auth_start({"client_id": CID, "client_secret": SEC})
_al = [x for x in open(DRV + ".log").read().splitlines() if x.startswith("authorize")][-1].split()
ok(_al[2] == m.drive_auth_arg(CID, SEC), "authorize chạy với mã riêng")
ok(c == 200 and r["url"].startswith("https://accounts.google.com/") and "drive.file" in r["url"], "bắt đầu: trả link đăng nhập Google")
r, c = m.drive_auth_finish({"url": "http://127.0.0.1:53682/?state=st123"})
ok(c == 400 and "code" in r["error"], "dán thiếu code: báo, phiên vẫn còn")
r, c = m.drive_auth_finish({"url": f"http://evil.example/?state=st123&code=good&scope=x"})
conf = open(m.RCLONE_CONF).read() if os.path.exists(m.RCLONE_CONF) else ""
ok(c == 200 and '"refresh_token":"1//fake"' in conf and "scope = drive.file" in conf and f"client_id = {CID}" in conf, "dán địa chỉ (máy chủ nào cũng chỉ lấy state/code, gửi tới rclone trên PhoneNVR): lưu token + mã riêng")
ok(not any("ya29" in x or "1//fake" in x for x in LOGS), "token không ghi ra log")
ok(m.drive_auth["s"] is None, "xong thì dừng rclone authorize")
r, c = m.drive_auth_finish({"url": "http://127.0.0.1:53682/?state=st123&code=good"})
ok(c == 400 and "hết hạn" in r["error"], "dán lại sau khi xong: phiên đã hết")
m.drive_disconnect()
m.DRIVE_AUTH_PORT = free_port(); os.environ["FAKE_AUTH_PORT"] = str(m.DRIVE_AUTH_PORT)
m.drive_auth_start()
r, c = m.drive_auth_finish({"url": "http://127.0.0.1:53682/?state=st123&code=bad"})
ok(c == 400 and "invalid_grant" in r["error"] and not os.path.exists(m.RCLONE_CONF), "Google từ chối mã: báo lỗi, không lưu gì")
m.DRIVE_AUTH_PORT = free_port(); os.environ["FAKE_AUTH_PORT"] = str(m.DRIVE_AUTH_PORT)
m.drive_auth_start()
r, c = m.drive_auth_finish({"url": "http://127.0.0.1:53682/?error=access_denied&state=st123"})
ok(c == 400 and "access_denied" in r["error"] and m.drive_auth["s"] is None, "bấm Từ chối: báo lỗi, dừng rclone")
# Google trả token chậm (PhoneNVR tải cao): trang thôi chờ nhưng có token vẫn tự kết nối
m.drive_disconnect()
m.DRIVE_AUTH_PORT = free_port(); os.environ["FAKE_AUTH_PORT"] = str(m.DRIVE_AUTH_PORT); os.environ["FAKE_AUTH_DELAY"] = "2"
m.DRIVE_AUTH_WAIT = 0.5
m.drive_auth_start()
r, c = m.drive_auth_finish({"url": "http://127.0.0.1:53682/?state=st123&iss=https://accounts.google.com&code=good&scope=x"})
ok(c == 200 and r.get("pending") and not os.path.exists(m.RCLONE_CONF), "Google chậm: báo đang chờ, chưa lưu")
time.sleep(3)
ok(os.path.exists(m.RCLONE_CONF) and '"refresh_token":"1//fake"' in open(m.RCLONE_CONF).read(), "token về muộn: tự lưu, đã kết nối")
ok(any("chưa nhận được token" in x for x in LOGS) and not any("1//fake" in x or "ya29" in x for x in LOGS), "log ghi chờ, không ghi token")
os.environ["FAKE_AUTH_DELAY"] = "0"; m.DRIVE_AUTH_WAIT = 90
open(m.RCLONE_CONF, "w").write("x")
ok(m.drive_disconnect()[1] == 200 and not os.path.exists(m.RCLONE_CONF) and not m.drive_ready(), "ngắt kết nối: xoá rclone.conf")
ok(m.drive_pass() == 0, "chưa kết nối: không làm gì")
ok(m.drive_days_of({"drive_days": "99"}) == 30 and m.drive_days_of({"drive_days": "x"}) == 0 and m.drive_days_of(None) == 0, "drive_days kẹp 0..30")
p = m.drive_public()
ok(p["conf"] is False and p["cams"] == 1, "trạng thái: chưa kết nối, 1 camera bật Drive")
if m.drive_srv["p"]:
    m.drive_srv["p"].kill()
shutil.rmtree(T, ignore_errors=True)
print(f"test_drive: {ok_n[0]} PASS, {ok_n[1]} FAIL")
