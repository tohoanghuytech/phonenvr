"""Cảnh báo: camera mất kết nối + thông báo có người qua Telegram (khối "Cảnh báo" trong cctv.py).
Mọi lời gọi Telegram đều giả (urlopen bị thay); TG_API trỏ tới tên miền .invalid cho chắc không ra mạng thật.
python3 tests/test_alerts.py src/cctv.py"""
import io, json, os, sys, tempfile, threading, time, importlib.util, urllib.request, urllib.error, urllib.parse
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T; m.PTZ_F = T + "/ptz_state.json"
m.AUTH_F = T + "/auth.json"; m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"; m.REC = T + "/rec"; m.SD_DIR = T + "/sd"
m.META = T + "/meta"; m.ALERT_F = T + "/alerts.json"; m.ALERT_ST_F = T + "/alerts_state.json"; m.TG_INI = T + "/config.ini"
m.TG_API = "https://tg.invalid"
open(T + "/index.html", "w").write("<!DOCTYPE html><title>x</title>")
m.ALLOWED = [m.ipaddress.ip_network("127.0.0.0/8")]
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
logtxt = lambda: open(m.LOG).read() if os.path.exists(m.LOG) else ""

TOK_D = "111111:" + "D" * 35          # token giả của "telegram.ini"
TOK_C = "222222:" + "C" * 35          # token giả ghi đè trong cctv
open(m.TG_INI, "w").write(f"[camera]\nrtsp = rtsp://x\n\n[telegram]\n# chú thích\ntoken = {TOK_D}\nchat_id = -1001234   # nhóm\ntopic_id = 77\n")

# ---------- urlopen giả: chỉ chặn Telegram, còn lại (gọi API thử của test) đi qua ----------
REAL = urllib.request.urlopen
SENT = []          # (url, headers, body)
MODE = {"fail": []}   # danh sách lỗi lần lượt ném ra trước khi trả lời được


class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()


def fake_urlopen(req, *a, **kw):
    url = req.full_url if hasattr(req, "full_url") else str(req)
    if not url.startswith(m.TG_API):
        return REAL(req, *a, **kw)
    SENT.append((url, dict(req.header_items()), req.data or b""))
    if MODE["fail"]:
        e = MODE["fail"].pop(0)
        raise e
    return Resp(json.dumps({"ok": True, "result": {}}).encode())


urllib.request.urlopen = fake_urlopen

# ---------- cấu hình Telegram: mặc định của telegram.ini, ghi đè từng ô ----------
ok(m.alert_conf()["down_on"] is False and m.alert_conf()["people_on"] is False, "mặc định mọi thông báo TẮT")
ok(m.tg_conf() == (TOK_D, "-1001234", "77"), "không ghi đè: lấy token/chat_id/topic_id từ [telegram] của telegram.ini (bỏ chú thích cuối dòng)")
m.save(m.ALERT_F, {"tg_chat": "-1009"})
ok(m.tg_conf() == (TOK_D, "-1009", "77"), "ghi đè chat_id, token vẫn của telegram.ini")
os.remove(m.ALERT_F)
_ini = m.TG_INI; m.TG_INI = T + "/khong-co.ini"
ok(m.tg_conf() == ("", "", "") and m.tg_ini() == {}, "không có file telegram.ini: trống, không lỗi")
m.TG_INI = _ini

# ---------- tg_call: sendMessage / sendPhoto multipart, message_thread_id ----------
SENT.clear()
m.tg_call("sendMessage", {"text": "xin chào"})
u, h, b = SENT[-1]
f = urllib.parse.parse_qs(b.decode())
ok(u == f"{m.TG_API}/bot{TOK_D}/sendMessage" and f["chat_id"] == ["-1001234"] and f["message_thread_id"] == ["77"] and f["text"] == ["xin chào"],
   "sendMessage: chat_id + message_thread_id (topic) + chữ")
