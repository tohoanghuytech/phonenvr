"""PhoneNVR tự phát hiện người TRỰC TIẾP cho camera không tự báo chuyển động (Yoosee, V380...): không ghi video, chỉ lưu ảnh.

cctv.py quyết định camera nào (trường "live_detect" của camera, khung giờ "live_hours") và ghi danh sách vào WANT_F
mỗi vòng lịch; tiến trình này (venv OpenCV như worker.py, dùng lại NanoDet / YOLOX / vùng nhận diện / "không phải người"
của worker) kéo LUỒNG PHỤ qua MediaMTX (127.0.0.1:8554), giải mã bằng chip (MediaCodec, như worker) ra LIVE_FPS khung/giây:
  1. so ảnh xám nhỏ với khung trước: không có chuyển động -> khỏi nhận diện (gần như mọi lúc);
  2. có chuyển động -> NanoDet (tối đa DET_GAP giây/lần); ô người phải có chuyển động BÊN TRONG ô (vật đứng yên bị nhận
     nhầm như quần áo phơi không báo khi chỉ có cây lay chỗ khác), nằm trong vùng nhận diện, không trùng vật đã đánh dấu;
  3. NanoDet không chắc (< VERIFY_BELOW) -> YOLOX xác minh;
  4. có người -> lưu ảnh /srv/phonenvr-snaps/<id>/<ngày>/<HHMMSS>.jpg + index.json {"t", "f", "p": 1, "s": điểm} – cùng chỗ
     và cùng dạng ảnh chuyển động của camera SDK, xem ở trang Sự kiện; cctv.py gửi Telegram (nếu bật) trong ~30 giây.
Đo 22/12 trên PhoneNVR (Yoo 2, H.265 640x720, chip): ~0,3 nhân / camera, nhiệt không đổi. Nóng / pin yếu thì nghỉ như worker.
Danh sách quá hạn (cctv.py chết) hoặc rỗng thì dừng mọi luồng; rỗng quá IDLE_EXIT giây thì thoát.
Chạy: /opt/phonenvr/venv/bin/python /opt/phonenvr/livedet.py     Thử 1 path (không lưu gì): ... livedet.py --try <path> [giây]
"""
import fcntl, json, os, subprocess, sys, threading, time
from datetime import datetime

APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP)
import worker as wk  # noqa: E402

WANT_F = "/run/phonenvr-live-want.json"      # cctv.py ghi: {"t": lúc ghi, "cams": [{"id", "name", "path", "hours", "gap"}]}
STATE_F = "/run/phonenvr-live-state.json"    # tiến trình này ghi: {"t", "pid", "rest", "cams": {id: {...}}}
LOCK_F = "/run/phonenvr-live.lock"
SNAPS = "/srv/phonenvr-snaps"
RTSP = "rtsp://127.0.0.1:8554/"
LIVE_FPS = 2            # khung/giây đưa ra từ bộ giải mã
DET_GAP = 1.0           # NanoDet tối đa 1 lần/giây mỗi camera
HOLD = 4.0              # sau lần chuyển động cuối vẫn nhận diện thêm chừng này giây
MOVE_FRAC = 0.02        # >= 2% điểm ảnh trong ô người phải thay đổi
MOTION_FRAC = 0.004     # cả khung: >= 0,4% điểm ảnh (ảnh xám 160 px) thay đổi mới tính là có chuyển động
WANT_STALE = 600        # danh sách cũ hơn 10 phút (cctv.py chết): coi như rỗng
IDLE_EXIT = 120         # không có camera nào quá chừng này giây thì thoát (cctv.py bật lại khi cần)
STALL = 30              # không ra khung nào chừng này giây: dừng ống, nối lại
RETRY = (10, 300)       # nối lại sau 10 giây, giãn dần tới 5 phút
DAY_MAX = 3000          # ảnh / camera / ngày (như ảnh chuyển động SDK)
SHOT_Q = 85
det_lock = threading.Lock()              # NanoDet / YOLOX (OpenCV DNN) dùng chung: một lần một khung


def log(msg):
    wk.log("[trực tiếp] " + msg)


