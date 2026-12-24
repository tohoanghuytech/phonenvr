# keyframes(): bỏ bớt khung khoá TRƯỚC khi giải mã (khung khoá 2 giây -> quét ~1 khung / 4 giây), chạy ffmpeg thật.
# Chạy trên PhoneNVR: /opt/phonenvr/venv/bin/python tests/test_worker6.py /opt/phonenvr/worker.py
import sys, os, subprocess, tempfile, time, importlib.util
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
import numpy, cv2
w.np, w.cv2 = numpy, cv2
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
T = tempfile.mkdtemp()
encs = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout


def clip(name, codec, extra):
    p = os.path.join(T, name)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=15", "-t", "20",
                    "-c:v", codec, "-preset", "ultrafast", *extra, "-pix_fmt", "yuv420p", "-movflags", "+frag_keyframe+empty_moov", p], check=True)
    return p


cases = [("h264.mp4", "libx264", ["-g", "30", "-keyint_min", "30", "-sc_threshold", "0", "-bf", "0"])]
if "libx265" in encs:
    cases.append(("hevc.mp4", "libx265", ["-x265-params", "keyint=30:min-keyint=30:scenecut=0:bframes=0:log-level=error", "-tag:v", "hvc1"]))
else:
    print("(không có libx265: bỏ phần H.265)")

ok(w.KF_GAP == 3.5, "mặc định cách nhau >= 3,5 giây")
ok("\\," in w.kf_filter(3.5) and "," not in w.kf_filter(3.5).replace("\\,", ""), "dấu phẩy trong bộ lọc được thoát (không bị hiểu là nhiều bộ lọc)")
w.LOG = os.path.join(T, "log")
HW = os.access(w.HW_ROOT + w.HW_FFMPEG, os.X_OK)
print("(có ffmpeg Android: thử cả chip lẫn CPU)" if HW else "(không có ffmpeg Android: chỉ thử CPU)")
REAL_HW = w.HW_FFMPEG
for name, codec, extra in cases:
    p = clip(name, codec, extra)
    vw, vh, _ = w.probe(p)
    imgs = {}
    for mode in (["chip", "cpu"] if HW else ["cpu"]):
        w.HW_FFMPEG = REAL_HW if mode == "chip" else "/khong/co"
        tag = f"{name} [{mode}]"
        ok((w.hw_decoder(p)[0] is not None) == (mode == "chip"), f"{tag}: chọn bộ giải mã {w.hw_decoder(p)}")
        fr = list(w.keyframes(p, vw, vh))
        imgs[mode] = fr[0][1] if fr else None
        ts = [round(t - fr[0][0], 1) for t, _ in fr]
        ok(ts == [0, 4, 8, 12, 16], f"{tag}: khung khoá 2 s -> quét 0,4,8,12,16 ({ts})")
        ok(fr and fr[0][1].shape == (360, 640, 3), f"{tag}: ảnh 640x360 BGR ({fr[0][1].shape if fr else None})")
        all_ = [round(t - fr[0][0], 1) for t, _ in w.keyframes(p, vw, vh, gap=0)]
        ok(all_ == [0, 2, 4, 6, 8, 10, 12, 14, 16, 18], f"{tag}: gap=0 -> mọi khung khoá ({all_})")
        four = [round(t, 1) for t, _ in w.keyframes(p, vw, vh, gap=4.0)]
        ok(len(four) == 5, f"{tag}: gap đúng bằng khoảng 2 khung khoá vẫn lấy 1 bỏ 1 ({four})")
        # dừng giữa chừng: không treo, không để lại tiến trình ffmpeg
        g = w.keyframes(p, vw, vh)
        next(g); g.close()
        time.sleep(0.5)
        left = subprocess.run(["pgrep", "-f", p + "|phonenvr-hw/ffmpeg"], capture_output=True, text=True).stdout.split()
        ok(not left, f"{tag}: dừng sớm thì mọi tiến trình ffmpeg đều thoát ({left})")
    if HW and imgs.get("chip") is not None and imgs.get("cpu") is not None:
        d = float(numpy.abs(imgs["chip"].astype(int) - imgs["cpu"].astype(int)).mean())
        ok(d < 6, f"{name}: ảnh giải mã bằng chip giống ảnh giải mã bằng CPU (lệch trung bình {d:.2f}/255)")
    w.HW_FFMPEG = REAL_HW
    ok(not w.HW_BAD, f"{name}: chip giải mã được thật, không phải lặng lẽ quay về CPU ({w.HW_BAD})")

if HW:
    p = os.path.join(T, "hevc.mp4" if len(cases) > 1 else "h264.mp4")
    real = dict(w.HW_DEC)
    w.HW_DEC = {k: k + "_khongco" for k in real}
    fr = list(w.keyframes(p, 640, 360))
    key = w.vcodec(p)
    ok(len(fr) == 5 and w.HW_BAD == {key}, f"chip lỗi -> quay về CPU, vẫn đủ 5 khung, chỉ nhớ loại luồng này hỏng ({len(fr)}, {w.HW_BAD})")
    other = os.path.join(T, "h264.mp4")
    w.HW_DEC = real
    ok(w.hw_decoder(other)[0] == "h264_mediacodec", "loại luồng khác vẫn dùng chip")
    w.HW_DEC = {k: k + "_khongco" for k in real}
    ok("không ra hình, loại luồng này từ giờ dùng CPU" in open(w.LOG).read(), "ghi log một lần khi chuyển sang CPU")
    ok(w.hw_decoder(p)[0] is None, "lần sau không thử chip nữa cho loại luồng đó")
    w.HW_DEC, w.HW_BAD = real, set()
    bad = os.path.join(T, "bad2.mp4"); open(bad, "wb").write(b"\0" * 1000)
    real_vc = w.vcodec
    w.vcodec = lambda path: "hevc/yuv420p/640x360"
    ok(list(w.keyframes(bad, 640, 360)) == [] and not w.HW_BAD, "file hỏng: cả chip lẫn CPU đều không ra -> không đánh dấu chip hỏng")
    w.vcodec = real_vc

# khung khoá thưa hơn gap (camera GOP 4 s) -> giữ hết như trước
p = clip("g4.mp4", "libx264", ["-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-bf", "0"])
ts = [round(t, 1) for t, _ in w.keyframes(p, 640, 360)]
ok(len(ts) == 5, f"khung khoá 4 s -> giữ cả 5 khung ({ts})")
# file hỏng: không ra khung nào, không treo
bad = os.path.join(T, "bad.mp4"); open(bad, "wb").write(b"\0" * 1000)
ok(list(w.keyframes(bad, 640, 360)) == [], "file hỏng: không có khung, không treo")
# hình 10-bit (như sidecam Main 10): không thử chip, CPU giải mã
if "libx265" in encs:
    p10 = os.path.join(T, "m10.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=15", "-t", "8", "-c:v", "libx265", "-preset", "ultrafast",
                    "-x265-params", "keyint=30:log-level=error", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1", p10], check=True)
    w.HW_BAD = set()
    ok(w.hw_decoder(p10)[0] is None and (not HW or "yuv420p10le" in w.hw_decoder(p10)[1]), f"10-bit: không dùng chip ({w.hw_decoder(p10)})")
    ok(len(list(w.keyframes(p10, 640, 360))) == 2 and not w.HW_BAD, "10-bit: CPU giải mã, không đánh dấu hỏng")
subprocess.run(["rm", "-rf", T])
