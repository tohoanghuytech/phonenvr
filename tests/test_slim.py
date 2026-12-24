# Lưu thẻ bản gọn: hình giữ nguyên từng khung, tiếng PCM -> AAC; lỗi thì chép file gốc; phát lại dùng được tiếng nhúng.
# Cần ffmpeg/ffprobe (có libx264, libx265). Dùng: python3 tests/test_slim.py src/cctv.py
import os, sys, json, shutil, subprocess, tempfile, hashlib, time, importlib.util
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.PTZ_F = T + "/ptz_state.json"
m.REC = T + "/rec"; m.SD_MNT = T + "/sd"; m.SD_DIR = T + "/sd/cctv"; m.CACHE = T + "/cache"; m.META = T + "/meta"
LOGS = []
m.log = lambda s: LOGS.append(s)
m.save(m.CAMS_F, [{"id": "cam", "name": "Cam", "url": "rtsp://x", "archive": True}])
os.makedirs(m.SD_DIR, exist_ok=True)
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
DAY = "2026-12-10"


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)


def mtx_seg(name, vcodec="libx264", secs=20):
    """Giống file MediaMTX ghi: fMP4, hình + tiếng PCM 8 kHz một kênh."""
    d = os.path.join(m.REC, "cam", DAY); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=15", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000",
       "-t", str(secs), "-c:v", vcodec, "-g", "30", *(["-x265-params", "log-level=error"] if vcodec == "libx265" else []),
       "-c:a", "pcm_s16be", "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", p)
    return p


def probe(p, sel, entry):
    return subprocess.run(["ffprobe", "-v", "error", "-select_streams", sel, "-show_entries", entry, "-of", "csv=p=0", p],
                          capture_output=True, text=True).stdout.strip()


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


# 1. H.264 + PCM, chưa có .m4a của worker -> tự mã hoá AAC
src = mtx_seg("08-00-00-000001.mp4")
n0, size0 = m._vpackets(src), os.path.getsize(src)
s = m.slim_copy(src)
ok(s is not None and os.path.exists(s), "H.264 + PCM: làm được bản gọn")
ok(probe(s, "a:0", "stream=codec_name") == "aac", "tiếng đổi sang AAC")
ok(m._vpackets(s) == n0 and probe(s, "v:0", "stream=codec_name") == "h264", f"hình giữ nguyên từng khung ({n0} khung, h264)")
ok(os.path.getsize(s) < size0, f"nhỏ hơn: {size0} -> {os.path.getsize(s)} byte")
ok(os.path.exists(src) and not s.endswith(".mp4"), "không động tới file gốc; file tạm không đuôi .mp4 (cache không dọn nhầm)")
os.remove(s)

# 2. H.265 + PCM, có .m4a của worker -> dùng luôn, gắn hvc1
src2 = mtx_seg("08-15-00-000001.mp4", "libx265")
aud = m.audio_of(src2) or os.path.join(m.META, "cam", DAY, "08-15-00-000001.m4a")
os.makedirs(os.path.dirname(aud), exist_ok=True)
ff("-i", src2, "-map", "0:a:0", "-c:a", "aac", "-b:a", "32k", "-f", "mp4", aud)
ok(m.audio_of(src2) == aud, "có .m4a worker làm sẵn")
s2 = m.slim_copy(src2)
ok(s2 and probe(s2, "v:0", "stream=codec_name,codec_tag_string") == "hevc,hvc1", "H.265: hình giữ nguyên, gắn hvc1 (Safari/iPhone)")
ok(s2 and probe(s2, "a:0", "stream=codec_name") == "aac" and m._vpackets(s2) == m._vpackets(src2), "H.265: tiếng AAC, đủ khung")
os.remove(s2)

# 3. Không có tiếng PCM (đã gọn / chỉ có hình) -> không làm, chép file gốc
d = os.path.join(m.REC, "cam", DAY)
noa = os.path.join(d, "08-30-00-000001.mp4")
ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=15", "-t", "5", "-c:v", "libx264", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", noa)
ok(m.slim_copy(noa) is None, "không có tiếng PCM: không làm bản gọn")
bad = os.path.join(d, "08-45-00-000001.mp4"); open(bad, "wb").write(b"abc" * 1000)
ok(m.slim_copy(bad) is None, "file hỏng: không làm, không văng lỗi")