img = T + "/a.jpg"; open(img, "wb").write(b"\xff\xd8JPEGGIA\xff\xd9")
m.tg_call("sendPhoto", {"caption": "Có người"}, photo=img, conf=(TOK_C, "-5", ""))
u, h, b = SENT[-1]
ct = {k.lower(): v for k, v in h.items()}.get("content-type", "")
ok(u.endswith(f"/bot{TOK_C}/sendPhoto") and ct.startswith("multipart/form-data; boundary=") and b"JPEGGIA" in b
   and 'name="caption"\r\n\r\nCó người'.encode() in b and b'name="chat_id"\r\n\r\n-5' in b and b"message_thread_id" not in b,
   "sendPhoto multipart: ảnh + chú thích, không topic thì không có message_thread_id")
try:
    m.tg_call("sendMessage", {"text": "x"}, conf=("", "", ""))
    ok(False, "thiếu token: phải báo lỗi")
except ValueError:
    ok(True, "thiếu token/chat_id: báo lỗi, không gọi mạng")

# ---------- thử lại có giới hạn, log không lộ token ----------
SENT.clear(); MODE["fail"] = [urllib.error.URLError("timed out"), urllib.error.HTTPError("u", 502, "Bad Gateway", {}, io.BytesIO(b"{}"))]
r = m.tg_send_now("a", wait=0)
ok(r is True and len(SENT) == 3, f"lỗi mạng / 502: thử lại, lần 3 được ({len(SENT)} lần gọi)")
SENT.clear(); MODE["fail"] = [urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b'{"ok":false,"description":"Unauthorized"}'))] * 3
r = m.tg_send_now("a", wait=0)
ok(r is False and len(SENT) == 1, "401 (sai token): không thử lại")
MODE["fail"] = [urllib.error.URLError("x")] * 5
SENT.clear(); r = m.tg_send_now("a", wait=0); MODE["fail"] = []
ok(r is False and len(SENT) == m.TG_TRIES, f"lỗi mãi: dừng sau {m.TG_TRIES} lần")
ok(TOK_D not in logtxt() and TOK_C not in logtxt() and "Telegram lỗi" in logtxt() and "HTTP 401: Unauthorized" in logtxt(),
   "log ghi lỗi nhưng không có token")
SENT.clear(); m.tg_send_now("b", photo=T + "/khong-co.jpg", wait=0)
ok(SENT and SENT[-1][0].endswith("/sendMessage"), "ảnh không còn: gửi chữ")

# ---------- hàng đợi nền ----------
SENT.clear()
ok(m.tg_send("qua hàng đợi") is True, "tg_send không chặn")
for _ in range(50):
    if SENT:
        break
    time.sleep(0.05)
ok(len(SENT) == 1 and "qua+h" in SENT[0][2].decode(), "luồng nền gửi tin trong hàng đợi")

# ---------- camera mất kết nối ----------
CAMS = [{"id": "a1", "name": "N 1", "url": "rtsp://x", "group": "VL"},
        {"id": "b1", "name": "B 1", "url": "rtsp://y", "group": "Nhà", "url_sub": "rtsp://y2"},
        {"id": "v1", "name": "Chỉ xem", "url": "rtsp://z", "mode": "view"},
        {"id": "d1", "name": "Đã tắt", "url": "rtsp://w", "enabled": False},
        {"id": "s1", "name": "Ngoài lịch", "url": "rtsp://s", "schedule": "00:00-00:01"}]
m.save(m.CAMS_F, CAMS)
READY = {"a1": True, "b1": True, "v1": False, "d1": False, "s1": True, "b1_alt": False}
MTXERR = {"on": False}
m.mtx = lambda method, path, body=None: {"error": "Connection refused"} if MTXERR["on"] else \
    {"items": [{"name": k, "ready": v} for k, v in READY.items()]} if path == "/v3/paths/list" else {"items": []}
