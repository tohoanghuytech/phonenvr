"""Ngôn ngữ: file dịch, dịch tin Telegram, trang web nhận danh sách ngôn ngữ, cài đặt lang.   python3 tests/test_i18n.py src/cctv.py"""
import json, os, re, shutil, sys, tempfile, threading, importlib.util, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
SRC = os.path.dirname(os.path.abspath(sys.argv[1])); T = tempfile.mkdtemp()
shutil.copytree(SRC + "/static", T + "/static"); shutil.copy(SRC + "/index.html", T)
m.APP = T; m.CAMS_F = T + "/cameras.json"; m.SET_F = T + "/settings.json"; m.LOG = T + "/log"; m.AUTH_F = T + "/auth.json"
m.SETUP_F = T + "/setup.json"; m.USERS_F = T + "/users.json"; m.ALERT_F = T + "/alerts.json"; m.ALERT_ST_F = T + "/alerts_state.json"
m.ALLOWED = [m.ipaddress.ip_network("127.0.0.0/8")]
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)
VN = re.compile("[ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]", re.I)

ok(m.langs().get("en") == "English", "có tiếng Anh: " + str(m.langs()))
ok(m.tr("Sai mật khẩu") == "Sai mật khẩu", "mặc định: giữ tiếng Việt")
m.save(m.SET_F, {"lang": "en"})
ok(m.tr("Sai mật khẩu") == "Wrong password", "lang=en: dịch câu cố định")
ok(m.tr("Câu không có bản dịch") == "Câu không có bản dịch", "không có bản dịch: giữ nguyên")
ok(m.tr("Sai mật khẩu", "xx") == "Sai mật khẩu", "ngôn ngữ không có file: giữ nguyên")
t = m.tr("PhoneNVR: tin thử lúc 08:00:00 24/12/2026"); ok(not VN.search(t) and "08:00:00 24/12/2026" in t, "tin thử: " + t)

# mọi mẫu tin gửi đi: lấy thẳng từ mã nguồn, thay chỗ trống bằng số
src = open(sys.argv[1], encoding="utf-8").read()
import ast
msgs = [n.args[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("tg_send", "tg_queue", "notify") and n.args]
def lit(n):
    if isinstance(n, ast.Constant): return str(n.value)
    if isinstance(n, ast.JoinedStr): return "".join(v.value if isinstance(v, ast.Constant) else "7" for v in n.values)
    if isinstance(n, ast.BinOp): return lit(n.left) + lit(n.right)
    return "7"
bad = [(lit(x), m.tr(lit(x))) for x in msgs if VN.search(m.tr(lit(x)))]
print("  số mẫu tin tìm thấy:", len(msgs)); ok(msgs and not bad, "mẫu tin Telegram trong mã nguồn đều dịch hết " + str(bad[:5]))

s = ThreadingHTTPServer(("127.0.0.1", 0), m.H if hasattr(m, "H") else m.Handler); threading.Thread(target=s.serve_forever, daemon=True).start()
def get(p, data=None, ck=""):
    r = urllib.request.Request(f"http://127.0.0.1:{s.server_port}{p}", data=json.dumps(data).encode() if data is not None else None, headers={"Content-Type": "application/json", "Cookie": ck})
    try:
        with urllib.request.urlopen(r) as x: return x.status, x.read().decode(), dict(x.headers)
    except urllib.error.HTTPError as e: return e.code, e.read().decode(), dict(e.headers)
c, b, h = get("/static/lang-en.json"); ok(c == 200 and "json" in h["Content-Type"] and json.loads(b)["_name"] == "English", "tải file dịch khi chưa đăng nhập")
ok(get("/static/i18n.js")[0] == 200, "tải i18n.js"); ok('"lang"' not in get("/static/../settings.json")[1], "không đọc được file ngoài static")
json.dump({"code": "123456", "exp": 9e12}, open(m.SETUP_F, "w"))
c, b, h = get("/login"); c, b, h = (c, b, h) if "pnvr-i18n" in b else get("/")
ok("pnvr-i18n" in b and "&quot;en&quot;: &quot;English&quot;" in b and "i18n.js" in b, "trang đăng nhập có danh sách ngôn ngữ")
pg = m.i18n_html(open(T + "/index.html", encoding="utf-8").read()); ok("&quot;default&quot;: &quot;en&quot;" in pg, "trang chính nhận ngôn ngữ mặc định")
