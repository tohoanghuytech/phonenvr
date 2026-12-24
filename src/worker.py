#!/usr/bin/env python3
"""PhoneNVR - xử lý nền cho các đoạn đã ghi xong (chạy bằng venv riêng: có OpenCV + NanoDet).

Với mỗi file 15 phút đã ghi xong trong bộ nhớ trong:
  1. Tìm người: chỉ giải mã khung khoá (khoảng 2 giây một khung), chạy NanoDet, bỏ các "người" đứng yên
     suốt cả đoạn (tranh, bao bì in hình người...), bỏ "bóng ma" (vật cố định lúc được lúc không bị nhận là người:
     vùng đó giống ảnh nền của đoạn này và của đoạn bên cạnh), gộp thành các khoảng có người.
  2. Chuẩn bị tiếng: đổi tiếng PCM của MediaMTX sang AAC (.m4a) để trình duyệt/iPhone phát được khi xem lại.
  3. Ảnh: một dải ảnh nhỏ (10 giây một ảnh) để xem trước khi kéo thanh thời gian, và một ảnh rõ nhất
     cho mỗi lần có người (có khung cam quanh người) để hiện trong danh sách.
Kết quả ghi vào META/<camera>/<ngày>.json (+ .m4a, .jpg), không phụ thuộc file đang ở máy hay thẻ.

Chạy liên tục (cctv.py bật lại nếu nó dừng). Chỉ một bản chạy: bản thứ hai thấy khoá thì thoát ngay.
"""
import fcntl, glob, json, os, re, subprocess, sys, threading, time
from datetime import date, datetime, timedelta

np = None               # numpy/OpenCV chỉ nạp sau khi giữ được khoá (bản thừa thoát ngay, không tốn CPU)
cv2 = None

APP = os.path.dirname(os.path.abspath(__file__))
REC = os.environ.get("PNVR_REC", "/srv/phonenvr")
SD_DIR = "/mnt/phonenvr_sd/cctv"
META = "/srv/phonenvr-meta"
LOG = "/var/log/phonenvr.log"
LOCK_F = "/run/phonenvr-worker.lock"
VERSION = 4              # tăng khi đổi cách quét -> quét lại các đoạn gần đây (v5 bóng ma 2026-12-11: giữ 4 theo ý người dùng, chỉ áp cho video mới)
SEG_RE = re.compile(r"^\d\d-\d\d-\d\d-\d+\.mp4$")
W = 640                 # khung đưa vào NanoDet (NanoDet tự thu về 416)
KF_GAP = 3.5            # chỉ quét khung khoá cách nhau >= 3,5 giây (khung khoá 2 giây thì lấy 1 bỏ 1: giải mã ít đi một nửa)
# Khung y hệt khung vừa nhận diện (ảnh xám 160px, bù độ sáng: < 0,2% điểm ảnh lệch > 12 mức) -> dùng lại kết quả,
# khỏi chạy NanoDet (~130 ms/khung, phần tốn nhất). Tối đa SKIP_MAX khung liền thì vẫn nhận diện lại một lần.
SKIP_DIFF = 12
SKIP_FRAC = 0.002
SKIP_MAX = 7
SKIP = {"on": False}    # main() bật; test cũ (bộ nhận diện giả trả kết quả khác nhau trên khung y hệt) để tắt
# Xác minh lại bằng YOLOX-S (mạnh hơn NanoDet nhiều, ~2 s/khung trên PhoneNVR) cho những lần "có người" mà NanoDet không chắc:
# khung rõ nhất của lần đó có điểm < VERIFY_BELOW -> YOLOX trên cả khung 640 px; không có người nào trùng chỗ (IoU >= 0,3,
# điểm >= VERIFY_MIN) thì bỏ lần đó. Đo 22/12 trên 63 ô thật: 9/9 ô nhầm (quần áo phơi, xe đẩy) bị loại, 0/51 người thật bị mất;
# mọi ô nhầm có điểm NanoDet <= 0,56. Không có file mô hình thì bỏ qua bước này.
VERIFY_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "yolox_s.onnx")
VERIFY_BELOW = 0.62
VERIFY_MIN = 0.2
VERIFY_IOU = 0.3
HW_ROOT = "/proc/1/root"                    # gốc Android của PhoneNVR (Ubuntu chạy trong chroot)
HW_FFMPEG = "/data/local/phonenvr-hw/ffmpeg"    # ffmpeg Android có MediaCodec (hw/ffmpeg-android.sh): giải mã bằng chip, ~1/3 CPU
HW_DEC = {"hevc": "hevc_mediacodec", "h264": "h264_mediacodec"}
HW_PIX = ("yuv420p", "yuvj420p")            # chỉ hình 8-bit (10-bit: chip ra dạng màu riêng của MediaTek)
HW_BAD = set()                              # loại luồng (codec/dạng màu/cỡ) chip đã hỏng: dùng CPU tới lần worker chạy lại
THRESH = 0.5            # điểm tối thiểu để tính là người
STATIC_IOU = 0.6        # cùng chỗ với nhau ...
STATIC_SHARE = 0.7      # ... trong >= 70% số khung của đoạn -> coi là vật đứng yên, bỏ
PAD = 1.0               # mỗi khung có người tính rộng ra +-1 giây
MERGE_GAP = 4.0         # hai khoảng cách nhau <= 4 giây thì gộp
LEARN_IOU = 0.8         # đồ vật thì khung gần như trùng khít ...
LEARN_SIM = 0.8         # ... và trông giống hệt (so ảnh thu nhỏ); khách khác nhau đứng cùng chỗ thì không giống
LEARN_MIN = 3           # vật ở đúng một chỗ trong >= 3 đoạn ...
LEARN_WINDOW = 8        # ... trong 8 đoạn gần nhất của camera -> coi là đồ vật (đèn, xe đẩy, tranh...)
SCAN_DAYS = 3           # chỉ quét các ngày gần đây
SETTLE = 90             # file không đổi trong 90 giây mới coi là ghi xong
THUMB_STEP = 10         # dải ảnh xem trước: 10 giây một ảnh
THUMB_W = 160
THUMB_COLS = 10
SHOT_W = 320            # ảnh lúc có người
THREADS = 2             # chỉ dùng 2/8 nhân: quét chậm hơn nhưng máy mát, ghi hình không bị ảnh hưởng
HOT_CPU = 65.0          # CPU >= 65°C ...
HOT_BATT = 42.0         # ... hoặc pin >= 42°C -> nghỉ quét cho máy nguội
LOW_BATT = 25           # đang không sạc và pin < 25% -> nghỉ quét (để dành pin cho việc ghi hình)
# Rải đều: không quét hết tốc lực một mạch mà làm một khung rồi nghỉ, sao cho phần làm việc chỉ chiếm DUTY
# thời gian. Việc tồn ít (bình thường: mỗi camera một đoạn) thì quét chậm, tồn nhiều thì nhanh hơn để đuổi kịp.
DUTY_STEPS = ((4, 0.4), (12, 0.6))   # <= 4 đoạn chờ: làm 40% thời gian; <= 12 đoạn: 60%; nhiều hơn: DUTY_MAX
DUTY_MAX = 0.8
COOL_CPU = 60.0         # đang quét dở mà CPU >= HOT_CPU thì dừng tại chỗ tới khi <= 60°C
TEMP_EVERY = 10         # giây giữa hai lần đọc nhiệt độ khi đang quét
IMG_DAYS = 7            # ảnh chỉ giữ 7 ngày (khoảng 0,5 MB mỗi đoạn); khoảng có người thì giữ theo bản ghi
# "Bóng ma": vật cố định (quần áo treo, song sắt...) lúc được lúc không bị nhận là người, rải rác cả đoạn nên
# không bị luật đứng yên ở trên bắt. Vùng của nó trông y như ảnh nền của chính đoạn đó VÀ của các đoạn bên cạnh.
# Người ngồi yên lâu thì cũng thành nền của đoạn đó, nhưng không có ở các đoạn bên cạnh nên vẫn được giữ.
GW = 160                # ảnh xám nhỏ để làm ảnh nền
GHOST_FG = 0.05         # tỉ lệ điểm ảnh khác nền của chính đoạn < 5% ...
GHOST_CTX_FG = 0.12     # ... và khác nền của đoạn bên cạnh < 12% (khác đoạn thì sáng/tối IR lệch chút) ...
GHOST_SCORE = 0.7       # ... và điểm < 0.7 -> có thể là vật
GHOST_DIFF = 20         # mức xám chênh > 20 thì coi là khác nền
GHOST_ACT = 0.015       # ... và suốt đoạn vùng đó gần như không đổi (trung vị tỉ lệ khác nền < 1,5%)
CTX_SPAN = 50 * 60      # ảnh nền của các đoạn trong vòng 50 phút trước/sau
CTX_MAX = 2
GHOST_LOG = None        # đặt thành list để ghi lại các bóng ma đã bỏ (dùng khi thử)


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} [quét] {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def load(p, default):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(tmp, p)


def meta_file(cam, day):
    return os.path.join(META, cam, day + ".json")


def audio_file(cam, day, name):
    return os.path.join(META, cam, day, name[:-4] + ".m4a")


def probe(path):
    """(rộng, cao, có tiếng)"""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "json", path],
                       capture_output=True, text=True, timeout=60)
    st = json.loads(r.stdout or "{}").get("streams", [])
    v = next((s for s in st if s.get("codec_type") == "video"), None)
    a = any(s.get("codec_type") == "audio" for s in st)
    return (v["width"], v["height"], a) if v else (0, 0, a)