TGS = []
real_send = m.tg_send
m.tg_send = lambda text, photo=None: TGS.append((text, photo)) or True
t0 = int(time.time()) - 86400
m.down_check(t0)
ok(m.alert_state()["down"] == {}, "camera chỉ xem / đã tắt / path _alt không sẵn sàng: không coi là mất")
READY["a1"] = False; READY["s1"] = False
m.down_check(t0 + 30)
ok(m.alert_state()["down"]["a1"]["since"] == t0 + 30 and "s1" in m.alert_state()["down"], "camera ghi (cả lúc ngoài lịch ghi) không sẵn sàng: nhớ lúc bắt đầu mất")
ok(m.down_since("a1", t0 + 60) == 0, f"chưa đủ {m.DOWN_SHOW} giây: chưa báo mất")
m.down_check(t0 + 100)
ok(m.down_since("a1", t0 + 100) == t0 + 30 and "N 1: mất kết nối từ" in logtxt(), "đủ 60 giây: down_since = lúc bắt đầu mất, ghi log")
m.down_check(t0 + 30 + 700)
ok(TGS == [], "báo Telegram đang TẮT: không gửi")
m.save(m.ALERT_F, {"down_on": True, "down_min": 10})
m.down_check(t0 + 30 + 500)
ok(TGS == [], "bật báo, mới mất 8 phút 20 giây (< 10): chưa gửi")
m.down_check(t0 + 30 + 601)
ok(len(TGS) == 2 and any("N 1: mất kết nối từ" in x[0] for x in TGS) and TGS[0][1] is None, f"quá 10 phút: gửi 1 tin mỗi camera ({len(TGS)})")
m.down_check(t0 + 30 + 900)
ok(len(TGS) == 2, "vẫn mất: không gửi lặp")
# trạng thái giữ qua khởi động lại
m.ALERT_ST = None
ok(m.down_since("a1", t0 + 1000) == t0 + 30 and m.alert_state()["down"]["a1"].get("sent"), "khởi động lại cctv.py: vẫn nhớ mất từ lúc nào, đã báo")
MTXERR["on"] = True; m.down_check(t0 + 1100); MTXERR["on"] = False
ok("a1" in m.alert_state()["down"] and len(TGS) == 2, "MediaMTX không trả lời: không kết luận gì")
READY["a1"] = True
m.down_check(t0 + 1200)
ok(len(TGS) == 3 and "N 1: đã có kết nối lại" in TGS[-1][0] and "a1" not in m.alert_state()["down"] and "N 1: có kết nối lại" in logtxt(),
   "có lại: gửi tin có lại, xoá trạng thái, ghi log")
READY["a1"] = False; m.down_check(t0 + 1300); READY["a1"] = True; m.down_check(t0 + 1320)
ok(len(TGS) == 3, "mất ngắn (chưa báo mất) rồi có lại: không gửi tin có lại")
c2 = [dict(c) for c in CAMS]; c2[4]["enabled"] = False; m.save(m.CAMS_F, c2)
m.down_check(t0 + 1400)
ok("s1" not in m.alert_state()["down"], "tắt camera: thôi theo dõi")
m.save(m.CAMS_F, CAMS)
out = [{"id": "a1"}, {"id": "s1"}]
READY["s1"] = False; m.down_check(t0 + 1500); m.down_check(t0 + 1600)
m.alert_status(out)
ok(out[0]["down_since"] == 0 and out[1]["down_since"] == t0 + 1500, "alert_status: thêm down_since vào từng camera của /api/status")
os.remove(m.ALERT_F)

# ---------- có người: theo dõi kết quả quét ----------
now = time.time()
segdt = (datetime.fromtimestamp(now) - timedelta(minutes=30)).replace(microsecond=0)
day = segdt.date().isoformat()
name = segdt.strftime("%H-%M-%S") + "-123456.mp4"
mf = f"{m.META}/a1/{day}.json"
os.makedirs(f"{m.META}/a1/{day}", exist_ok=True)


def put(meta):
    m.save(mf, meta)
    st = os.stat(mf); os.utime(mf, (st.st_atime, st.st_mtime + 1 + len(TGS)))   # mtime đổi chắc chắn