# 4. Bản gọn hụt khung (giả lập) -> bỏ, ghi log, chép file gốc
real, realk = m._vpackets, m._vpackets_from_key
m._vpackets = lambda p: 299
m._vpackets_from_key = lambda p: 300
LOGS.clear()
ok(m.slim_copy(src) is None and any("không làm được bản gọn" in x for x in LOGS), "hụt khung: bỏ bản gọn, ghi log")
ok(not [f for f in os.listdir(m.CACHE) if f.endswith(".slim.part")], "không để lại file tạm")
m._vpackets, m._vpackets_from_key = real, realk

# 4b. Đoạn bắt đầu giữa GOP (MediaMTX sau khi mất kết nối, vd shopcam 14/12): các gói trước khung khoá đầu
#     không giải mã được ngay cả ở file gốc, ffmpeg bỏ chúng -> vẫn là bản gọn hợp lệ, mốc thời gian giữ nguyên
mid = os.path.join(d, "09-00-00-000001.mp4")
tmpg = os.path.join(T, "g.mp4")
ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=15", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000",
   "-t", "10", "-c:v", "libx264", "-g", "30", "-c:a", "pcm_s16be", "-f", "mp4", tmpg)
ff("-i", tmpg, "-map", "0", "-c", "copy", "-bsf:v", "noise=drop=lt(n\\,10)",
   "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", mid)
flags = probe(mid, "v:0", "packet=flags").split()
ok(flags and "K" not in flags[0] and m._vpackets(mid) == 140, f"đoạn giả mở đầu bằng {flags.index('K__') if 'K__' in flags else '?'} gói không phải khung khoá")
ok(m._vpackets_from_key(mid) == 140 - flags.index("K__"), "đếm khung xem được từ khung khoá đầu tiên")
LOGS.clear()
sm = m.slim_copy(mid)
ok(sm is not None and not LOGS, "bắt đầu giữa GOP: vẫn làm được bản gọn, không báo lỗi")
ok(sm and m._vpackets(sm) == m._vpackets_from_key(mid), "bản gọn đủ mọi khung xem được")
k0 = float(next(l for l in probe(mid, "v:0", "packet=pts_time,flags").split() if "K" in l).split(",")[0])
st = sm and float(probe(sm, "v:0", "stream=start_time") or 0)
ok(sm and abs(st - k0) < 0.1 and k0 > 1, f"hình vẫn bắt đầu đúng giây thứ {st} (không bị kéo về 0, khớp giờ thật)")
sm and os.remove(sm)
nok = os.path.join(d, "09-05-00-000001.mp4")
ff("-i", tmpg, "-map", "0", "-c", "copy", "-bsf:v", "noise=drop=lt(n\\,31)+gt(n\\,40)",
   "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", nok)
LOGS.clear()
ok(m._vpackets_from_key(nok) == 0 and m.slim_copy(nok) is None and any("không có khung khoá" in x for x in LOGS),
   "đoạn không có khung khoá: giữ file gốc, log rõ lý do")
os.remove(mid); os.remove(nok)

# 5. move_file: thẻ nhận bản gọn, bản trong máy xoá, index.json có thời lượng
h_src = sha(src)
ok(m.move_file("cam", DAY, src, {"08-00-00-000001.mp4": 20.0}), "move_file thành công")
dst = os.path.join(m.SD_DIR, "cam", DAY, "08-00-00-000001.mp4")
ok(os.path.exists(dst) and not os.path.exists(src), "thẻ có file, máy đã xoá bản gốc")
ok(os.path.getsize(dst) < size0 and probe(dst, "a:0", "stream=codec_name") == "aac" and m._vpackets(dst) == n0, "file trên thẻ là bản gọn, đủ khung")
ok(json.load(open(os.path.join(m.SD_DIR, "cam", DAY, "index.json"))).get("08-00-00-000001.mp4") == 20.0, "index.json giữ thời lượng")
ok(not [f for f in os.listdir(m.CACHE) if f.endswith(".slim.part")], "dọn file tạm sau khi chép")

# 6. move_file với file hỏng -> chép nguyên byte như trước
h_bad = sha(bad)
ok(m.move_file("cam", DAY, bad, {}) and sha(os.path.join(m.SD_DIR, "cam", DAY, "08-45-00-000001.mp4")) == h_bad, "file không làm gọn được: chép nguyên byte")

# 7. SLIM_SD=False -> chép nguyên byte
src3 = mtx_seg("09-00-00-000001.mp4", secs=5); h3 = sha(src3)
m.SLIM_SD = False
ok(m.move_file("cam", DAY, src3, {}) and sha(os.path.join(m.SD_DIR, "cam", DAY, "09-00-00-000001.mp4")) == h3, "tắt SLIM_SD: chép nguyên byte")
m.SLIM_SD = True

