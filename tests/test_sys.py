# RAM theo GB và thời gian chạy (API /api/status -> device.mem, device.uptime, device.app_uptime)
import sys, time, importlib.util
spec = importlib.util.spec_from_file_location("cctv", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ok = lambda c, msg: print(("PASS " if c else "FAIL ") + msg)

FAKE = {}
m._read = lambda p: FAKE.get(p, "")

# số thật đo trên PhoneNVR 16/12
FAKE["/proc/meminfo"] = "MemTotal:        7918512 kB\nMemFree:          301234 kB\nMemAvailable:    4589984 kB\nBuffers:            1234 kB"
mi = m.mem_info()
ok(mi == {"total": 7.55, "used": 3.17, "pct": 42.0}, f"RAM tổng/đang dùng theo GB (1024³) và %: {mi}")
ok(m.mem_pct() == 42.0, "mem_pct (biểu đồ) vẫn trả % như cũ")

FAKE["/proc/meminfo"] = "MemTotal:        7918512 kB\nMemFree:          301234 kB"
ok(m.mem_info() is None and m.mem_pct() is None, "thiếu MemAvailable -> None, không lỗi")
FAKE["/proc/meminfo"] = ""
ok(m.mem_info() is None, "không đọc được /proc/meminfo -> None")

FAKE["/proc/uptime"] = "752283.41 5221074.09"
u = m.uptimes()
ok(u["uptime"] == 752283, f"uptime máy lấy từ /proc/uptime: {u['uptime']}")
ok(0 <= u["app_uptime"] < 60, f"app_uptime tính từ lúc nạp cctv.py: {u['app_uptime']}")
m.START = time.time() - 3600
ok(3599 <= m.uptimes()["app_uptime"] <= 3601, "app_uptime tăng theo START")
FAKE["/proc/uptime"] = "rác"
ok(m.uptimes()["uptime"] is None, "/proc/uptime hỏng -> None, không lỗi")