old_name = (segdt - timedelta(minutes=15)).strftime("%H-%M-%S") + "-1.mp4"
put({old_name: {"people": [[1, 3]], "shots": [2.0]}})
TGS.clear()
m.people_check(now)
ok(TGS == [] and m.alert_state()["people"] == {}, "thông báo có người đang TẮT: không đọc, không gửi")
m.save(m.ALERT_F, {"people_on": True})
m.people_check(now)
ok(TGS == [] and m.alert_state()["people"]["seen"][f"a1/{day}"] == {old_name: 1}, "lần đầu bật: chỉ ghi nhận sự kiện cũ, không gửi dồn")
for k in range(4):
    open(f"{m.META}/a1/{day}/{name[:-4]}-s{k}.jpg", "wb").write(b"\xff\xd8x")
put({old_name: {"people": [[1, 3]], "shots": [2.0]},
     name: {"people": [[10, 20], [300, 310], [900, 905]], "shots": [12.0, 305.0, None], "frames": 9}})
m.people_check(now + 61)
exp = (segdt + timedelta(seconds=12))
ok(len(TGS) == 2, f"đoạn mới 3 lần có người (giây 12, 305, 900): chờ 10 phút giữa 2 tin -> gửi 2 ({len(TGS)})")
ok(TGS and TGS[0][0] == f"🚶 Có người: N 1\n{exp:%H:%M:%S} {exp:%d/%m/%Y}" and TGS[0][1] == f"{m.META}/a1/{day}/{name[:-4]}-s0.jpg",
   "chú thích: tên camera + giờ thật (giờ bắt đầu đoạn + giây ảnh), kèm ảnh -s0.jpg")
ok(len(TGS) == 2 and TGS[1][1] is None and (segdt + timedelta(seconds=900)).strftime("%H:%M:%S") in TGS[1][0],
   "lần có người không có ảnh (shots None): gửi chữ, giờ = giây bắt đầu lần có người")
m.people_check(now + 122)
ok(len(TGS) == 2, "file không đổi: không gửi lại")
put({old_name: {"people": [[1, 3]], "shots": [2.0]},
     name: {"people": [[10, 20], [300, 310], [900, 905], [1000, 1001]], "shots": [12.0, 305.0, None, 1000.0], "retry": 1}})
m.people_check(now + 183)
ok(len(TGS) == 2, "quét lại thêm 1 lần có người nhưng trong 10 phút của tin trước: không gửi")
m.ALERT_ST = None; m._PEOPLE_MT.clear()
m.people_check(now + 244)
ok(len(TGS) == 2, "khởi động lại cctv.py: không gửi lại các lần đã xét")