# 8. Phát lại file trên thẻ không còn .m4a rời: dùng tiếng AAC nhúng (trước đây sẽ mất tiếng)
ok(m.audio_of(dst) is None, "file trên thẻ chưa có .m4a rời")
clip = m.ensure_clip(dst)
ok(clip != dst and probe(clip, "a:0", "stream=codec_name") == "aac" and probe(clip, "v:0", "stream=codec_name") == "h264", "phát lại: có tiếng nhúng + hình")
# có .m4a rời -> vẫn dùng .m4a như cũ
dst2 = os.path.join(m.SD_DIR, "cam", DAY, "08-15-00-000001.mp4")
ok(m.move_file("cam", DAY, src2, {}) and m.audio_of(dst2) == aud, "H.265 lên thẻ, .m4a rời vẫn tìm được")
clip2 = m.ensure_clip(dst2)
ok(probe(clip2, "a:0", "stream=codec_name") == "aac" and probe(clip2, "v:0", "stream=codec_tag_string") == "hvc1", "phát lại H.265: tiếng + hvc1")
# file gốc kiểu MediaMTX (PCM) vẫn phát như cũ: chỉ hình
src4 = mtx_seg("09-15-00-000001.mp4", secs=5)
clip4 = m.ensure_clip(src4)
ok(probe(clip4, "a", "stream=codec_name") == "" and probe(clip4, "v:0", "stream=codec_name") == "h264", "file MediaMTX chưa quét: như cũ, chỉ hình")


# ---------- 9. Bản gọn trên BỘ NHỚ TRONG cho mọi camera (slim_pass) ----------
DAY2, now = "2026-12-11", time.time()
d2 = os.path.join(m.REC, "cam2", DAY2); os.makedirs(d2, exist_ok=True)
segs = {}
for n, age, scanned in (("07-00-00-000001.mp4", 7200, True), ("07-15-00-000001.mp4", 7200, True), ("07-30-00-000001.mp4", 60, True),
                        ("07-45-00-000001.mp4", 7200, False), ("08-00-00-000001.mp4", 4 * 3600, False), ("08-15-00-000001.mp4", 5, False)):
    p = os.path.join(d2, n); shutil.copy(mtx_seg("tmp.mp4", secs=6), p); os.utime(p, (now - age, now - age)); segs[n] = (p, scanned)
meta = {n: {"people": []} for n, (_, sc) in segs.items() if sc}
os.makedirs(os.path.join(m.META, "cam2"), exist_ok=True); m.save(os.path.join(m.META, "cam2", DAY2 + ".json"), meta)
m.mtx_list = lambda cam, a=None, b=None: [{"start": f"{DAY2}T07:00:00+07:00", "duration": 4 * 3600}]   # MediaMTX: một khoảng liền
os.remove(os.path.join(m.REC, "cam", DAY, "tmp.mp4"))
sizes = {n: os.path.getsize(p) for n, (p, _) in segs.items()}
pk = m._vpackets(segs["07-00-00-000001.mp4"][0])
done = m.slim_pass()
ac = lambda n: probe(segs[n][0], "a:0", "stream=codec_name")
ok(ac("07-00-00-000001.mp4") == "aac" and ac("07-15-00-000001.mp4") == "aac", f"đoạn đã quét, ghi xong: thay bằng bản gọn ({done} đoạn)")
ok(m._vpackets(segs["07-00-00-000001.mp4"][0]) == pk and os.path.getsize(segs["07-00-00-000001.mp4"][0]) < sizes["07-00-00-000001.mp4"], "bản gọn trong máy: đủ khung, nhỏ hơn")
ok(ac("07-30-00-000001.mp4").startswith("pcm"), "đoạn vừa ghi xong (< 3 phút): chưa đụng")
ok(ac("07-45-00-000001.mp4").startswith("pcm"), "worker chưa quét, mới 2 giờ: chờ worker")
ok(ac("08-00-00-000001.mp4") == "aac", "worker chưa quét quá 3 giờ: vẫn làm gọn")
ok(ac("08-15-00-000001.mp4").startswith("pcm"), "đoạn mới nhất (đang ghi): không đụng")
idx = m.load(os.path.join(d2, "index.json"), {})
ok(idx.get("07-00-00-000001.mp4") == 900.0 and idx.get("07-15-00-000001.mp4") == 900.0, f"ghi thời lượng vào index.json trước khi thay: {idx}")
m.mtx_list = lambda cam, a=None, b=None: []          # MediaMTX không còn biết các đoạn đã thay
du = m.durations_for("cam2", DAY2)
ok(du["07-00-00-000001.mp4"] == 900.0 and du["07-15-00-000001.mp4"] == 900.0, "durations_for lấy index.json, không phụ thuộc MediaMTX")
# index.json ghi sai từ bản cũ (0,03 giây): đo lại bằng ffprobe và sửa index.json
m.write_index(d2, {"07-15-00-000001.mp4": 0.03})
du = m.durations_for("cam2", DAY2)
ok(5 < du["07-15-00-000001.mp4"] < 7, f"thời lượng < 1 giây trong index.json: đo lại bằng ffprobe ({du['07-15-00-000001.mp4']})")
ok(5 < m.load(os.path.join(d2, "index.json"), {})["07-15-00-000001.mp4"] < 7, "index.json được sửa luôn")
# MediaMTX: khoảng trước kết thúc 20 ms sau lúc file sau bắt đầu -> không được lấy nhầm khoảng đó
m.mtx_list = lambda cam, a=None, b=None: [{"start": f"{DAY2}T07:00:00+07:00", "duration": 45 * 60 + 0.02},
                                          {"start": f"{DAY2}T07:45:00.000001+07:00", "duration": 3600}]
