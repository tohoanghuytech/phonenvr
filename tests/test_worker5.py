import sys, tempfile, importlib.util
spec = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m)
T = tempfile.mkdtemp(); w.LOG = T + "/log"
slept = []
clock = [1000.0]
w.time.sleep = lambda s: (slept.append(s), clock.__setitem__(0, clock[0] + s))
w.time.time = lambda: clock[0]
ok(w.duty_for(1) == 0.4 and w.duty_for(4) == 0.4 and w.duty_for(10) == 0.6 and w.duty_for(50) == 0.8, "tỉ lệ làm việc theo số đoạn chờ")
# tắt (như khi test / gọi trực tiếp): không nghỉ
w.PACE.update(on=False, duty=0.4)
w.pace(0.1)
ok(slept == [], "chưa bật thì không nghỉ")
# bật, máy mát: làm 0.1s thì nghỉ 0.15s (40%)
temps = iter([50.0])
w.cpu_temp = lambda: next(temps)
w.PACE.update(on=True, duty=0.4, next_temp=0)
w.pace(0.1)
ok(len(slept) == 1 and abs(slept[0] - 0.15) < 1e-9, f"nghỉ xen giữa các khung: {slept}")
# chưa tới lúc đọc nhiệt lại thì không đọc
slept.clear(); w.pace(0.1)
ok(len(slept) == 1, "không đọc nhiệt mỗi khung")
# nóng giữa đoạn: dừng tới khi <= 60°C
clock[0] += 20; slept.clear()
temps = iter([70.0, 66.0, 62.0, 59.0])
w.cpu_temp = lambda: next(temps)
w.pace(0.1)
ok(slept[1:] == [15, 15, 15], f"dừng giữa đoạn khi nóng tới lúc nguội: {slept}")
log = open(w.LOG).read()
ok("dừng giữa đoạn: CPU nóng 70°C" in log and "quét tiếp sau 45s" in log, "ghi log lúc dừng và lúc chạy tiếp")
# không đọc được nhiệt độ: chỉ rải đều, không treo
clock[0] += 20; slept.clear()
w.cpu_temp = lambda: None
w.pace(0.2)
ok(len(slept) == 1, "không có cảm biến nhiệt: không dừng")
# làm lâu bất thường: nghỉ tối đa 5s mỗi khung
slept.clear(); w.PACE["duty"] = 0.4; w.pace(10)
ok(slept == [5.0], f"nghỉ tối đa 5s: {slept}")
