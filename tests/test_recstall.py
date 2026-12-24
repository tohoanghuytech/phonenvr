"""Báo camera ghi hình bị dừng ghi (khối "dừng ghi" trong cctv.py): đang trong giờ ghi, path vẫn có tín hiệu, mà quá 20 phút
không có đoạn mới / đoạn đang ghi không lớn thêm. MediaMTX và Telegram đều giả (không ra mạng).
python3 tests/test_recstall.py src/cctv.py"""
import json, os, sys, tempfile, time, importlib.util, urllib.request
from datetime import datetime, timedelta
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
T = tempfile.mkdtemp()
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.MTX = T
m.REC = T + "/rec"; m.SD_DIR = T + "/sd"; m.META = T + "/meta"
m.ALERT_F = T + "/alerts.json"; m.ALERT_ST_F = T + "/alerts_state.json"; m.TG_INI = T + "/none.ini"; m.TG_API = "https://tg.invalid"
urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(AssertionError("không được ra mạng"))
ok_n = [0, 0]


def ok(c, msg):
    ok_n[0 if c else 1] += 1; print(("PASS " if c else "FAIL ") + msg)


logtxt = lambda: open(m.LOG).read() if os.path.exists(m.LOG) else ""
SENT = []
m.tg_send = lambda text, photo=None: SENT.append(text) or True
READY = {}
MTXERR = [False]
m.mtx = lambda method, path, *a, **k: {"error": "không kết nối được"} if MTXERR[0] else {"items": [{"name": k_, "ready": v} for k_, v in READY.items()]}

h = datetime.now().hour
OUT = f"{(h + 3) % 24:02d}:00-{(h + 4) % 24:02d}:00"          # khung giờ không chứa lúc chạy test
m.save(m.CAMS_F, [{"id": "r1", "name": "Cổng", "url": "rtsp://x", "schedule": "00:00-24:00"},
                  {"id": "r2", "name": "Sân", "url": "rtsp://x", "schedule": "00:00-24:00"},
                  {"id": "v1", "name": "Chỉ xem", "url": "rtsp://x", "mode": "view"},
                  {"id": "off", "name": "Ngoài giờ", "url": "rtsp://x", "schedule": OUT},
                  {"id": "dis", "name": "Tắt", "url": "rtsp://x", "schedule": "00:00-24:00", "enabled": False},
                  {"id": "dn", "name": "Mất", "url": "rtsp://x", "schedule": "00:00-24:00"}])
READY.update(r1=True, r2=True, v1=True, off=True, dis=True, dn=False)
T0 = time.time()
DAY = datetime.fromtimestamp(T0).strftime("%Y-%m-%d")


def seg(cid, hh, mm, mt, size=1000):
    d = os.path.join(m.REC, cid, DAY); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{hh:02d}-{mm:02d}-00-000001.mp4")
    open(p, "wb").write(b"x" * size); os.utime(p, (mt, mt))
    return p


ok(m.alert_conf()["rec_on"] is False, "mặc định TẮT báo dừng ghi qua Telegram")
ok(m.REC_STALL_S == 20 * 60, "ngưỡng 20 phút")
p1 = seg("r1", 1, 0, T0 - 60)
for cid in ("v1", "off", "dis", "dn"):
    seg(cid, 1, 0, T0 - 7200)                                # đoạn cũ: có người nhìn thì như dừng ghi