def kf_filter(gap):
    """Bộ lọc gói tin: giữ khung khoá đầu tiên rồi mỗi khung khoá cách khung đã giữ >= gap giây, bỏ mọi gói khác.
    ld(0) = giây của khung đã giữ gần nhất, ld(1) = đã giữ khung nào chưa. Dấu phẩy trong biểu thức phải viết \\,"""
    e = f"if(key,if(gte(pts*tb-ld(0),{gap})+eq(ld(1),0),st(1,1)*st(0,pts*tb)*0,1),1)"
    return "noise=drop=" + e.replace(",", "\\,")


def vcodec(path):
    """'codec/dạng màu/rộngxcao' của luồng hình, vd 'hevc/yuvj420p/2560x1440'."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,pix_fmt,width,height",
                        "-of", "json", path], capture_output=True, text=True, timeout=60)
    s = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
    return f"{s.get('codec_name')}/{s.get('pix_fmt')}/{s.get('width')}x{s.get('height')}"


def hw_decoder(path):
    """(tên bộ giải mã MediaCodec, khoá loại luồng) cho file này, hoặc (None, khoá): không có ffmpeg Android, codec khác,
    hình 10-bit (chip trả dạng màu ffmpeg không đọc được), hoặc loại luồng này đã từng hỏng."""
    if not os.access(HW_ROOT + HW_FFMPEG, os.X_OK):
        return None, None
    key = vcodec(path)
    codec, pix = key.split("/")[:2]
    d = HW_DEC.get(codec)
    return (d if d and pix in HW_PIX and key not in HW_BAD else None), key


def keyframes(path, vw, vh, gap=None):
    """Sinh ra (giây tính từ đầu file, ảnh BGR) cho các khung khoá cách nhau >= KF_GAP giây.
    Giải mã bằng chip (MediaCodec) nếu được; không ra khung nào mà CPU giải mã được thì đánh dấu hỏng, dùng CPU."""
    dec, key = hw_decoder(path)
    if dec:
        n = 0
        g = _keyframes(path, vw, vh, gap, dec)
        try:
            for x in g:
                n += 1
                yield x
        finally:
            g.close()
        if n:
            return
    n = 0
    g = _keyframes(path, vw, vh, gap, None)
    try:
        for x in g:
            n += 1
            yield x
    finally:
        g.close()
    if dec and n and key not in HW_BAD:
        HW_BAD.add(key)
        log(f"giải mã bằng chip ({dec}, {key}) không ra hình, loại luồng này từ giờ dùng CPU (tới lần worker chạy lại)")


def _keyframes(path, vw, vh, gap, hw):
    """Bước 1 chỉ chép gói tin (gần như không tốn CPU) và bỏ bớt khung khoá TRƯỚC khi giải mã: camera đặt khung khoá
    2 giây (để mở xem nhanh) thì vẫn chỉ giải mã ~1 khung / 4 giây. Bước 2 giải mã + thu nhỏ: hw = tên bộ giải mã
    MediaCodec -> chạy ffmpeg Android (chroot vào gốc Android), None -> ffmpeg Ubuntu bằng CPU."""
    gap = KF_GAP if gap is None else gap
    h = int(round(W * vh / vw / 2) * 2)
    size = W * h * 3
    p1 = subprocess.Popen(["nice", "-n", "15", "ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", "0:v:0", "-c", "copy",
                           "-bsf:v", kf_filter(gap), "-f", "nut", "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    dec = ["chroot", HW_ROOT, HW_FFMPEG, "-c:v", hw] if hw else ["ffmpeg", "-threads", "2"]
    p = subprocess.Popen(["nice", "-n", "15", *dec, "-v", "info", "-nostats", "-nostdin",
                          "-i", "pipe:0", "-map", "0:v:0", "-vf", f"scale={W}:{h},showinfo", "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"], stdin=p1.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p1.stdout.close()            # chỉ bước 2 đọc; bước 2 dừng sớm thì bước 1 nhận SIGPIPE mà thoát
    pts = []

    def read_err():
        for line in p.stderr:
            m = re.search(rb"pts_time:\s*([-\d.]+)", line)
            if m:
                pts.append(float(m.group(1)))
    th = threading.Thread(target=read_err, daemon=True)
    th.start()
    i = 0
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            for _ in range(50):          # showinfo in ra stderr gần như cùng lúc với khung
                if len(pts) > i:
                    break
                time.sleep(0.01)
            t = pts[i] if len(pts) > i else (pts[-1] + 2 if pts else 0.0)
            yield t, np.frombuffer(buf, np.uint8).reshape(h, W, 3)
            i += 1
    finally:
        p.stdout.close()
        p.wait()
        if p1.poll() is None:
            p1.kill()
        p1.wait()
        th.join(timeout=5)


class Verifier:
    """YOLOX-S (OpenCV model zoo, object_detection_yolox_2022nov.onnx): trả về [(x1, y1, x2, y2, điểm người)]."""
    SIZE = 640

    def __init__(self, path):
        self.net = cv2.dnn.readNet(path)
        g, s = [], []
        for st in (8, 16, 32):
            n = self.SIZE // st
            yv, xv = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
            g.append(np.stack((xv, yv), 2).reshape(-1, 2))
            s.append(np.full((n * n, 1), st))
        self.grid = np.concatenate(g).astype(np.float32)
        self.stride = np.concatenate(s).astype(np.float32)

    def people(self, img, min_score=0.1):
        h, w = img.shape[:2]
        r = min(self.SIZE / h, self.SIZE / w)
        pad = np.full((self.SIZE, self.SIZE, 3), 114, np.uint8)
        pad[:int(h * r), :int(w * r)] = cv2.resize(img, (int(w * r), int(h * r)))
        self.net.setInput(cv2.dnn.blobFromImage(pad))
        o = self.net.forward()[0]
        xy = (o[:, :2] + self.grid) * self.stride
        wh = np.exp(o[:, 2:4]) * self.stride
        sc = o[:, 4] * o[:, 5]                    # có vật * là người (lớp 0)
        k = sc >= min_score
        b = np.concatenate([xy[k] - wh[k] / 2, xy[k] + wh[k] / 2], 1) / r
        return [(*map(float, bb), float(s)) for bb, s in zip(b, sc[k])]


def confirmed(ver, img, boxes):
    """YOLOX thấy người trùng chỗ với ít nhất một ô của NanoDet."""
    return any(p[4] >= VERIFY_MIN and iou(p[:4], b) >= VERIFY_IOU for p in ver.people(img) for b in boxes)


def same_view(g, ref):
    """Hai ảnh xám nhỏ (GW px) gần như y hệt: sau khi bù độ sáng chung, số điểm ảnh lệch > SKIP_DIFF ít hơn SKIP_FRAC."""
    d = g.astype(np.int16) - ref.astype(np.int16)
    d -= np.int16(np.median(d))
    return float(np.count_nonzero(np.abs(d) > SKIP_DIFF)) < SKIP_FRAC * d.size


def iou(a, b):
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def descriptor(img, b):
    """Ảnh thu nhỏ 12x24 (xám, chuẩn hoá) của vùng trong khung: để biết hai lần phát hiện có phải cùng một vật."""
    h, w = img.shape[:2]
    x1, y1, x2, y2 = max(0, int(b[0])), max(0, int(b[1])), min(w, int(b[2])), min(h, int(b[3]))
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    g = cv2.resize(cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY), (12, 24), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    g -= g.mean()
    n = float(np.linalg.norm(g))
    return g / n if n > 1e-3 else None


def similar(d1, d2):
    return d1 is not None and d2 is not None and float(np.dot(d1, d2)) >= LEARN_SIM


def same_thing(b, d, e):
    return iou(b, e["b"]) >= LEARN_IOU and similar(d, e["dv"])


def learn_static(cam, name, clusters):
    """Nhớ các vật bị nhận nhầm là người, qua nhiều đoạn (META/<cam>/static.json).
    clusters: [(khung, ảnh thu nhỏ, số khung)]. Trả về danh sách đồ vật đã học [{"b", "dv"}].
    Đồ vật (đèn, xe đẩy, bao bì in hình) nằm đúng một chỗ và trông y hệt ở nhiều đoạn 15 phút;
    khách khác nhau đứng cùng một chỗ thì không giống nhau nên không bị học nhầm."""
    f = os.path.join(META, cam, "static.json")
    st = load(f, {"seq": 0, "items": []})
    st["seq"] += 1
    seq = st["seq"]
    for e in st["items"]:
        e["dv"] = np.array(e["d"], np.float32)
    for b, d, cnt in clusters:
        if cnt < 3 or d is None:                  # thoáng qua 1-2 khung: bỏ
            continue
        for e in st["items"]:
            if same_thing(b, d, e):
                if name not in e["names"]:
                    e["names"] = (e["names"] + [name])[-LEARN_WINDOW:]
                    e["seqs"] = (e["seqs"] + [seq])[-LEARN_WINDOW:]
                break
        else:
            st["items"].append({"b": [int(v) for v in b], "d": [round(float(x), 3) for x in d], "dv": d,
                                "names": [name], "seqs": [seq]})
    st["items"] = [e for e in st["items"] if seq - e["seqs"][-1] <= 4 * LEARN_WINDOW][-150:]   # quên vật lâu không thấy
    learned, fresh = [], []
    for e in st["items"]:
        if sum(1 for q in e["seqs"] if seq - q < LEARN_WINDOW) >= LEARN_MIN:
            learned.append(e)
            if not e.get("known"):                # vừa học xong: các đoạn trước đó cần quét lại
                e["known"] = True
                fresh += [n for n in e["names"] if n != name]
    save(f, {"seq": seq, "items": [{k: v for k, v in e.items() if k != "dv"} for e in st["items"]]})
    if fresh:
        requeue(cam, set(fresh))
    return learned


def requeue(cam, names):
    """Đánh dấu các đoạn (theo tên file) của camera cần quét lại."""
    n = 0
    for mf in glob.glob(os.path.join(META, cam, "*.json")):
        if os.path.basename(mf) == "static.json":
            continue
        m = load(mf, {})
        hit = [k for k in m if k in names and m[k].get("v") == VERSION]
        for k in hit:
            m[k]["v"] = 0
        if hit:
            save(mf, m)
            n += len(hit)
    if n:
        log(f"{cam}: vừa học thêm đồ vật bị nhận nhầm là người, quét lại {n} đoạn trước đó")


def bg_file(out):
    return os.path.join(out[0], out[1] + "-bg.png")


def seg_time(day, stem):
    try:
        return datetime.strptime(day + " " + stem[:8], "%Y-%m-%d %H-%M-%S")
    except ValueError:
        return None


def ctx_files(out):
    """Ảnh nền đã lưu của các đoạn cùng camera trong vòng CTX_SPAN (trước hoặc sau), gần nhất trước."""
    d, stem = out
    day = os.path.basename(d)
    me = seg_time(day, stem)
    if me is None:
        return []
    cands = []
    for dd in {(me + timedelta(seconds=k)).strftime("%Y-%m-%d") for k in (-CTX_SPAN, 0, CTX_SPAN)}:
        for f in glob.glob(os.path.join(os.path.dirname(d), dd, "*-bg.png")):
            s = os.path.basename(f)[:-7]
            t = seg_time(dd, s)
            if s != stem and t is not None and abs((t - me).total_seconds()) <= CTX_SPAN:
                cands.append((abs((t - me).total_seconds()), f))
    return [f for _, f in sorted(cands)]


def context_bgs(out, shape):
    """Tối đa CTX_MAX ảnh nền của các đoạn bên cạnh (cùng cỡ với ảnh nền đoạn này)."""
    res = []
    for f in ctx_files(out):
        g = cv2.imread(f, cv2.IMREAD_GRAYSCALE)
        if g is not None and g.shape == shape:
            res.append(g.astype(np.int16))
        if len(res) >= CTX_MAX:
            break
    return res


def fg_ratio(g, bg, b, s):
    """Tỉ lệ điểm ảnh trong khung b (toạ độ ảnh W) khác ảnh nền bg; bù trước độ sáng chung của cả khung."""
    diff = g - bg
    diff -= int(np.median(diff))
    x1, y1 = int(b[0] * s), int(b[1] * s)
    x2, y2 = max(x1 + 1, int(np.ceil(b[2] * s))), max(y1 + 1, int(np.ceil(b[3] * s)))
    r = np.abs(diff[y1:y2, x1:x2])
    return float((r > GHOST_DIFF).mean()) if r.size else 1.0


def shot_files(out):
    d, stem = out
    return glob.glob(os.path.join(d, glob.escape(stem) + "-s*.jpg"))


# ----- Vùng nhận diện (trường "zones" của camera, vẽ ở Cài đặt › Camera › Vùng nhận diện) -----
# Mỗi vùng là đa giác, toạ độ chuẩn hoá 0–1 theo cả khung ghi; không có vùng = cả khung (như cũ).
# Lấy CHÂN người (điểm giữa cạnh dưới ô) chứ không lấy tâm ô: camera nhìn chéo xuống thì đầu/thân người đứng ngoài
# cổng vẫn "chồng" lên vùng sân phía sau trong ảnh, còn chỗ chân chạm đất mới cho biết người đứng ở đâu.
# Ô chạm mép dưới khung (người đứng sát camera, chân ra ngoài khung) thì không biết chân ở đâu -> xét thêm tâm ô.
# Lọc ngay sau NanoDet: ô ngoài vùng không tốn mã hoá ảnh, so đồ vật, bóng ma và nhất là YOLOX xác minh.
ZONE_EDGE = 0.02        # cạnh dưới ô cách mép dưới khung < 2% chiều cao -> coi như bị cắt


def cam_zones(cam):
    """Các vùng của camera (đọc cameras.json): [[(x, y), ...], ...]; [] = cả khung. Dữ liệu hỏng -> bỏ qua vùng đó."""
    if not cam:
        return []
    for c in load(os.path.join(APP, "cameras.json"), []):
        if isinstance(c, dict) and c.get("id") == cam:
            out = []
            for poly in c.get("zones") or []:
                try:
                    pts = [(float(x), float(y)) for x, y in poly]
                except (TypeError, ValueError):
                    continue
                if len(pts) >= 3:
                    out.append(pts)
            return out
    return []


def in_poly(x, y, pts):
    """Điểm (x, y) nằm trong đa giác (bắn tia ngang, đếm số cạnh cắt)."""
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def in_zone(b, zones, w, h):
    """Ô người b (x1, y1, x2, y2 theo điểm ảnh của khung w×h) có chân nằm trong một vùng không."""
    cx = min(max((b[0] + b[2]) / 2 / w, 0.0), 1.0)
    fy = min(max(b[3] / h, 0.0), 0.999)
    pts = [(cx, fy)]
    if b[3] >= h * (1 - ZONE_EDGE):
        pts.append((cx, min(max((b[1] + b[3]) / 2 / h, 0.0), 0.999)))
    return any(in_poly(x, y, z) for x, y in pts for z in zones)


def zone_filter(dets, zones, img):
    """Bỏ các ô người ngoài vùng (img: khung đưa vào NanoDet, để biết cỡ). Trả về (ô giữ lại, số ô bỏ)."""
    if not zones or not dets:
        return dets, 0
    h, w = img.shape[:2]
    keep = [d for d in dets if in_zone(d, zones, w, h)]
    return keep, len(dets) - len(keep)


# ---------- "Không phải người": vật quản trị đã đánh dấu trên ảnh sự kiện ----------
# cctv.py ghi META/<cam>/ignore.json {"items": [{"id", "img", "boxes": [[x1, y1, x2, y2] theo khung W px], ...}]}
# và chép ảnh sự kiện (SHOT_W px, có vẽ khung cam) sang META/<cam>/ignore/<img>.jpg. Ảnh mẫu (descriptor) tính ở
# đây từ chính ảnh đó (cctv.py không có OpenCV, và ảnh đã ở sẵn), cắt lõm vào NP_INSET px để bỏ viền khung vẽ dày 2 px;
# phát hiện mới cũng cắt lõm đúng bằng chừng ấy (quy ra khung W px) cho hai bên so cùng một vùng.
# Ngưỡng: IoU >= 0,5 (vật bị xê dịch chút vẫn bắt - xe đẩy ở shopcam xê dịch nên luật "học đồ vật" IoU 0,8 không bắt)
# và giống >= 0,8 như LEARN_SIM: người khác nhau đứng đúng chỗ đó thì trông khác nên vẫn được báo.
NP_IOU = 0.5
NP_SIM = 0.8
NP_INSET = 3            # px ở ảnh sự kiện SHOT_W px (= 6 px ở khung W px)
NP_MAXBOX = 3           # mỗi ảnh sự kiện lưu tối đa 3 ô người (điểm cao trước)
NP_CACHE = {}           # cam -> (mtime ignore.json, [{"b", "dv"}])


def np_inset(b, f, k):
    """Ô b nhân tỉ lệ f rồi lõm vào k px mỗi cạnh."""
    return (b[0] * f + k, b[1] * f + k, b[2] * f - k, b[3] * f - k)


def np_items(cam):
    """Vật đã đánh dấu "không phải người" của camera: [{"b": ô W px, "dv": ảnh mẫu}]. Đọc lại khi ignore.json đổi."""
    f = os.path.join(META, cam, "ignore.json")
    try:
        mt = os.path.getmtime(f)
    except OSError:
        return []
    c = NP_CACHE.get(cam)
    if c and c[0] == mt:
        return c[1]
    st, out = load(f, {}), []
    for e in st.get("items", []) if isinstance(st, dict) else []:
        if not isinstance(e, dict) or not re.match(r"^[0-9a-f]{12}$", str(e.get("img", ""))):
            continue
        img = cv2.imread(os.path.join(META, cam, "ignore", e["img"] + ".jpg"))
        if img is None:
            continue
        s = img.shape[1] / W
        for b in e.get("boxes") or []:
            if not (isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b)):
                continue
            d = descriptor(img, np_inset(b, s, NP_INSET))
            if d is not None:
                out.append({"b": b, "dv": d})
    NP_CACHE[cam] = (mt, out)
    return out


def np_filter(dets, img, items, cnt):
    """Bỏ các phát hiện trùng chỗ (IoU >= NP_IOU) và trông giống (>= NP_SIM) một vật đã đánh dấu; cnt[0] += số đã bỏ."""
    if not items or not dets:
        return dets
    keep = []
    for d in dets:
        near = [e for e in items if iou(d[:4], e["b"]) >= NP_IOU]
        dv = descriptor(img, np_inset(d[:4], 1, NP_INSET * W / SHOT_W)) if near else None
        if dv is not None and any(float(np.dot(dv, e["dv"])) >= NP_SIM for e in near):
            cnt[0] += 1
            continue
        keep.append(d)
    return keep


def shot_boxes(frame, boxes):
    """Ô người của ảnh sự kiện (toạ độ khung W px, số nguyên), điểm cao trước, tối đa NP_MAXBOX."""
    _, fb, _, scores = frame
    sc = {id(b): s for b, s in zip(fb, scores)}
    bs = sorted(boxes, key=lambda b: -sc.get(id(b), 0.0))[:NP_MAXBOX]
    return [[int(round(v)) for v in b[:4]] for b in bs]


def find_people(path, det, cam="", name="", out=None, ver=None):
    """out = (thư mục, tên gốc): có thì ghi ảnh xem trước + ảnh lúc có người."""
    vw, vh, has_audio = probe(path)
    if not vw:
        return None, has_audio
    frames = []                                   # [(t, [boxes], [ảnh thu nhỏ], [điểm])]
    tiles, tile_t, jpgs = [], [], {}              # dải ảnh xem trước; ảnh nén của các khung có phát hiện
    t0, mark = None, 0.0
    grays = []                                    # ảnh xám nhỏ của mọi khung: làm ảnh nền
    ref, since, skipped = None, 0, 0              # (ảnh xám, kết quả) của lần chạy NanoDet gần nhất
    cand = {}                                     # khung có ô người -> ảnh 640 px nén JPEG (để YOLOX xác minh sau)
    zones, outzone = cam_zones(cam), 0            # vùng nhận diện; số ô người bị bỏ vì ngoài vùng
    marked, nmark = (np_items(cam) if cam else []), [0]   # vật đã đánh dấu "không phải người"
    for t, img in keyframes(path, vw, vh):
        tw = time.time()
        t0 = t if t0 is None else t0
        rel = t - t0
        g = None
        if out:
            gh = max(2, int(round(GW * img.shape[0] / img.shape[1])))
            g = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (GW, gh), interpolation=cv2.INTER_AREA)
            grays.append(g)
        if SKIP["on"] and g is not None and ref is not None and since < SKIP_MAX and same_view(g, ref[0]):
            dets = ref[1]                         # khung y hệt khung vừa nhận diện: dùng lại kết quả, khỏi chạy NanoDet
            since += 1
            skipped += 1
        else:
            dets = det.detect(img)
            if g is not None:
                ref, since = (g, dets), 0
        dets, nz = zone_filter(dets, zones, img)   # vùng nhận diện: bỏ ô ngoài vùng trước mọi bước tốn kém
        outzone += nz
        dets = np_filter(dets, img, marked, nmark)
        boxes = [d[:4] for d in dets]
        if ver is not None and boxes:
            okj, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
            if okj:
                cand[len(frames)] = enc
        frames.append((rel, boxes, [descriptor(img, b) for b in boxes], [float(d[4]) if len(d) > 4 else 1.0 for d in dets]))
        if out:
            if rel >= mark:
                th = int(round(THUMB_W * img.shape[0] / img.shape[1] / 2) * 2)
                tiles.append(cv2.resize(img, (THUMB_W, th), interpolation=cv2.INTER_AREA))
                tile_t.append(round(rel, 1))
                mark = (rel // THUMB_STEP + 1) * THUMB_STEP
            if boxes:
                sh = int(round(SHOT_W * img.shape[0] / img.shape[1] / 2) * 2)
                ok, enc = cv2.imencode(".jpg", cv2.resize(img, (SHOT_W, sh), interpolation=cv2.INTER_AREA),
                                       [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok:
                    jpgs[len(frames) - 1] = enc
        pace(time.time() - tw)
    if not frames:
        return {"people": [], "frames": 0, "skipped": 0}, has_audio
    # vật đứng yên: cùng một chỗ trong hầu hết các khung
    clusters = []                                 # [box, ảnh thu nhỏ, số khung]
    for _, boxes, descs, _ in frames:
        seen = set()
        for b, d in zip(boxes, descs):
            for k, c in enumerate(clusters):
                if k not in seen and iou(b, c[0]) >= STATIC_IOU:
                    c[2] += 1
                    seen.add(k)
                    break
            else:
                clusters.append([b, d, 1])
                seen.add(len(clusters) - 1)
    static = [c[0] for c in clusters if len(frames) >= 20 and c[2] >= STATIC_SHARE * len(frames)]
    learned = learn_static(cam, name, clusters) if cam else []

    # bóng ma: chỉ xét khi có ảnh nền của chính đoạn này và của ít nhất một đoạn bên cạnh
    bg, ctx, moving = None, [], None
    if out and len(grays) >= 20:
        stack = np.stack(grays)
        bg = np.median(stack, axis=0).astype(np.uint8)
        os.makedirs(out[0], exist_ok=True)
        cv2.imwrite(bg_file(out), bg)
        ctx = context_bgs(out, bg.shape)
        bg = bg.astype(np.int16)
        if ctx:
            diff = stack.astype(np.int16) - bg
            diff -= np.median(diff.reshape(len(diff), -1), axis=1).astype(np.int16)[:, None, None]   # bù đổi sáng
            moving = np.abs(diff) > GHOST_DIFF   # [khung, y, x]: điểm ảnh khác nền
            del diff
    gs = GW / W
    ghosts = 0

    def region(b):
        x1, y1 = int(b[0] * gs), int(b[1] * gs)
        return slice(y1, max(y1 + 1, int(np.ceil(b[3] * gs)))), slice(x1, max(x1 + 1, int(np.ceil(b[2] * gs))))

    def is_ghost(i, b, sc):
        if moving is None or sc >= GHOST_SCORE:
            return False
        ys, xs = region(b)
        if moving[i, ys, xs].mean() >= GHOST_FG:
            return False
        g = grays[i].astype(np.int16)
        if any(fg_ratio(g, c, b, gs) >= GHOST_CTX_FG for c in ctx):
            return False
        # người ngồi yên vẫn cử động chút ít (tay, đầu) suốt đoạn; quần áo treo, xe đẩy thì gần như không
        return float(np.median(moving[:, ys, xs].mean(axis=(1, 2)))) < GHOST_ACT

    def is_thing(b, d):
        return any(iou(b, s) >= STATIC_IOU for s in static) or any(same_thing(b, d, e) for e in learned)
    spans = []                                    # [đầu, cuối, khung rõ nhất, điểm, khung người]
    for i, (t, boxes, descs, scores) in enumerate(frames):
        ppl = []
        for b, d, sc in zip(boxes, descs, scores):
            if is_thing(b, d):
                continue
            if is_ghost(i, b, sc):
                ghosts += 1
                if GHOST_LOG is not None:
                    GHOST_LOG.append((name, i, [int(v) for v in b], round(sc, 3)))
                continue
            ppl.append((b, sc))
        if ppl:
            best = max(sc for _, sc in ppl)
            a, e = max(0.0, t - PAD), t + PAD
            if spans and a - spans[-1][1] <= MERGE_GAP:
                spans[-1][1] = e
                if best > spans[-1][3]:
                    spans[-1][2:] = [i, best, [b for b, _ in ppl]]
            else:
                spans.append([a, e, i, best, [b for b, _ in ppl]])
    rejected = 0
    if ver is not None:
        keep = []
        for s in spans:
            if s[3] >= VERIFY_BELOW or s[2] not in cand:
                keep.append(s)
                continue
            tw = time.time()
            img = cv2.imdecode(cand[s[2]], cv2.IMREAD_COLOR)
            if confirmed(ver, img, s[4]):
                keep.append(s)
            else:
                rejected += 1
            pace(time.time() - tw)
        spans = keep
    cand.clear()
    res = {"people": [[round(s[0], 1), round(s[1], 1)] for s in spans], "frames": len(frames),
           "skipped": skipped, "rejected": rejected, "static": len(static), "learned": len(learned), "ghost": ghosts, "ctx": len(ctx)}
    if zones:
        res["outzone"] = outzone
    if nmark[0]:
        res["marked"] = nmark[0]                  # số ô bỏ vì trùng vật đã đánh dấu "không phải người"
    if out:
        res.update(save_images(out, tiles, tile_t, spans, jpgs, frames))
    return res, has_audio


def save_images(out, tiles, tile_t, spans, jpgs, frames):
    d, stem = out
    os.makedirs(d, exist_ok=True)
    for f in shot_files(out):                    # quét lại: bỏ ảnh của lần trước
        os.remove(f)
    res = {}
    if tiles:
        th = tiles[0].shape[0]
        rows = (len(tiles) + THUMB_COLS - 1) // THUMB_COLS
        sheet = np.zeros((rows * th, THUMB_COLS * THUMB_W, 3), np.uint8)
        for k, im in enumerate(tiles):
            if im.shape[0] == th:
                r, c = divmod(k, THUMB_COLS)
                sheet[r * th:(r + 1) * th, c * THUMB_W:(c + 1) * THUMB_W] = im
        cv2.imwrite(os.path.join(d, stem + ".jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 50])
        res["thumb"] = {"w": THUMB_W, "h": th, "cols": THUMB_COLS, "t": tile_t}
    shots, sbs = [], []
    for k, (_, _, i, _, boxes) in enumerate(spans):
        enc = jpgs.get(i)
        img = cv2.imdecode(enc, cv2.IMREAD_COLOR) if enc is not None else None
        if img is None:
            shots.append(None)
            sbs.append(None)
            continue
        f = SHOT_W / W
        for b in boxes:
            cv2.rectangle(img, (int(b[0] * f), int(b[1] * f)), (int(b[2] * f), int(b[3] * f)), (60, 146, 251), 2)
        cv2.imwrite(os.path.join(d, f"{stem}-s{k}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 78])
        shots.append(round(frames[i][0], 1))
        sbs.append(shot_boxes(frames[i], boxes))
    if shots:
        res["shots"] = shots                      # thời điểm của ảnh mỗi lần có người (None = không có ảnh)
        res["shot_boxes"] = sbs                   # ô người trên ảnh đó (khung W px), cho nút "Không phải người"
    return res


def make_audio(path, out):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".part.m4a"
    r = subprocess.run(["nice", "-n", "15", "ffmpeg", "-v", "error", "-y", "-i", path, "-map", "0:a:0", "-vn",
                        "-c:a", "aac", "-aac_coder", "fast", "-b:a", "32k", "-f", "mp4", tmp],
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0 or not os.path.exists(tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
        log(f"không đổi được tiếng {path}: {r.stderr.strip()[:150]}")
        return False
    os.replace(tmp, out)
    return True


def pending():
    """Các file đã ghi xong mà chưa xử lý: [(cam, day, path)], mới nhất trước."""
    cams = {c["id"]: c for c in load(os.path.join(APP, "cameras.json"), [])}
    first = (date.today() - timedelta(days=SCAN_DAYS - 1)).isoformat()
    now = time.time()
    out = []
    for cam in os.listdir(REC) if os.path.isdir(REC) else []:
        if cams.get(cam, {}).get("mode", "record") != "record":
            continue
        days = sorted(d for d in os.listdir(os.path.join(REC, cam)) if re.match(r"\d{4}-\d\d-\d\d$", d) and d >= first)
        files = []
        for d in days:
            for n in sorted(os.listdir(os.path.join(REC, cam, d))):
                if SEG_RE.match(n):
                    files.append((d, n))
        if files:
            files.pop()                           # file mới nhất có thể đang ghi
        for d, n in files:
            p = os.path.join(REC, cam, d, n)
            try:
                if now - os.path.getmtime(p) < SETTLE:
                    continue
            except OSError:
                continue
            m = load(meta_file(cam, d), {}).get(n)
            if not m or m.get("v") != VERSION:
                out.append((cam, d, p))
            elif m.get("ctx") == 0 and m.get("people") and not m.get("retry") \
                    and ctx_files((os.path.join(META, cam, d), n[:-4])):
                out.append((cam, d, p))          # lúc quét chưa có ảnh nền đoạn bên cạnh, nay đã có: quét lại một lần
    out.sort(key=lambda x: (x[1], os.path.basename(x[2])), reverse=True)
    return out


def prune_images(cam, day, m):
    """Ngày cũ hơn IMG_DAYS: xoá ảnh, bỏ tham chiếu ảnh trong dữ liệu quét. Trả về True nếu m bị sửa."""
    for f in glob.glob(os.path.join(META, cam, day, "*.jpg")) + glob.glob(os.path.join(META, cam, day, "*-bg.png")):
        os.remove(f)
    hit = False
    for v in m.values():
        if "thumb" in v or "shots" in v:
            v.pop("thumb", None)
            v.pop("shots", None)
            v.pop("shot_boxes", None)
            hit = True
    return hit


def cleanup():
    """Bỏ dữ liệu quét của các file không còn nữa (đã bị xoá khỏi máy và thẻ); ảnh chỉ giữ IMG_DAYS ngày."""
    sd_ok = os.path.isdir(SD_DIR)
    img_from = (date.today() - timedelta(days=IMG_DAYS - 1)).isoformat()
    for mf in glob.glob(os.path.join(META, "*", "*.json")):
        cam, day = os.path.basename(os.path.dirname(mf)), os.path.basename(mf)[:-5]
        if not re.match(r"\d{4}-\d\d-\d\d$", day):     # static.json: dữ liệu đã học, không phải một ngày
            continue
        m = load(mf, {})
        if day < img_from and prune_images(cam, day, m):
            save(mf, m)
        keep = {}
        for n, v in m.items():
            alive = os.path.exists(os.path.join(REC, cam, day, n)) or (sd_ok and os.path.exists(os.path.join(SD_DIR, cam, day, n)))
            if alive or not sd_ok:
                keep[n] = v
            else:
                stem = n[:-4]
                for f in [audio_file(cam, day, n), os.path.join(META, cam, day, stem + ".jpg"),
                          bg_file((os.path.join(META, cam, day), stem))] + shot_files((os.path.join(META, cam, day), stem)):
                    try:
                        os.remove(f)
                    except OSError:
                        pass
        if not keep:
            os.remove(mf)
            try:
                os.rmdir(os.path.join(META, cam, day))
            except OSError:
                pass
        elif len(keep) != len(m):
            save(mf, keep)


def _read(p):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return ""


def cpu_temp():
    """Nhiệt độ CPU cao nhất (°C), hoặc None nếu không đọc được."""
    cpu = []
    for z in glob.glob("/sys/class/thermal/thermal_zone*"):
        t = _read(z + "/temp")
        if "cpu" in _read(z + "/type").lower() and t.lstrip("-").isdigit():
            cpu.append(int(t) / 1000)
    return max(cpu) if cpu else None


PACE = {"on": False, "duty": 1.0, "next_temp": 0.0}   # main() bật; test để tắt (chạy hết tốc lực)


def duty_for(n):
    """Tỉ lệ thời gian được làm việc khi có n đoạn đang chờ quét."""
    return next((d for lim, d in DUTY_STEPS if n <= lim), DUTY_MAX)


def pace(work):
    """Gọi sau mỗi khung, work = số giây vừa làm. Nghỉ cho đúng tỉ lệ, và dừng hẳn khi CPU nóng."""
    if not PACE["on"]:
        return
    if PACE["duty"] < 1:
        time.sleep(min(5.0, work * (1 / PACE["duty"] - 1)))
    now = time.time()
    if now < PACE["next_temp"]:
        return
    PACE["next_temp"] = now + TEMP_EVERY
    t = cpu_temp()
    if t is None or t < HOT_CPU:
        return
    log(f"dừng giữa đoạn: CPU nóng {t:.0f}°C")
    t0 = time.time()
    while True:
        time.sleep(15)
        t = cpu_temp()
        if t is None or t <= COOL_CPU:
            break
    log(f"quét tiếp sau {time.time() - t0:.0f}s nghỉ")


def rest_reason():
    """Lý do nên tạm nghỉ quét (máy nóng / pin yếu), hoặc "" nếu ổn."""
    cpu = cpu_temp()
    if cpu is not None and cpu >= HOT_CPU:
        return f"CPU nóng {cpu:.0f}°C"
    b = "/sys/class/power_supply/battery/"
    bt = _read(b + "temp")
    if bt.lstrip("-").isdigit() and int(bt) / 10 >= HOT_BATT:
        return f"pin nóng {int(bt) / 10:.0f}°C"
    cap = _read(b + "capacity")
    plugged = any(_read(f + "/online") == "1" for f in glob.glob("/sys/class/power_supply/*") if not f.endswith("/battery"))
    if not plugged and cap.isdigit() and int(cap) < LOW_BATT:
        return f"đang không sạc, pin còn {cap}%"
    return ""


def process(det, cam, day, path, ver=None):
    name = os.path.basename(path)
    t = time.time()
    res, has_audio = find_people(path, det, cam, name, (os.path.join(META, cam, day), name[:-4]), ver)
    if res is None:
        res = {"people": [], "frames": 0, "error": "không đọc được hình"}
    af = audio_file(cam, day, name)
    res["audio"] = bool(has_audio) and (os.path.exists(af) or make_audio(path, af))
    res["v"] = VERSION
    mf = meta_file(cam, day)
    m = load(mf, {})
    if m.get(name, {}).get("v") == VERSION:
        res["retry"] = 1                          # đã quét lại một lần (không lặp mãi)
    m[name] = res
    save(mf, m)
    secs = sum(e - a for a, e in res["people"])
    log(f"{cam}/{day}/{name}: {res['frames']} khung"
        + (f" ({res['skipped']} khung y hệt khung trước: khỏi nhận diện)" if res.get("skipped") else "")
        + f", {len(res['people'])} lần có người ({secs:.0f}s)"
        + (f" (YOLOX bỏ {res['rejected']} lần nhận nhầm)" if res.get("rejected") else "")
        + (f" (bỏ {res['outzone']} ô người ngoài vùng nhận diện)" if res.get("outzone") else "")
        + (f" (bỏ {res['marked']} ô trùng vật đã đánh dấu không phải người)" if res.get("marked") else "") + ", "
        f"{'có' if res['audio'] else 'không có'} tiếng, mất {time.time() - t:.0f}s"
        + (f" (rải đều {PACE['duty']:.0%})" if PACE["on"] and PACE["duty"] < 1 else ""))


def main():
    global np
    os.makedirs(META, exist_ok=True)
    lk = open(LOCK_F, "w")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return                                    # đang có bản khác chạy
    for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[k] = str(THREADS)
    try:
        os.nice(10)
    except OSError:
        pass
    sys.path.insert(0, APP)
    global cv2
    import numpy
    import cv2 as _cv2
    from detectors import PersonDetector
    np, cv2 = numpy, _cv2
    cv2.setNumThreads(THREADS)
    det = PersonDetector(THRESH)
    ver = None
    if os.path.exists(VERIFY_MODEL):
        try:
            ver = Verifier(VERIFY_MODEL)
        except Exception as e:  # noqa
            log(f"không nạp được mô hình xác minh YOLOX: {e}")
    log("xác minh lại bằng YOLOX: " + ("bật" if ver else "tắt (thiếu models/yolox_s.onnx)"))
    PACE["on"] = True
    SKIP["on"] = True
    log("bắt đầu chạy")
    last_clean = 0
    resting = ""
    while True:
        why = rest_reason()
        if why != resting:
            log(f"tạm nghỉ quét: {why}" if why else "máy ổn lại, quét tiếp")
            resting = why
        if why:
            time.sleep(120)
            continue
        if time.time() - last_clean > 3600:
            try:
                cleanup()
            except Exception as e:  # noqa
                log(f"lỗi dọn dữ liệu quét: {e}")
            last_clean = time.time()
        todo = pending()
        if not todo:
            time.sleep(60)
            continue
        cam, day, path = todo[0]
        PACE["duty"] = duty_for(len(todo))
        try:
            process(det, cam, day, path, ver)
        except Exception as e:  # noqa
            log(f"lỗi khi quét {path}: {e}")
            mf = meta_file(cam, day)
            m = load(mf, {})
            m[os.path.basename(path)] = {"v": VERSION, "people": [], "frames": 0, "audio": False, "error": str(e)[:200]}
            save(mf, m)


if __name__ == "__main__":
    main()