# camera khác, khung giờ, chọn camera, sự kiện quá cũ
os.makedirs(f"{m.META}/b1/{day}", exist_ok=True)
mfb = f"{m.META}/b1/{day}.json"
nb = (segdt + timedelta(minutes=5)).strftime("%H-%M-%S") + "-9.mp4"
m.save(m.ALERT_F, {"people_on": True, "people_cams": ["a1"]})
m.save(mfb, {nb: {"people": [[5, 9]], "shots": [6.0]}})
m.people_check(now + 305)
ok(len(TGS) == 2 and m.alert_state()["people"]["seen"][f"b1/{day}"] == {nb: 1}, "camera không được chọn: không gửi nhưng vẫn đánh dấu đã xét")
m.save(m.ALERT_F, {"people_on": True, "people_hours": "00:00-00:00"})   # cả ngày
nb2 = (segdt + timedelta(minutes=6)).strftime("%H-%M-%S") + "-9.mp4"
evt = segdt + timedelta(minutes=6, seconds=6)
h1 = (evt + timedelta(hours=1)).strftime("%H:%M"); h2 = (evt + timedelta(hours=3)).strftime("%H:%M")
m.save(m.ALERT_F, {"people_on": True, "people_hours": f"{h1}-{h2}"})
m.save(mfb, {nb: {"people": [[5, 9]], "shots": [6.0]}, nb2: {"people": [[5, 9]], "shots": [6.0]}})
os.utime(mfb, (now, now + 400))
m.people_check(now + 366)
ok(len(TGS) == 2, "ngoài khung giờ: không gửi")
nb3 = (segdt + timedelta(minutes=7)).strftime("%H-%M-%S") + "-9.mp4"
m.save(m.ALERT_F, {"people_on": True, "people_hours": ""})
m.save(mfb, {nb: {"people": [[5, 9]]}, nb2: {"people": [[5, 9]]}, nb3: {"people": [[5, 9]], "shots": [6.0]}})
os.utime(mfb, (now, now + 500))
m.people_check(now + 427)
ok(len(TGS) == 3 and "B 1" in TGS[-1][0], "camera khác: thời gian chờ tính riêng từng camera -> gửi")
m.people_check(now + m.PEOPLE_MAX_AGE + 4000)    # ngày sau: không lỗi
nb4 = (segdt + timedelta(minutes=8)).strftime("%H-%M-%S") + "-9.mp4"
m.save(mfb, {nb: {"people": [[5, 9]]}, nb2: {"people": [[5, 9]]}, nb3: {"people": [[5, 9]]}, nb4: {"people": [[5, 9]]}})
os.utime(mfb, (now, now + 600))
TGS.clear(); m.ALERT_ST = None; m._PEOPLE_MT.clear()
m.people_check(now + m.PEOPLE_MAX_AGE + 1800)
ok(TGS == [], f"worker quét bù đoạn cũ hơn {m.PEOPLE_MAX_AGE // 3600} giờ: không báo")
# tắt rồi bật lại: lại chỉ ghi nhận, không gửi dồn
m.save(m.ALERT_F, {"people_on": False}); m.people_check(now + 700)
ok(m.alert_state()["people"] == {}, "tắt: bỏ trạng thái đã xét")
m.save(m.ALERT_F, {"people_on": True}); m.people_check(now + 760)
ok(TGS == [], "bật lại: không gửi những gì có trong lúc tắt")
ok(m.people_events("a1", day, "rác.mp4", {"people": [[1, 2]]}) == [], "tên đoạn sai dạng: bỏ qua")
d2 = datetime(2026, 12, 18, 23, 59, 0)
ev = m.people_events("a1", "2026-12-18", "23-59-00-1.mp4", {"people": [[90, 95]], "shots": [100.0]})
ok(ev and ev[0][1] == datetime(2026, 12, 19, 0, 0, 40), "đoạn qua nửa đêm: giờ thật sang ngày hôm sau")
os.remove(m.ALERT_F)
m.tg_send = real_send

# ---------- API ----------
m.store_password("adminpass1")
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()


def req(path, data=None, cookie=None):
    h = {"Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = "cctv_s=" + cookie
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=None if data is None else json.dumps(data).encode(), headers=h,
                               method="GET" if data is None else "POST")
    try:
        with REAL(r) as x:
            ck = (x.headers.get("Set-Cookie") or "").split(";")[0].partition("=")[2]
            return x.status, json.loads(x.read()), ck
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), ""


_, _, ADM = req("/api/login", {"password": "adminpass1"})
st, j, _ = req("/api/alerts", cookie=ADM)
ok(st == 200 and j["down_on"] is False and j["people_on"] is False and j["down_min"] == 10 and j["people_gap"] == 10 and j["people_cams"] is None,
   "GET /api/alerts: mặc định (tắt, 10 phút, mọi camera)")
ok(j["tg_default"] and j["tg_ready"] and j["tg_src"] == "file" and not j["tg_token_set"] and "tg_token" not in j and TOK_D not in json.dumps(j),
   "dùng Telegram của telegram.ini; KHÔNG trả token")
st, j, _ = req("/api/alerts", {"tg_token": TOK_C, "tg_chat": "-100555", "tg_topic": "", "down_on": True, "down_min": "15",
                               "people_on": True, "people_cams": ["a1", "khong-co"], "people_hours": "22:00 - 06:00", "people_gap": 5}, ADM)
ok(st == 200 and j["tg_token_set"] and j["tg_src"] == "cctv" and TOK_C not in json.dumps(j) and j["down_min"] == 15
   and j["people_cams"] == ["a1"] and j["people_hours"] == "22:00-06:00" and j["people_gap"] == 5, "POST /api/alerts: lưu, che token, lọc camera không có")