m.rec_check(T0)
ok(not m.alert_state()["rec"] and all(m.rec_stall_since(c) == 0 for c in ("r1", "r2")), "lần đầu: chưa kết luận (ân hạn)")
# r1 ghi đều: mtime đổi
os.utime(p1, (T0 + 24 * 60,) * 2)
m.rec_check(T0 + 25 * 60)
ok(m.rec_stall_since("r1") == 0, "r1 đoạn đang ghi lớn thêm: bình thường")
ok(m.rec_stall_since("r2") == int(T0), "r2: không có đoạn nào suốt 25 phút trong giờ ghi -> dừng ghi từ lúc bắt đầu theo dõi")
# r1 dừng: 21 phút không đổi
m.rec_check(T0 + 45 * 60)
ok(m.rec_stall_since("r1") == int(T0 + 24 * 60), f"r1: dừng ghi từ lần cuối file lớn thêm ({m.rec_stall_since('r1')})")
ok("Cổng: dừng ghi hình từ" in logtxt() and "20 phút" in logtxt(), "log: " + next((x for x in logtxt().splitlines() if "Cổng: dừng" in x), "?")[20:])
ok(all(m.rec_stall_since(c) == 0 for c in ("v1", "off", "dis", "dn")), "chỉ xem / ngoài giờ ghi / camera tắt / mất kết nối: không báo")
ok(SENT == [], "chưa bật Telegram: không gửi")
# bật Telegram giữa chừng: gửi 1 tin mỗi sự cố
m.save(m.ALERT_F, {"rec_on": True})
m.rec_check(T0 + 46 * 60)
ok(len(SENT) == 2 and any("Cổng: dừng ghi hình từ" in x and "vẫn kết nối" in x for x in SENT), f"bật Telegram: 1 tin mỗi sự cố ({len(SENT)})")
m.rec_check(T0 + 50 * 60); m.rec_check(T0 + 80 * 60)
ok(len(SENT) == 2, "không gửi lặp")
# khởi động lại giữa sự cố: không báo lại, không coi là đã ghi lại
m.ALERT_ST = None; m._rec_seen.clear()
m.rec_check(T0 + 81 * 60)
ok(m.rec_stall_since("r1") == int(T0 + 24 * 60) and len(SENT) == 2, "khởi động lại: sự cố còn nguyên (lưu trong alerts_state.json), không gửi lại")
ok(json.load(open(m.ALERT_ST_F)).get("rec", {}).get("r1", {}).get("sent") is True, "trạng thái lưu ra file")
# r1 ghi lại: đoạn mới
p1b = seg("r1", 2, 30, T0 + 82 * 60)
m.rec_check(T0 + 82 * 60 + 10)
ok(m.rec_stall_since("r1") == 0, "có đoạn mới: hết dừng ghi")
ok("Cổng: ghi hình lại" in logtxt(), "log ghi lại được")
ok(len(SENT) == 3 and "Cổng: đã ghi hình lại" in SENT[-1], "1 tin khi ghi lại được: " + SENT[-1][:60])
# đoạn cùng tên lớn thêm mà mtime không đổi (đồng hồ lệch) vẫn tính là ghi được
os.utime(p1b, (T0 + 82 * 60,) * 2); open(p1b, "ab").write(b"y" * 10); os.utime(p1b, (T0 + 82 * 60,) * 2)
m.rec_check(T0 + 100 * 60)
ok(m.rec_stall_since("r1") == 0, "cỡ đổi (mtime không đổi): vẫn coi là đang ghi")
m.rec_check(T0 + 121 * 60)
ok(m.rec_stall_since("r1") == int(T0 + 100 * 60), "rồi đứng yên 21 phút: dừng ghi lại (sự cố mới)")
ok(len(SENT) == 4, "sự cố mới: 1 tin mới")
# sự cố đang mở mà camera mất kết nối: đóng lặng lẽ (đã có cảnh báo mất kết nối)
READY["r1"] = False
m.rec_check(T0 + 122 * 60)
ok(m.rec_stall_since("r1") == 0 and len(SENT) == 4, "mất kết nối: thôi báo dừng ghi, không gửi tin")
ok("Cổng: thôi theo dõi dừng ghi (mất kết nối)" in logtxt(), "log lý do")
READY["r1"] = True
m.rec_check(T0 + 123 * 60)
m.rec_check(T0 + 140 * 60)
ok(m.rec_stall_since("r1") == 0, "có kết nối lại: ân hạn 20 phút từ lúc có lại")
m.rec_check(T0 + 144 * 60)
ok(m.rec_stall_since("r1") == int(T0 + 123 * 60), "quá 20 phút sau khi có lại mà vẫn không ghi: báo")
# MediaMTX không trả lời: không kết luận
MTXERR[0] = True; s0 = json.dumps(m.alert_state()["rec"], sort_keys=True)
m.rec_check(T0 + 300 * 60)
ok(json.dumps(m.alert_state()["rec"], sort_keys=True) == s0, "MediaMTX không trả lời: giữ nguyên")
MTXERR[0] = False
# camera xoá khỏi danh sách: bỏ trạng thái
cs = m.cams(); m.save(m.CAMS_F, [c for c in cs if c["id"] != "r2"])
m.rec_check(T0 + 301 * 60)
ok("r2" not in m.alert_state()["rec"] and "r2" not in m._rec_seen, "camera đã xoá: bỏ khỏi theo dõi")
# /api/status: rec_stall
out = [{"id": "r1"}, {"id": "v1"}]
m.alert_status(out)
ok(out[0]["rec_stall"] == m.rec_stall_since("r1") > 0 and out[1]["rec_stall"] == 0 and "down_since" in out[0], "status: rec_stall cho từng camera")
# đoạn đang ghi qua nửa đêm nằm trong thư mục hôm qua
ok(m.rec_newest("r1", T0 + 86400)[0] == os.path.basename(p1b), "sau nửa đêm: tìm đoạn mới nhất trong thư mục hôm qua")
ok(m.rec_newest("khongco", T0) is None, "camera chưa có thư mục: None")
# cài đặt
os.remove(m.ALERT_F)
r, code = m.alert_save({"rec_on": True})
ok(code == 200 and r["rec_on"] is True and m.alert_conf()["rec_on"] is True, "lưu rec_on")
ok("BẬT báo camera dừng ghi" in logtxt(), "log bật/tắt")
r, code = m.alert_save({"rec_on": "false"})
ok(m.alert_conf()["rec_on"] is False, "tắt rec_on")

print(f"{ok_n[0]} PASS, {ok_n[1]} FAIL")