def load(p, d):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def save(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(tmp, p)


def in_hours(h, now=None):
    """Khung giờ "22:00-06:00" (qua nửa đêm được); trống = cả ngày."""
    h = (h or "").strip()
    if not h:
        return True
    now = now or datetime.now()
    try:
        a, b = h.split("-")
        s = int(a[:2]) * 60 + int(a[3:5])
        e = int(b[:2]) * 60 + int(b[3:5])
    except ValueError:
        return True
    t = now.hour * 60 + now.minute
    return s <= t < e if s < e else (t >= s or t < e)


def wanted(now=None):
    """Camera cần theo dõi lúc này (theo WANT_F của cctv.py và khung giờ)."""
    now = now or time.time()
    w = load(WANT_F, {})
    if not isinstance(w, dict) or now - float(w.get("t") or 0) > WANT_STALE:
        return {}
    dt = datetime.fromtimestamp(now)
    return {c["id"]: c for c in w.get("cams") or [] if isinstance(c, dict) and c.get("id") and c.get("path")
            and in_hours(c.get("hours"), dt)}


# ---------------- nguồn khung hình ----------------
def probe(path):
    """(codec, rộng, cao, dạng màu) của luồng hình, hoặc None."""
    try:
        r = subprocess.run(["timeout", "20", "ffprobe", "-v", "error", "-rtsp_transport", "tcp", "-select_streams", "v:0",
                            "-show_entries", "stream=codec_name,width,height,pix_fmt", "-of", "json", RTSP + path],
                           capture_output=True, text=True, timeout=25)
        s = json.loads(r.stdout or "{}").get("streams") or []
    except (subprocess.SubprocessError, ValueError, OSError):
        return None
    if not s or not s[0].get("width"):
        return None
    return s[0].get("codec_name", ""), int(s[0]["width"]), int(s[0]["height"]), s[0].get("pix_fmt", "")


def frames(path, info, stop, hw=True, src=None):
    """Sinh (giờ, ảnh BGR rộng wk.W) ~LIVE_FPS khung/giây. src: thay nguồn RTSP (test: file). Trả về khi hết luồng / stop /
    STALL giây không có khung. Thuộc tính .got của generator không dùng; số khung đếm ở nơi gọi."""
    codec, vw, vh, pix = info
    h = int(round(wk.W * vh / vw / 2) * 2)
    size = wk.W * h * 3
    inp = ["-rtsp_transport", "tcp", "-i", RTSP + path] if src is None else ["-re", "-i", src]
    p1 = subprocess.Popen(["nice", "-n", "10", "ffmpeg", "-v", "error", "-nostdin", *inp, "-map", "0:v:0", "-c", "copy",
                           "-f", "nut", "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    dec_name = wk.HW_DEC.get(codec) if hw else None
    dec = ["chroot", wk.HW_ROOT, wk.HW_FFMPEG, "-c:v", dec_name] if dec_name else ["ffmpeg", "-threads", "1"]
    p = subprocess.Popen(["nice", "-n", "10", *dec, "-v", "error", "-nostats", "-nostdin", "-i", "pipe:0", "-map", "0:v:0",
                          "-vf", f"scale={wk.W}:{h}", "-r", str(LIVE_FPS), "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"],
                         stdin=p1.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    p1.stdout.close()
    last = [time.time()]

    def watch():                                   # luồng treo (camera Wi-Fi mất gói) hoặc được bảo dừng: cắt ống
        while p.poll() is None:
            if stop.is_set() or time.time() - last[0] > STALL:
                for q in (p1, p):
                    if q.poll() is None:
                        q.kill()
                return
            time.sleep(1)
    threading.Thread(target=watch, daemon=True).start()
    try:
        while not stop.is_set():
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            last[0] = time.time()
            yield last[0], wk.np.frombuffer(buf, wk.np.uint8).reshape(h, wk.W, 3)
    finally:
        for q in (p1, p):
            if q.poll() is None:
                q.kill()
            q.wait()


# ---------------- nhận diện ----------------
class Cam:
    """Trạng thái phát hiện của một camera."""

    def __init__(self, c):
        self.c = c
        self.prev = None          # ảnh xám nhỏ khung trước
        self.last_move = 0.0
        self.last_det = 0.0
        self.last_ev = 0.0
        self.st = {"state": "đang mở luồng", "since": int(time.time()), "events": 0, "frames": 0, "hw": None}


def small(img):
    gh = max(2, int(round(wk.GW * img.shape[0] / img.shape[1])))
    return wk.cv2.resize(wk.cv2.cvtColor(img, wk.cv2.COLOR_BGR2GRAY), (wk.GW, gh), interpolation=wk.cv2.INTER_AREA)


def motion_mask(g, prev):
    """Điểm ảnh thay đổi giữa hai ảnh xám nhỏ (bù độ sáng chung như worker.same_view)."""
    d = g.astype(wk.np.int16) - prev.astype(wk.np.int16)
    d -= wk.np.int16(wk.np.median(d))
    return wk.np.abs(d) > wk.SKIP_DIFF


def moved_in(mask, box, shape):
    """Ô người (toạ độ khung shape) có đủ điểm ảnh thay đổi bên trong."""
    mh, mw = mask.shape
    fy, fx = mh / shape[0], mw / shape[1]
    x1, y1 = max(0, int(box[0] * fx)), max(0, int(box[1] * fy))
    x2, y2 = min(mw, int(box[2] * fx + 1)), min(mh, int(box[3] * fy + 1))
    if x2 <= x1 or y2 <= y1:
        return False
    return float(mask[y1:y2, x1:x2].mean()) >= MOVE_FRAC


def check(cam, img, det, ver, now=None):
    """Một khung: trả về danh sách ô người (đã lọc) nếu là MỘT LẦN CÓ NGƯỜI mới cần lưu ảnh, ngược lại []."""
    now = now or time.time()
    g = small(img)
    prev, cam.prev = cam.prev, g
    if prev is None or prev.shape != g.shape:
        return []
    mask = motion_mask(g, prev)
    if mask.mean() >= MOTION_FRAC:
        cam.last_move = now
    if now - cam.last_move > HOLD or now - cam.last_det < DET_GAP:
        return []
    cam.last_det = now
    with det_lock:
        dets = det.detect(img)
    cid = cam.c["id"]
    dets, _ = wk.zone_filter(dets, wk.cam_zones(cid), img)
    dets = wk.np_filter(dets, img, wk.np_items(cid), [0])
    dets = [d for d in dets if moved_in(mask, d, img.shape)]
    if not dets:
        return []
    best = max(float(d[4]) if len(d) > 4 else 1.0 for d in dets)
    if ver is not None and best < wk.VERIFY_BELOW:
        with det_lock:
            if not wk.confirmed(ver, img, [d[:4] for d in dets]):
                return []
    if now - cam.last_ev < max(3, int(cam.c.get("gap") or 10)):
        return []
    cam.last_ev = now
    return dets


def store(cid, img, dets, now=None):
    """Lưu ảnh (có khung người) vào kho ảnh chuyển động. Trả về tên file hoặc None."""
    now = now or time.time()
    dt = datetime.fromtimestamp(now)
    d = os.path.join(SNAPS, cid, dt.strftime("%Y-%m-%d"))
    idx_f = os.path.join(d, "index.json")
    idx = load(idx_f, [])
    idx = idx if isinstance(idx, list) else []
    if len(idx) >= DAY_MAX:
        return None
    os.makedirs(d, exist_ok=True)
    base = dt.strftime("%H%M%S")
    f, k = base + ".jpg", 1
    while os.path.exists(os.path.join(d, f)):
        f, k = f"{base}_{k}.jpg", k + 1
    shot = img.copy()
    for x in dets:
        wk.cv2.rectangle(shot, (int(x[0]), int(x[1])), (int(x[2]), int(x[3])), (0, 200, 255), 2)
    ok, enc = wk.cv2.imencode(".jpg", shot, [wk.cv2.IMWRITE_JPEG_QUALITY, SHOT_Q])
    if not ok:
        return None
    tmp = os.path.join(d, ".tmp-" + f)
    with open(tmp, "wb") as fh:
        fh.write(enc.tobytes())
    os.replace(tmp, os.path.join(d, f))
    best = max(float(x[4]) if len(x) > 4 else 1.0 for x in dets)
    idx.append({"t": int(now), "f": f, "p": 1, "s": round(best, 2)})
    save(idx_f, idx)
    return f


# ---------------- chạy ----------------
def run_cam(cam, stop, det, ver):
    """Một camera: mở luồng, nhận diện, nối lại khi đứt (giãn dần), tới khi stop."""
    cid, path = cam.c["id"], cam.c["path"]
    wait = RETRY[0]
    while not stop.is_set():
        info = probe(path)
        if not info:
            cam.st.update(state="không mở được luồng", since=int(time.time()))
        else:
            key = f"{info[0]}/{info[3]}/{info[1]}x{info[2]}"
            hw = info[0] in wk.HW_DEC and info[3] in wk.HW_PIX and key not in wk.HW_BAD
            n0 = cam.st["frames"]
            cam.st.update(state="đang theo dõi", since=int(time.time()), hw=hw, size=f"{info[1]}x{info[2]}")
            for _, img in frames(path, info, stop, hw):
                cam.st["frames"] += 1
                try:
                    dets = check(cam, img, det, ver)
                    if dets and store(cid, img, dets):
                        cam.st["events"] += 1
                        cam.st["last"] = int(time.time())
                        log(f"{cam.c.get('name', cid)}: có người (điểm {max(float(x[4]) if len(x) > 4 else 1 for x in dets):.2f})")
                except Exception as e:  # noqa
                    log(f"{cid}: lỗi nhận diện: {e}")
                wait = RETRY[0]
            if hw and cam.st["frames"] == n0 and not stop.is_set():
                wk.HW_BAD.add(key)                 # chip không ra khung: lần sau dùng CPU
                log(f"{cid}: chip không giải mã được {key}, chuyển sang CPU")
                continue
            if stop.is_set():
                break
            cam.st.update(state="mất luồng, đang nối lại", since=int(time.time()))
        stop.wait(wait)
        wait = min(RETRY[1], wait * 2)
    cam.st.update(state="đã dừng")


def write_state(cams, rest):
    try:
        save(STATE_F, {"t": int(time.time()), "pid": os.getpid(), "rest": rest,
                       "cams": {cid: x[0].st for cid, x in cams.items()}})
    except OSError:
        pass


def setup():
    """Nạp OpenCV, NanoDet, YOLOX như worker.main()."""
    import numpy
    import cv2
    sys.path.insert(0, wk.APP)
    from detectors import PersonDetector
    wk.np, wk.cv2 = numpy, cv2
    cv2.setNumThreads(1)
    det = PersonDetector(wk.THRESH)
    ver = None
    if os.path.exists(wk.VERIFY_MODEL):
        try:
            ver = wk.Verifier(wk.VERIFY_MODEL)
        except Exception as e:  # noqa
            log(f"không nạp được YOLOX: {e}")
    return det, ver


def main():
    lk = open(LOCK_F, "w")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return                                     # đang có bản khác chạy
    try:
        os.nice(10)
    except OSError:
        pass
    det, ver = setup()
    log("bắt đầu chạy" + (" (YOLOX xác minh: bật)" if ver else ""))
    running = {}                                   # id -> (Cam, Event, Thread)
    idle_since, resting = None, ""
    while True:
        why = wk.rest_reason()
        if why != resting:
            log(f"tạm nghỉ: {why}" if why else "máy ổn lại, theo dõi tiếp")
            resting = why
        want = {} if why else wanted()
        for cid in list(running):
            cam, ev, th = running[cid]
            if cid not in want or want[cid].get("path") != cam.c.get("path"):
                ev.set(); th.join(timeout=10); running.pop(cid)
                log(f"{cam.c.get('name', cid)}: dừng theo dõi")
            else:
                cam.c = want[cid]                  # tên / khoảng cách ảnh đổi: dùng ngay
        for cid, c in want.items():
            if cid not in running:
                cam, ev = Cam(c), threading.Event()
                th = threading.Thread(target=run_cam, args=(cam, ev, det, ver), daemon=True)
                running[cid] = (cam, ev, th)
                th.start()
                log(f"{c.get('name', cid)}: bắt đầu theo dõi ({c['path']})")
        write_state(running, why)
        if not running and not why:
            idle_since = idle_since or time.time()
            if time.time() - idle_since > IDLE_EXIT:
                log("không còn camera nào cần theo dõi: thoát")
                return
        else:
            idle_since = None
        time.sleep(15)


def try_path(path, secs=60):
    """Thử một path (không lưu ảnh): in số khung, số lần có chuyển động / có người, CPU của tiến trình giải mã."""
    det, ver = setup()
    info = probe(path)
    print("luồng:", info)
    if not info:
        return
    cam, stop = Cam({"id": "_try", "path": path, "gap": 3}), threading.Event()
    threading.Timer(secs, stop.set).start()
    n = moves = ppl = 0
    t0 = time.time()
    for _, img in frames(path, info, stop, info[3] in wk.HW_PIX):
        n += 1
        lm = cam.last_move
        if check(cam, img, det, ver):
            ppl += 1
        moves += cam.last_move != lm
    print(f"{n} khung / {time.time() - t0:.0f} s, {moves} khung có chuyển động, {ppl} lần có người")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--try":
        try_path(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 60)
    else:
        main()