_idx = m.load(os.path.join(d2, "index.json"), {}); m.save(os.path.join(d2, "index.json"), {k: v for k, v in _idx.items() if k != "07-45-00-000001.mp4"})
du = m.durations_for("cam2", DAY2)
ok(du["07-45-00-000001.mp4"] == 900.0, f"khoảng MediaMTX chồng nhau ở chỗ nối file: vẫn ra 900 giây ({du['07-45-00-000001.mp4']})")
m.save(os.path.join(d2, "index.json"), _idx)
m.mtx_list = lambda cam, a=None, b=None: []
mt = os.path.getmtime(segs["07-00-00-000001.mp4"][0])
ok(m.slim_pass() == 0 and os.path.getmtime(segs["07-00-00-000001.mp4"][0]) == mt, "lượt sau: không làm lại đoạn đã xét")
ok(not [f for f in os.listdir(m.CACHE) if f.endswith(".slim.part")], "không sót file tạm")
# chuyển thẻ đoạn đã gọn: chép nguyên (không làm lại), thẻ giữ thời lượng
m.mtx_list = lambda cam, a=None, b=None: [{"start": f"{DAY2}T07:00:00+07:00", "duration": 4 * 3600}]
p0 = segs["07-00-00-000001.mp4"][0]; h0 = sha(p0)
m.save(m.CAMS_F, [{"id": "cam2", "name": "Cam2", "url": "rtsp://x", "archive": True}])
m.sd_mount = lambda: True; m.sd_mounted = lambda: True   # giả lập thẻ đã gắn
m.evict("cam2", DAY2, [p0, segs["07-15-00-000001.mp4"][0]], "thử")
dsd = os.path.join(m.SD_DIR, "cam2", DAY2, "07-00-00-000001.mp4")
ok(os.path.exists(dsd) and sha(dsd) == h0, "đoạn đã gọn lên thẻ: chép nguyên byte")
ok(m.load(os.path.join(m.SD_DIR, "cam2", DAY2, "index.json"), {}).get("07-00-00-000001.mp4") == 900.0, "thẻ giữ đúng thời lượng")
# hết đoạn trong ngày: xoá luôn index.json và thư mục
m.evict("cam2", DAY2, [segs[n][0] for n in segs if os.path.exists(segs[n][0])], "thử")
ok(not os.path.exists(d2), "ngày hết đoạn: xoá index.json + thư mục (không để thư mục rỗng)")
# giới hạn mỗi lượt
d3 = os.path.join(m.REC, "cam3", DAY2); os.makedirs(d3, exist_ok=True)
for i in range(m.SLIM_BATCH + 3):
    p = os.path.join(d3, f"09-{i:02d}-00-000001.mp4"); shutil.copy(mtx_seg("tmp.mp4", secs=3), p); os.utime(p, (now - 9 * 3600, now - 9 * 3600))
os.remove(os.path.join(m.REC, "cam", DAY, "tmp.mp4"))
ok(m.slim_pass() == m.SLIM_BATCH, f"mỗi lượt tối đa {m.SLIM_BATCH} đoạn (PhoneNVR yếu)")
m.SLIM_SD = False
ok(m.slim_pass() == 0, "SLIM_SD=False: tắt hẳn")

shutil.rmtree(T)