ok(m.alert_conf()["tg_token"] == TOK_C and oct(os.stat(m.ALERT_F).st_mode & 0o777) == "0o600", "token lưu trong alerts.json quyền 600")
st, j, _ = req("/api/alerts", {"tg_token": "", "down_min": 20}, ADM)
ok(st == 200 and m.alert_conf()["tg_token"] == TOK_C, "gửi token rỗng (ô để trống): giữ token cũ")
for bad, why in (({"down_min": 0}, "phút 0"), ({"people_gap": "x"}, "chờ không phải số"), ({"people_hours": "25:00-06:00"}, "giờ sai"),
                 ({"tg_token": "abc"}, "token sai dạng"), ({"tg_chat": "nhóm"}, "chat_id sai"), ({"tg_topic": "1a"}, "topic sai"),
                 ({"people_cams": "a1"}, "camera không phải danh sách")):
    ok(req("/api/alerts", bad, ADM)[0] == 400, f"từ chối: {why}")
st, j, _ = req("/api/status", cookie=ADM)
ok(st == 200 and "down_since" in j["cams"][0] and "tg_token" not in json.dumps(j) and TOK_C not in json.dumps(j),
   "/api/status: có down_since, không lộ token")
# gửi thử (giả)
SENT.clear()
st, j, _ = req("/api/alerts/test", {}, ADM)
ok(st == 200 and j.get("ok") and len(SENT) == 1 and f"/bot{TOK_C}/sendMessage" in SENT[0][0] and b"chat_id=-100555" in SENT[0][2]
   and b"message_thread_id=77" in SENT[0][2], "Gửi thử: token/chat_id ghi đè của cctv, topic để trống thì lấy của telegram.ini")
MODE["fail"] = [urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(b'{"ok":false,"description":"Bad Request: chat not found"}'))]
st, j, _ = req("/api/alerts/test", {}, ADM)
ok(st == 502 and "chat not found" in j.get("error", "") and TOK_C not in json.dumps(j), "Gửi thử lỗi: báo lý do, không lộ token")
st, j, _ = req("/api/alerts", {"tg_token_clear": True}, ADM)
ok(st == 200 and not j["tg_token_set"] and j["tg_src"] == "file" and m.alert_conf()["tg_token"] == "", "bỏ token riêng: quay về token telegram.ini")

# người xem: không vào cài đặt cảnh báo, /api/down chỉ camera được xem
st, j, _ = req("/api/users", {"name": "Na", "username": "na", "groups": ["VL"]}, ADM)
code = j["code"]
_, _, NA = req("/api/invite", {"code": code, "password": "na-pass-123"})
ok(req("/api/alerts", cookie=NA)[0] == 403 and req("/api/alerts", {"down_on": True}, NA)[0] == 403 and req("/api/alerts/test", {}, NA)[0] == 403,
   "người xem: không đọc/sửa cài đặt cảnh báo, không gửi thử")
m.alert_state()["down"] = {"a1": {"since": time.time() - 600}, "b1": {"since": time.time() - 600}, "s1": {"since": time.time() - 5}}
st, j, _ = req("/api/down", cookie=NA)
ok(st == 200 and [x["id"] for x in j["down"]] == ["a1"] and j["down"][0]["name"] == "N 1", "người xem nhóm VL: /api/down chỉ thấy camera được xem")
st, j, _ = req("/api/down", cookie=ADM)
ok(st == 200 and sorted(x["id"] for x in j["down"]) == ["a1", "b1"], "quản trị: thấy mọi camera mất > 60 giây (s1 mới 5 giây: chưa)")
st, j, _ = req("/api/status", cookie=NA)
ok(st == 200 and [c["id"] for c in j["cams"]] == ["a1"] and j["cams"][0]["down_since"] > 0, "người xem: /api/status chỉ camera được xem, kèm down_since")
ok(req("/api/down")[0] == 401, "chưa đăng nhập: 401")
ok(TOK_C not in logtxt() and TOK_D not in logtxt(), "log toàn bộ không có token")
srv.shutdown()
