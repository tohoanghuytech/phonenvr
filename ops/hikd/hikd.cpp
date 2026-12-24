// hikd – cầu nối HCNetSDK (Hikvision/Ezviz, cổng SDK 8000) cho PhoneNVR.
// Một tiến trình phục vụ nhiều camera. Giao thức: JSON một dòng qua stdin/stdout, xem docs/hik-sdk.md.
// Mật khẩu chỉ đi qua stdin; KHÔNG BAO GIỜ ghi mật khẩu ra stdout/stderr.
// Lệnh chạy tuần tự trên luồng chính; tin sự kiện (motion/alarm/offline/online) in từ luồng SDK.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdarg>
#include <cmath>
#include <ctime>
#include <string>
#include <map>
#include <vector>
#include <mutex>
#include <thread>
#include <atomic>
#include <chrono>
#include <iostream>
#include <signal.h>
#include <unistd.h>
#include <sys/time.h>
#include "HCNetSDK.h"

static const char *VER = "1";
static const double PTZ_AUTOSTOP = 10.0;   // giây
static const double EV_GAP = 1.0;          // tối đa 1 tin motion (và 1 tin alarm) mỗi giây mỗi camera

static double now() { timeval t; gettimeofday(&t, 0); return t.tv_sec + t.tv_usec / 1e6; }

// ---------- log (stderr) ----------
static std::mutex g_logm;
static void logf(const char *fmt, ...) {
    std::lock_guard<std::mutex> l(g_logm);
    time_t t = time(0); char ts[32]; strftime(ts, sizeof ts, "%Y-%m-%d %H:%M:%S", localtime(&t));
    fprintf(stderr, "%s hikd: ", ts);
    va_list a; va_start(a, fmt); vfprintf(stderr, fmt, a); va_end(a);
    fputc('\n', stderr); fflush(stderr);
}

// ---------- JSON ra ----------
static std::mutex g_outm;
static void out(const std::string &s) {
    std::lock_guard<std::mutex> l(g_outm);
    fwrite(s.data(), 1, s.size(), stdout); fputc('\n', stdout); fflush(stdout);
}
static std::string jstr(const std::string &s) {
    std::string r = "\"";
    for (unsigned char c : s) {
        if (c == '"') r += "\\\"";
        else if (c == '\\') r += "\\\\";
        else if (c == '\n') r += "\\n";
        else if (c == '\r') r += "\\r";
        else if (c == '\t') r += "\\t";
        else if (c < 0x20) { char b[8]; snprintf(b, sizeof b, "\\u%04x", c); r += b; }
        else r += (char)c;
    }
    return r + "\"";
}
// chuỗi từ thiết bị (mảng byte cố định, có thể không phải UTF-8) → chỉ giữ ASCII in được
static std::string devstr(const void *p, size_t n) {
    const unsigned char *b = (const unsigned char *)p; std::string r;
    for (size_t i = 0; i < n && b[i]; i++) r += (b[i] >= 0x20 && b[i] < 0x7f) ? (char)b[i] : '?';
    while (!r.empty() && r.back() == ' ') r.pop_back();
    return r;
}
static std::string num(double v) {
    char b[48];
    if (v == (double)(long long)v && fabs(v) < 1e15) snprintf(b, sizeof b, "%lld", (long long)v);
    else snprintf(b, sizeof b, "%.3f", v);
    return b;
}

// ---------- JSON vào: đối tượng phẳng ----------
struct Val { int type = 0; std::string s; double n = 0; bool b = false; };  // 1 str, 2 num, 3 bool, 4 null
typedef std::map<std::string, Val> Obj;

static void put_utf8(std::string &o, unsigned cp) {
    if (cp < 0x80) o += (char)cp;
    else if (cp < 0x800) { o += (char)(0xC0 | (cp >> 6)); o += (char)(0x80 | (cp & 0x3F)); }
    else if (cp < 0x10000) { o += (char)(0xE0 | (cp >> 12)); o += (char)(0x80 | ((cp >> 6) & 0x3F)); o += (char)(0x80 | (cp & 0x3F)); }
    else { o += (char)(0xF0 | (cp >> 18)); o += (char)(0x80 | ((cp >> 12) & 0x3F)); o += (char)(0x80 | ((cp >> 6) & 0x3F)); o += (char)(0x80 | (cp & 0x3F)); }
}
struct Parser {
    const char *p, *e;
    void ws() { while (p < e && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')) p++; }
    bool hex4(unsigned &v) {
        if (e - p < 4) return false; v = 0;
        for (int i = 0; i < 4; i++) {
            char c = *p++; v <<= 4;
            if (c >= '0' && c <= '9') v |= c - '0'; else if (c >= 'a' && c <= 'f') v |= c - 'a' + 10;
            else if (c >= 'A' && c <= 'F') v |= c - 'A' + 10; else return false;
        }
        return true;
    }
    bool str(std::string &o) {
        if (p >= e || *p != '"') return false; p++;
        while (p < e && *p != '"') {
            char c = *p++;
            if (c != '\\') { o += c; continue; }
            if (p >= e) return false;
            c = *p++;
            switch (c) {
            case '"': o += '"'; break; case '\\': o += '\\'; break; case '/': o += '/'; break;
            case 'b': o += '\b'; break; case 'f': o += '\f'; break; case 'n': o += '\n'; break;
            case 'r': o += '\r'; break; case 't': o += '\t'; break;
            case 'u': {
                unsigned v; if (!hex4(v)) return false;
                if (v >= 0xD800 && v < 0xDC00 && e - p >= 6 && p[0] == '\\' && p[1] == 'u') {
                    const char *sv = p; p += 2; unsigned lo;
                    if (hex4(lo) && lo >= 0xDC00 && lo < 0xE000) v = 0x10000 + ((v - 0xD800) << 10) + (lo - 0xDC00);
                    else p = sv;
                }
                put_utf8(o, v); break;
            }
            default: return false;
            }
        }
        if (p >= e) return false; p++; return true;
    }
    bool val(Val &v) {
        ws(); if (p >= e) return false;
        if (*p == '"') { v.type = 1; return str(v.s); }
        if (e - p >= 4 && !strncmp(p, "true", 4)) { v.type = 3; v.b = true; p += 4; return true; }
        if (e - p >= 5 && !strncmp(p, "false", 5)) { v.type = 3; v.b = false; p += 5; return true; }
        if (e - p >= 4 && !strncmp(p, "null", 4)) { v.type = 4; p += 4; return true; }
        if (*p == '-' || (*p >= '0' && *p <= '9')) {
            std::string t(p, std::min<size_t>(e - p, 64)); char *end;
            v.n = strtod(t.c_str(), &end); if (end == t.c_str()) return false;
            p += end - t.c_str(); v.type = 2; return true;
        }
        return false;   // không hỗ trợ đối tượng/mảng lồng nhau
    }
    bool obj(Obj &o) {
        ws(); if (p >= e || *p != '{') return false; p++; ws();
        if (p < e && *p == '}') { p++; ws(); return p == e; }
        for (;;) {
            ws(); std::string k; if (!str(k)) return false;
            ws(); if (p >= e || *p != ':') return false; p++;
            Val v; if (!val(v)) return false; o[k] = v;
            ws(); if (p >= e) return false;
            if (*p == ',') { p++; continue; }
            if (*p == '}') { p++; ws(); return p == e; }
            return false;
        }
    }
};
static bool parse(const std::string &l, Obj &o) { Parser ps{l.data(), l.data() + l.size()}; return ps.obj(o); }
static std::string gs(Obj &o, const char *k) { auto i = o.find(k); return i != o.end() && i->second.type == 1 ? i->second.s : ""; }
static bool has(Obj &o, const char *k) { return o.find(k) != o.end(); }
static double gn(Obj &o, const char *k, double d) {
    auto i = o.find(k); if (i == o.end()) return d;
    if (i->second.type == 2) return i->second.n;
    if (i->second.type == 3) return i->second.b ? 1 : 0;
    if (i->second.type == 1 && !i->second.s.empty()) { char *e; double v = strtod(i->second.s.c_str(), &e); if (!*e) return v; }
    return d;
}

// ---------- camera ----------
struct Dev {
    LONG uid = -1; LONG ch = 1; LONG alarm = -1;
    bool online = true;
    double last_motion = 0, last_alarm = 0;
    int ptz_cmd = 0, ptz_speed = 0; double ptz_deadline = 0;   // ptz_cmd != 0: đang quay
};
static std::mutex g_devm;
static std::map<std::string, Dev> g_devs;

static bool dev_by_uid(LONG uid, std::string &name) {   // gọi khi đã giữ g_devm
    for (auto &kv : g_devs) if (kv.second.uid == uid) { name = kv.first; return true; }
    return false;
}

// ---------- callback SDK ----------
static void CALLBACK on_msg(LONG cmd, NET_DVR_ALARMER *a, char *buf, DWORD len, void *) {
    if (!a || !a->byUserIDValid) return;
    int type = -1;
    if (cmd == COMM_ALARM_V30 && buf && len >= sizeof(NET_DVR_ALARMINFO_V30)) type = ((NET_DVR_ALARMINFO_V30 *)buf)->dwAlarmType;
    else if (cmd == COMM_ALARM_V40 && buf && len >= sizeof(NET_DVR_ALARMINFO_V40)) type = ((NET_DVR_ALARMINFO_V40 *)buf)->struAlarmFixedHeader.dwAlarmType;
    double t = now(); std::string name, line;
    {
        std::lock_guard<std::mutex> l(g_devm);
        if (!dev_by_uid(a->lUserID, name)) return;
        Dev &d = g_devs[name];
        if (type == 3) {
            if (t - d.last_motion < EV_GAP) return;
            d.last_motion = t;
            line = "{\"ev\":\"motion\",\"dev\":" + jstr(name) + ",\"t\":" + num(t) + "}";
        } else {
            if (t - d.last_alarm < EV_GAP) return;
            d.last_alarm = t;
            line = "{\"ev\":\"alarm\",\"dev\":" + jstr(name) + ",\"type\":" + num(type) + ",\"cmd\":" + num(cmd) + ",\"t\":" + num(t) + "}";
        }
    }
    out(line);
}

static void CALLBACK on_exc(DWORD type, LONG uid, LONG, void *) {
    int state = -1;   // 0 offline, 1 online
    if (type == EXCEPTION_EXCHANGE || type == EXCEPTION_RELOGIN || type == EXCEPTION_RELOGIN_FAILED) state = 0;
    else if (type == RESUME_EXCHANGE || type == RELOGIN_SUCCESS) state = 1;
    std::string name, line;
    {
        std::lock_guard<std::mutex> l(g_devm);
        if (!dev_by_uid(uid, name)) return;
        if (state < 0) { line = ""; }
        else {
            Dev &d = g_devs[name];
            if (d.online == (state == 1)) return;
            d.online = state == 1;
            line = std::string("{\"ev\":\"") + (state ? "online" : "offline") + "\",\"dev\":" + jstr(name) + "}";
        }
    }
    logf("ngoại lệ SDK 0x%x camera %s", (unsigned)type, name.c_str());
    if (!line.empty()) out(line);
}

// ---------- tự dừng PTZ ----------
static std::atomic<bool> g_quit{false};
static void watchdog() {
    while (!g_quit) {
        std::this_thread::sleep_for(std::chrono::milliseconds(250));
        struct S { std::string n; LONG uid, ch; int cmd, spd; };
        std::vector<S> todo; double t = now();
        {
            std::lock_guard<std::mutex> l(g_devm);
            for (auto &kv : g_devs) {
                Dev &d = kv.second;
                if (d.ptz_cmd && t >= d.ptz_deadline) { todo.push_back({kv.first, d.uid, d.ch, d.ptz_cmd, d.ptz_speed}); d.ptz_cmd = 0; }
            }
        }
        for (auto &s : todo) {
            BOOL ok = NET_DVR_PTZControlWithSpeed_Other(s.uid, s.ch, s.cmd, 1, s.spd);
            if (!ok) ok = NET_DVR_PTZControl_Other(s.uid, s.ch, s.cmd, 1);
            logf("PTZ %s tự dừng sau %.0fs (lệnh %d): %s", s.n.c_str(), PTZ_AUTOSTOP, s.cmd, ok ? "ok" : "LỖI");
        }
    }
}

// ---------- trả lời ----------
static std::string g_id = "null";
static void reply_ok(const std::string &extra = "") {
    out("{\"id\":" + g_id + ",\"ok\":true" + (extra.empty() ? "" : "," + extra) + "}");
}
static void reply_err(long code, const std::string &msg) {
    out("{\"id\":" + g_id + ",\"ok\":false,\"err\":" + std::to_string(code) + ",\"msg\":" + jstr(msg) + "}");
}
static void reply_sdk(const char *what) {
    LONG e = 0; char *m = NET_DVR_GetErrorMsg(&e);
    std::string s = std::string(what) + ": " + (m ? devstr(m, 200) : "");
    reply_err(e, s);
}

static bool get_dev(Obj &o, std::string &name, Dev &copy) {
    name = gs(o, "dev");
    if (name.empty()) { reply_err(-1, "thiếu dev"); return false; }
    std::lock_guard<std::mutex> l(g_devm);
    auto i = g_devs.find(name);
    if (i == g_devs.end() || i->second.uid < 0) { reply_err(-2, "chưa đăng nhập"); return false; }
    copy = i->second; return true;
}

static void do_logout(const std::string &name) {
    Dev d;
    {
        std::lock_guard<std::mutex> l(g_devm);
        auto i = g_devs.find(name); if (i == g_devs.end()) return;
        d = i->second; g_devs.erase(i);
    }
    if (d.ptz_cmd) NET_DVR_PTZControlWithSpeed_Other(d.uid, d.ch, d.ptz_cmd, 1, d.ptz_speed);
    if (d.alarm >= 0) NET_DVR_CloseAlarmChan_V30(d.alarm);
    if (d.uid >= 0) NET_DVR_Logout_V30(d.uid);
    logf("đăng xuất %s", name.c_str());
}

static std::string disks_json(LONG uid, bool &ok) {
    std::string r = "[";
    static NET_DVR_HDCFG hd; DWORD n = 0; memset(&hd, 0, sizeof hd);
    ok = NET_DVR_GetDVRConfig(uid, NET_DVR_GET_HDCFG, 0, &hd, sizeof hd, &n);
    if (ok) {
        for (DWORD i = 0; i < hd.dwHDCount && i < MAX_DISKNUM_V30; i++) {
            NET_DVR_SINGLE_HD &h = hd.struHDInfo[i];
            if (i) r += ",";
            r += "{\"no\":" + num(h.dwHDNo) + ",\"cap_mb\":" + num(h.dwCapacity) + ",\"free_mb\":" + num(h.dwFreeSpace) + ",\"status\":" + num(h.dwHdStatus) + "}";
        }
        return r + "]";
    }
    static NET_DVR_HDCFG_V50 h5; memset(&h5, 0, sizeof h5); h5.dwSize = sizeof h5;
    NET_DVR_STD_CONFIG sc; memset(&sc, 0, sizeof sc); sc.lpOutBuffer = &h5; sc.dwOutSize = sizeof h5;
    ok = NET_DVR_GetSTDConfig(uid, NET_DVR_GET_HDCFG_V50, &sc);
    if (ok)
        for (DWORD i = 0; i < h5.dwHDCount && i < MAX_DISKNUM_V30; i++) {
            if (i) r += ",";
            r += "{\"no\":" + num(h5.struHDInfoV50[i].dwHDNo) + ",\"cap_mb\":" + num(h5.struHDInfoV50[i].dwCapacity) + ",\"free_mb\":" +
                 num(h5.struHDInfoV50[i].dwFreeSpace) + ",\"status\":" + num(h5.struHDInfoV50[i].dwHdStatus) + "}";
        }
    return r + "]";
}

static void op_login(Obj &o) {
    std::string name = gs(o, "dev"), host = gs(o, "host"), user = gs(o, "user");
    int port = (int)gn(o, "port", 8000);
    auto pi = o.find("pw");
    if (name.empty() || host.empty() || user.empty()) { reply_err(-1, "thiếu dev/host/user"); return; }
    do_logout(name);   // đăng nhập lại: bỏ phiên cũ
    NET_DVR_USER_LOGIN_INFO li; memset(&li, 0, sizeof li);
    NET_DVR_DEVICEINFO_V40 di; memset(&di, 0, sizeof di);
    strncpy(li.sDeviceAddress, host.c_str(), sizeof li.sDeviceAddress - 1); li.wPort = port;
    strncpy(li.sUserName, user.c_str(), sizeof li.sUserName - 1);
    if (pi != o.end() && pi->second.type == 1) {
        strncpy(li.sPassword, pi->second.s.c_str(), sizeof li.sPassword - 1);
        std::fill(pi->second.s.begin(), pi->second.s.end(), 0);
    }
    li.bUseAsynLogin = 0;
    double t0 = now();
    LONG uid = NET_DVR_Login_V40(&li, &di);
    memset(li.sPassword, 0, sizeof li.sPassword);
    if (uid < 0) {
        logf("đăng nhập %s (%s:%d) LỖI %u sau %.1fs", name.c_str(), host.c_str(), port, NET_DVR_GetLastError(), now() - t0);
        reply_sdk("đăng nhập lỗi"); return;
    }
    NET_DVR_DEVICEINFO_V30 &d = di.struDeviceV30;
    LONG ch = d.byStartChan ? d.byStartChan : 1;
    std::string model, fw;
    NET_DVR_DEVICECFG_V40 dc; memset(&dc, 0, sizeof dc); DWORD n = 0;
    if (NET_DVR_GetDVRConfig(uid, NET_DVR_GET_DEVICECFG_V40, 0, &dc, sizeof dc, &n)) {
        model = devstr(dc.byDevTypeName, sizeof dc.byDevTypeName);
        DWORD bd = dc.dwSoftwareBuildDate;   // 0xYYMMDD
        char b[64]; snprintf(b, sizeof b, "V%u.%u.%u build %02u%02u%02u", dc.dwSoftwareVersion >> 24, (dc.dwSoftwareVersion >> 16) & 0xff,
                             dc.dwSoftwareVersion & 0xffff, (bd >> 16) & 0xff, (bd >> 8) & 0xff, bd & 0xff);
        fw = b;
    }
    {
        std::lock_guard<std::mutex> l(g_devm);
        Dev &x = g_devs[name]; x = Dev(); x.uid = uid; x.ch = ch;
    }
    logf("đăng nhập %s (%s:%d) ok uid=%d, %u kênh từ %ld, %.1fs", name.c_str(), host.c_str(), port, uid, d.byChanNum, (long)ch, now() - t0);
    reply_ok("\"model\":" + jstr(model) + ",\"serial\":" + jstr(devstr(d.sSerialNumber, sizeof d.sSerialNumber)) + ",\"fw\":" + jstr(fw) +
             ",\"chans\":" + num(d.byChanNum) + ",\"start_chan\":" + num(ch) + ",\"disks\":" + num(d.byDiskNum));
}

static int ptz_code(const std::string &c) {
    static const std::map<std::string, int> m = {{"up", 21}, {"down", 22}, {"left", 23}, {"right", 24}, {"upleft", 25}, {"upright", 26},
                                                 {"downleft", 27}, {"downright", 28}, {"zoomin", 11}, {"zoomout", 12}};
    auto i = m.find(c); return i == m.end() ? 0 : i->second;
}

static void op_ptz(Obj &o) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    int code = ptz_code(gs(o, "cmd"));
    if (!code) { reply_err(-1, "cmd không hợp lệ"); return; }
    int stop = gn(o, "stop", 0) ? 1 : 0;
    int spd = (int)gn(o, "speed", 4); if (spd < 1) spd = 1; if (spd > 7) spd = 7;
    if (!stop && d.ptz_cmd && d.ptz_cmd != code) NET_DVR_PTZControlWithSpeed_Other(d.uid, d.ch, d.ptz_cmd, 1, d.ptz_speed);  // dừng lệnh cũ
    BOOL ok = NET_DVR_PTZControlWithSpeed_Other(d.uid, d.ch, code, stop, spd);
    if (!ok && stop) ok = NET_DVR_PTZControl_Other(d.uid, d.ch, code, 1);
    if (!ok) { reply_sdk("ptz lỗi"); if (stop) { std::lock_guard<std::mutex> l(g_devm); auto i = g_devs.find(name); if (i != g_devs.end()) i->second.ptz_cmd = 0; } return; }
    {
        std::lock_guard<std::mutex> l(g_devm);
        auto i = g_devs.find(name);
        if (i != g_devs.end()) {
            if (stop) i->second.ptz_cmd = 0;
            else { i->second.ptz_cmd = code; i->second.ptz_speed = spd; i->second.ptz_deadline = now() + PTZ_AUTOSTOP; }
        }
    }
    reply_ok();
}

static void op_preset(Obj &o) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    std::string act = gs(o, "act"); int n = (int)gn(o, "n", 0);
    int code = act == "set" ? SET_PRESET : act == "clear" ? CLE_PRESET : act == "goto" ? GOTO_PRESET : 0;
    if (!code) { reply_err(-1, "act không hợp lệ"); return; }
    if (n < 1 || n > 255) { reply_err(-1, "n phải 1..255"); return; }
    if (!NET_DVR_PTZPreset_Other(d.uid, d.ch, code, n)) { reply_sdk("preset lỗi"); return; }
    reply_ok();
}

static void op_snap(Obj &o) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    std::string path = gs(o, "out");
    if (path.empty()) { reply_err(-1, "thiếu out"); return; }
    int q = (int)gn(o, "q", 2); if (q < 0 || q > 2) q = 2;   // 0 tốt nhất, 2 thấp (mặc định, ~90 KB/1080p)
    static std::vector<char> buf(8 << 20);
    NET_DVR_JPEGPARA jp; memset(&jp, 0, sizeof jp); jp.wPicSize = 0xff; jp.wPicQuality = q;
    DWORD len = 0;
    if (!NET_DVR_CaptureJPEGPicture_NEW(d.uid, d.ch, &jp, buf.data(), buf.size(), &len) || len == 0) { reply_sdk("chụp lỗi"); return; }
    // SDK đôi khi đệm vài byte 0 sau FFD9: cắt bỏ cho file JPEG gọn
    for (DWORD k = len, lim = len > 64 ? len - 64 : 1; k > lim; k--)
        if ((unsigned char)buf[k - 2] == 0xFF && (unsigned char)buf[k - 1] == 0xD9) { len = k; break; }
    std::string part = path + ".part";
    FILE *f = fopen(part.c_str(), "wb");
    if (!f) { reply_err(-3, "không ghi được file"); return; }
    bool ok = fwrite(buf.data(), 1, len, f) == len;
    ok = (fclose(f) == 0) && ok;
    if (!ok || rename(part.c_str(), path.c_str()) != 0) { unlink(part.c_str()); reply_err(-3, "không ghi được file"); return; }
    reply_ok("\"bytes\":" + num(len));
}

static void op_arm(Obj &o, bool on) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    if (on) {
        if (d.alarm >= 0) { reply_ok(); return; }
        NET_DVR_SETUPALARM_PARAM sp; memset(&sp, 0, sizeof sp); sp.dwSize = sizeof sp; sp.byLevel = 1; sp.byAlarmInfoType = 1;
        LONG h = NET_DVR_SetupAlarmChan_V41(d.uid, &sp);
        if (h < 0) { reply_sdk("arm lỗi"); return; }
        std::lock_guard<std::mutex> l(g_devm);
        auto i = g_devs.find(name); if (i != g_devs.end()) i->second.alarm = h;
    } else {
        if (d.alarm >= 0) NET_DVR_CloseAlarmChan_V30(d.alarm);
        std::lock_guard<std::mutex> l(g_devm);
        auto i = g_devs.find(name); if (i != g_devs.end()) i->second.alarm = -1;
    }
    logf("%s %s", on ? "arm" : "disarm", name.c_str());
    reply_ok();
}

static void op_disk(Obj &o) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    bool ok; std::string j = disks_json(d.uid, ok);
    if (!ok) { reply_sdk("đọc ổ lỗi"); return; }
    reply_ok("\"disks\":" + j);
}

// ---------- wifi / ISAPI: đọc (wifi, isapi) và ghi wifi (setwifi – lệnh ghi DUY NHẤT) ----------
static std::string sdk_err_json() {
    LONG e = 0; char *m = NET_DVR_GetErrorMsg(&e);
    return "{\"err\":" + std::to_string(e) + ",\"msg\":" + jstr(m ? devstr(m, 200) : "") + "}";
}
// giữ UTF-8 hợp lệ (bỏ ký tự điều khiển trừ \n \t), byte sai → '?'
static std::string clean_utf8(const std::string &s) {
    std::string r; size_t i = 0, n = s.size();
    while (i < n) {
        unsigned char c = s[i];
        int len = c < 0x80 ? 1 : (c >> 5) == 6 ? 2 : (c >> 4) == 14 ? 3 : (c >> 3) == 30 ? 4 : 0;
        bool ok = len && i + len <= n;
        for (int k = 1; ok && k < len; k++) ok = ((unsigned char)s[i + k] >> 6) == 2;
        if (!ok) { r += '?'; i++; continue; }
        if (len == 1 && c < 0x20 && c != '\n' && c != '\t') { i++; continue; }
        r.append(s, i, len); i += len;
    }
    return r;
}
// che nội dung các thẻ XML có tên chứa key/password/passwd/secret/psk (mật khẩu wifi…)
static std::string redact_xml(const std::string &x) {
    std::string r; size_t i = 0;
    while (i < x.size()) {
        size_t lt = x.find('<', i);
        if (lt == std::string::npos) { r += x.substr(i); break; }
        size_t gt = x.find('>', lt);
        if (gt == std::string::npos) { r += x.substr(i); break; }
        r += x.substr(i, gt + 1 - i);
        std::string tag = x.substr(lt + 1, gt - lt - 1), low;
        for (char c : tag) low += (char)tolower((unsigned char)c);
        i = gt + 1;
        bool open = !tag.empty() && tag[0] != '/' && tag[0] != '?' && tag[0] != '!' && tag.back() != '/';
        if (open && (low.find("key") != std::string::npos || low.find("passw") != std::string::npos ||
                     low.find("secret") != std::string::npos || low.find("psk") != std::string::npos)) {
            size_t nx = x.find('<', i);
            if (nx == std::string::npos) nx = x.size();
            if (nx > i) { r += "***"; i = nx; }
        }
    }
    return r;
}
// GET một URL ISAPI qua kênh SDK; trả {"status","xml"} hoặc {"err","msg"}
static std::string isapi_get(LONG uid, const std::string &url) {
    std::string req = "GET " + url;
    static std::vector<char> ob(256 << 10), sb(16 << 10);
    std::fill(ob.begin(), ob.end(), 0); std::fill(sb.begin(), sb.end(), 0);
    NET_DVR_XML_CONFIG_INPUT in; memset(&in, 0, sizeof in); in.dwSize = sizeof in;
    in.lpRequestUrl = (void *)req.c_str(); in.dwRequestUrlLen = req.size(); in.dwRecvTimeOut = 8000;
    NET_DVR_XML_CONFIG_OUTPUT ou; memset(&ou, 0, sizeof ou); ou.dwSize = sizeof ou;
    ou.lpOutBuffer = ob.data(); ou.dwOutBufferSize = ob.size() - 1; ou.lpStatusBuffer = sb.data(); ou.dwStatusSize = sb.size() - 1;
    if (!NET_DVR_STDXMLConfig(uid, &in, &ou)) {
        std::string e = sdk_err_json();
        if (memchr(sb.data(), '<', strnlen(sb.data(), sb.size()))) e.insert(e.size() - 1, ",\"status\":" + jstr(redact_xml(clean_utf8(std::string(sb.data(), strnlen(sb.data(), sb.size())).substr(0, 2000)))));
        return e;
    }
    std::string x(ob.data(), strnlen(ob.data(), ob.size()));
    if (x.size() > 60000) x = x.substr(0, 60000) + "...(cắt)";
    return "{\"xml\":" + jstr(redact_xml(clean_utf8(x))) + "}";
}
static std::string ipstr(const char *p) { return devstr(p, 16); }

static void op_wifi(Obj &o) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    std::string r; DWORD n = 0;
    // 1. cấu hình wifi (NET_DVR_GET_WIFI_CFG) – không trả mật khẩu, chỉ độ dài
    {
        static NET_DVR_WIFI_CFG w; memset(&w, 0, sizeof w); w.dwSize = sizeof w;
        if (NET_DVR_GetDVRConfig(d.uid, NET_DVR_GET_WIFI_CFG, 0, &w, sizeof w, &n)) {
            NET_DVR_WIFI_CFG_EX &c = w.struWifiCfg; NET_DVR_WIFIETHERNET &e = c.struEtherNet;
            char mac[24]; snprintf(mac, sizeof mac, "%02x:%02x:%02x:%02x:%02x:%02x", e.byMACAddr[0], e.byMACAddr[1], e.byMACAddr[2], e.byMACAddr[3], e.byMACAddr[4], e.byMACAddr[5]);
            size_t klen = 0;
            if (c.dwSecurity == 2 || c.dwSecurity == 4) klen = strnlen(c.key.wpa_psk.sKeyInfo, sizeof c.key.wpa_psk.sKeyInfo);
            r += "\"cfg\":{\"ssid\":" + jstr(devstr(c.sEssid, sizeof c.sEssid)) + ",\"mode\":" + num(c.dwMode) + ",\"security\":" + num(c.dwSecurity) +
                 ",\"key_len\":" + num(klen) + ",\"ip\":" + jstr(ipstr(e.sIpAddress)) + ",\"mask\":" + jstr(ipstr(e.sIpMask)) +
                 ",\"gw\":" + jstr(ipstr(e.sGatewayIpAddr)) + ",\"dhcp\":" + num(e.dwEnableDhcp) + ",\"mac\":" + jstr(mac) +
                 ",\"close_wifi\":" + num(e.byCloseWifi) + "}";
            memset(&w, 0, sizeof w);   // xoá mật khẩu wifi khỏi bộ nhớ
        } else r += "\"cfg\":" + sdk_err_json();
    }
    // 2. chế độ cổng mạng (0 tự chuyển, 1 dây)
    {
        NET_DVR_WIFI_WORKMODE m; memset(&m, 0, sizeof m); m.dwSize = sizeof m;
        if (NET_DVR_GetDVRConfig(d.uid, NET_DVR_GET_WIFI_WORKMODE, 0, &m, sizeof m, &n)) r += ",\"workmode\":" + num(m.dwNetworkInterfaceMode);
        else r += ",\"workmode\":" + sdk_err_json();
    }
    // 3. trạng thái kết nối wifi (1 đã nối, 2 chưa, 3 đang nối)
    {
        NET_DVR_WIFI_CONNECT_STATUS s; memset(&s, 0, sizeof s); s.dwSize = sizeof s;
        if (NET_DVR_GetDVRConfig(d.uid, NET_DVR_GET_WIFI_STATUS, 0, &s, sizeof s, &n))
            r += ",\"status\":{\"cur\":" + num(s.byCurStatus) + ",\"code\":" + num(s.dwErrorCode) + "}";
        else r += ",\"status\":" + sdk_err_json();
    }
    // 4. danh sách wifi camera thấy (chỉ đọc)
    {
        static NET_DVR_AP_INFO_LIST a; memset(&a, 0, sizeof a); a.dwSize = sizeof a;
        if (NET_DVR_GetDVRConfig(d.uid, NET_DVR_GET_AP_INFO_LIST, 0, &a, sizeof a, &n)) {
            r += ",\"aps\":[";
            for (DWORD i = 0; i < a.dwCount && i < WIFI_MAX_AP_COUNT; i++) {
                NET_DVR_AP_INFO &p = a.struApInfo[i];
                if (i) r += ",";
                r += "{\"ssid\":" + jstr(devstr(p.sSsid, sizeof p.sSsid)) + ",\"sec\":" + num(p.dwSecurity) + ",\"ch\":" + num(p.dwChannel) +
                     ",\"signal\":" + num(p.dwSignalStrength) + "}";
            }
            r += "]";
        } else r += ",\"aps\":" + sdk_err_json();
    }
    // 5. ISAPI (nếu firmware có): giao diện mạng + wifi
    if (gn(o, "isapi", 1)) {
        r += ",\"isapi_ifaces\":" + isapi_get(d.uid, "/ISAPI/System/Network/interfaces");
        r += ",\"isapi_wireless\":" + isapi_get(d.uid, "/ISAPI/System/Network/interfaces/2/wireless");
    }
    logf("wifi %s (chỉ đọc)", name.c_str());
    reply_ok(r);
}

// GET một URL ISAPI bất kỳ (chỉ GET, url phải bắt đầu bằng /ISAPI/)
static void op_isapi(Obj &o) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    std::string url = gs(o, "url");
    if (url.compare(0, 7, "/ISAPI/") != 0 || url.find_first_of(" \r\n") != std::string::npos) { reply_err(-1, "url phải bắt đầu /ISAPI/"); return; }
    reply_ok("\"res\":" + isapi_get(d.uid, url));   // lỗi ISAPI nằm trong res.err
}

// Cloud EZVIZ/nền tảng (EZVIZ_ACCESS_CFG): ezviz = đọc, setezviz = bật/tắt (ghi).
// Cấu trúc có mã xác minh (= mật khẩu camera EZVIZ) và operate code: chỉ trả độ dài, không trả nội dung.
// đọc EZVIZ_ACCESS_CFG: thử kênh 0, kênh camera, -1; trả kênh đọc được qua *chan, lỗi ghi vào tried
static bool ezviz_get(const Dev &d, NET_DVR_EZVIZ_ACCESS_CFG &e, LONG *chan, std::string &tried) {
    DWORD n = 0; const LONG chans[] = {0, d.ch, -1};
    for (LONG ch : chans) {
        memset(&e, 0, sizeof e); e.dwSize = sizeof e;
        if (NET_DVR_GetDVRConfig(d.uid, NET_DVR_GET_EZVIZ_ACCESS_CFG, ch, &e, sizeof e, &n)) { *chan = ch; return true; }
        tried += (tried.empty() ? "" : ", ") + std::to_string(ch) + ":" + std::to_string(NET_DVR_GetLastError());
    }
    return false;
}
static std::string ezviz_json(const NET_DVR_EZVIZ_ACCESS_CFG &e, LONG ch) {
    return "\"chan\":" + num(ch) + ",\"enable\":" + num(e.byEnable) + ",\"dev_status\":" + num(e.byDeviceStatus) +
        ",\"redirect\":" + num(e.byAllowRedirect) + ",\"domain\":" + jstr(devstr(e.byDomainName, sizeof e.byDomainName)) +
        ",\"net_mode\":" + num(e.byNetMode) + ",\"offline_status\":" + num(e.byOfflineStatus) + ",\"timing\":" + num(e.byEnableTiming) +
        ",\"vcode_len\":" + num(strnlen((const char *)e.byVerificationCode, sizeof e.byVerificationCode)) +
        ",\"opcode_len\":" + num(strnlen((const char *)e.byOperateCode, sizeof e.byOperateCode));
}
static void op_ezviz(Obj &o) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    static NET_DVR_EZVIZ_ACCESS_CFG e; LONG ch = 0; std::string tried;
    if (!ezviz_get(d, e, &ch, tried)) { memset(&e, 0, sizeof e); reply_sdk(("đọc EZVIZ access lỗi (kênh:mã " + tried + ")").c_str()); return; }
    std::string r = ezviz_json(e, ch);
    memset(&e, 0, sizeof e);
    logf("ezviz %s (chỉ đọc) kênh %ld", name.c_str(), (long)ch);
    reply_ok(r);
}

// Kích hoạt camera CHƯA kích hoạt và đặt mật khẩu mới (NET_DVR_ActivateDevice) – KHÔNG cần đăng nhập trước.
// Trường: host, port (SDK, mặc định 8000), pw (mật khẩu mới, 8..16 ký tự, chỉ qua stdin). Trả lời: {} khi ok.
// Mã SDK hay gặp: 252 camera đã kích hoạt rồi, 251 mật khẩu quá yếu, 26/2160 sai định dạng mật khẩu.
static void op_activate(Obj &o) {
    std::string host = gs(o, "host");
    int port = (int)gn(o, "port", 8000);
    auto pi = o.find("pw");
    std::string pw = (pi != o.end() && pi->second.type == 1) ? pi->second.s : "";
    struct Wipe { std::string &k; ~Wipe() { std::fill(k.begin(), k.end(), 0); } } wipe{pw};
    if (host.empty()) { reply_err(-1, "thiếu host"); return; }
    if (pw.size() < 8 || pw.size() > PASSWD_LEN) { reply_err(-1, "mật khẩu mới phải 8..16 ký tự"); return; }
    NET_DVR_ACTIVATECFG ac; memset(&ac, 0, sizeof ac); ac.dwSize = sizeof ac;
    memcpy(ac.sPassword, pw.data(), pw.size());
    ac.byLoginMode = 0;   // Private SDK
    BOOL ok = NET_DVR_ActivateDevice((char *)host.c_str(), (WORD)port, &ac);
    memset(&ac, 0, sizeof ac);
    if (!ok) { logf("activate %s:%d LỖI %u", host.c_str(), port, NET_DVR_GetLastError()); reply_sdk("kích hoạt lỗi"); return; }
    logf("activate %s:%d ok (đặt mật khẩu mới)", host.c_str(), port);
    reply_ok();
}

// Bật/tắt truy cập cloud (NET_DVR_SET_EZVIZ_ACCESS_CFG): đọc cấu hình hiện có, chỉ đổi các trường được gửi, ghi lại đúng kênh đọc được.
// Trường: dev, enable (0/1, bắt buộc), domain (tuỳ chọn: máy chủ cloud, 1..63 ký tự ASCII in được, không dấu cách),
// vcode (tuỳ chọn: mã xác minh, 6..31 ký tự, chỉ qua stdin – thường cần khi bật lại mà camera không giữ mã), dry (1 = không ghi).
// Trả lời: {"applied", ...như ezviz, "before_enable","before_domain"}.
static void op_setezviz(Obj &o) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    auto vi = o.find("vcode");
    std::string vcode = (vi != o.end() && vi->second.type == 1) ? vi->second.s : "";
    if (vi != o.end()) std::fill(vi->second.s.begin(), vi->second.s.end(), 0);
    struct Wipe { std::string &k; ~Wipe() { std::fill(k.begin(), k.end(), 0); } } wipe{vcode};
    if (!has(o, "enable")) { reply_err(-1, "thiếu enable (0/1)"); return; }
    int en = gn(o, "enable", 0) ? 1 : 0;
    bool dry = gn(o, "dry", 0) != 0;
    std::string domain = gs(o, "domain");
    if (!domain.empty()) {
        bool ok = domain.size() < MAX_DOMAIN_NAME;
        for (unsigned char c : domain) ok = ok && c > 0x20 && c < 0x7f;
        if (!ok) { reply_err(-1, "domain phải 1..63 ký tự ASCII, không dấu cách"); return; }
    }
    if (!vcode.empty() && (vcode.size() < 6 || vcode.size() >= NET_SDK_MAX_VERIFICATION_CODE_LEN)) { reply_err(-1, "vcode phải 6..31 ký tự"); return; }
    static NET_DVR_EZVIZ_ACCESS_CFG e; LONG ch = 0; std::string tried;
    if (!ezviz_get(d, e, &ch, tried)) { memset(&e, 0, sizeof e); reply_sdk(("đọc EZVIZ access lỗi (kênh:mã " + tried + ")").c_str()); return; }
    std::string before = ",\"before_enable\":" + num(e.byEnable) + ",\"before_domain\":" + jstr(devstr(e.byDomainName, sizeof e.byDomainName));
    e.dwSize = sizeof e;
    e.byEnable = en;
    if (!domain.empty()) { memset(e.byDomainName, 0, sizeof e.byDomainName); memcpy(e.byDomainName, domain.data(), domain.size()); }
    if (!vcode.empty()) { memset(e.byVerificationCode, 0, sizeof e.byVerificationCode); memcpy(e.byVerificationCode, vcode.data(), vcode.size()); }
    BOOL ok = TRUE;
    if (!dry) ok = NET_DVR_SetDVRConfig(d.uid, NET_DVR_SET_EZVIZ_ACCESS_CFG, ch, &e, sizeof e);
    std::string r = ezviz_json(e, ch);
    memset(&e, 0, sizeof e);
    if (!ok) { logf("setezviz %s LỖI %u", name.c_str(), NET_DVR_GetLastError()); reply_sdk("ghi EZVIZ access lỗi"); return; }
    logf("setezviz %s enable=%d%s%s %s", name.c_str(), en, domain.empty() ? "" : " domain=", domain.c_str(), dry ? "(thử, không ghi)" : "đã ghi");
    reply_ok(std::string("\"applied\":") + (dry ? "false" : "true") + "," + r + before);
}

// Ghi wifi: đọc cấu hình hiện có, đổi ssid/bảo mật/mật khẩu, bật DHCP + DNS tự động, rồi ghi (NET_DVR_SET_WIFI_CFG).
// Trường: dev, ssid, security (0 mở, 2 WPA-PSK, 4 WPA2-PSK), key (mật khẩu wifi, 8–63 ký tự; chỉ qua stdin, xoá sau khi dùng),
// dry (1 = chỉ dựng và kiểm, không ghi). Trả lời: {"applied":true|false,"ssid","security","key_len"}.
static void op_setwifi(Obj &o) {
    std::string name; Dev d; if (!get_dev(o, name, d)) return;
    std::string ssid = gs(o, "ssid");
    int sec = (int)gn(o, "security", 4);
    bool dry = gn(o, "dry", 0) != 0;
    auto ki = o.find("key");
    std::string key = (ki != o.end() && ki->second.type == 1) ? ki->second.s : "";
    if (ki != o.end()) std::fill(ki->second.s.begin(), ki->second.s.end(), 0);
    struct Wipe { std::string &k; ~Wipe() { std::fill(k.begin(), k.end(), 0); } } wipe{key};
    if (ssid.empty() || ssid.size() > IW_ESSID_MAX_SIZE) { reply_err(-1, "ssid phải 1..32 byte"); return; }
    if (sec != 0 && sec != 2 && sec != 4) { reply_err(-1, "security chỉ hỗ trợ 0 (mở), 2 (WPA-PSK), 4 (WPA2-PSK)"); return; }
    if (sec && (key.size() < WIFI_WPA_PSK_MIN_KEY_LENGTH || key.size() > WIFI_WPA_PSK_MAX_KEY_LENGTH)) { reply_err(-1, "mật khẩu wifi phải 8..63 ký tự"); return; }
    static NET_DVR_WIFI_CFG w; memset(&w, 0, sizeof w); w.dwSize = sizeof w; DWORD n = 0;
    if (!NET_DVR_GetDVRConfig(d.uid, NET_DVR_GET_WIFI_CFG, 0, &w, sizeof w, &n)) { reply_sdk("đọc wifi lỗi (camera không cho cấu hình wifi qua SDK?)"); return; }
    NET_DVR_WIFI_CFG_EX &c = w.struWifiCfg;
    w.dwSize = sizeof w;
    memset(c.sEssid, 0, sizeof c.sEssid); memcpy(c.sEssid, ssid.data(), ssid.size());
    c.dwMode = 0;               // managed
    c.dwSecurity = sec;
    memset(&c.key, 0, sizeof c.key);
    if (sec) {
        c.key.wpa_psk.dwKeyLength = key.size();
        memcpy(c.key.wpa_psk.sKeyInfo, key.data(), key.size());
        c.key.wpa_psk.byEncryptType = 0;   // AES
    }
    c.struEtherNet.dwEnableDhcp = 1; c.struEtherNet.dwAutoDns = 1; c.struEtherNet.byCloseWifi = 0;
    BOOL ok = TRUE;
    if (!dry) ok = NET_DVR_SetDVRConfig(d.uid, NET_DVR_SET_WIFI_CFG, 0, &w, sizeof w);
    memset(&w, 0, sizeof w);
    if (!ok) { logf("setwifi %s LỖI %u", name.c_str(), NET_DVR_GetLastError()); reply_sdk("ghi wifi lỗi"); return; }
    logf("setwifi %s ssid=%s sec=%d %s", name.c_str(), devstr(ssid.data(), ssid.size()).c_str(), sec, dry ? "(thử, không ghi)" : "đã ghi");
    reply_ok(std::string("\"applied\":") + (dry ? "false" : "true") + ",\"ssid\":" + jstr(clean_utf8(ssid)) + ",\"security\":" + num(sec) +
             ",\"key_len\":" + num(key.size()));
}

#ifdef __ANDROID__
// Bản Android: mọi .so của SDK nằm phẳng một thư mục (không có HCNetSDKCom/), cùng chỗ với file thực thi.
// Chỉ cho SDK biết thư mục đó + libcrypto/libssl trong đó, không phụ thuộc cwd. Nạp thư viện lúc bật vẫn cần
// LD_LIBRARY_PATH trỏ vào cùng thư mục. Lớp hikcrypto (libhikcrypto.so cạnh hikd, hoặc HIKD_CRYPTO=đường dẫn;
// HIKD_CRYPTO=off để tắt) làm LIBEAY nếu có, không thì dùng libcrypto.so: chạy native thì SDK vẫn sinh lại khoá RSA
// mỗi ~60 s, lúc rảnh tốn 6-8% một nhân. Xem hikcrypto.c.
static void android_sdk_paths() {
    char exe[4096]; ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0) { logf("không đọc được /proc/self/exe, để SDK tự tìm thư viện"); return; }
    exe[n] = 0;
    std::string dir = exe; dir = dir.substr(0, dir.rfind('/'));
    static NET_DVR_LOCAL_SDK_PATH sp;
    if (dir.size() >= sizeof sp.sPath) { logf("đường dẫn SDK quá dài: %s", dir.c_str()); return; }
    memset(&sp, 0, sizeof sp); memcpy(sp.sPath, dir.data(), dir.size());
    if (!NET_DVR_SetSDKInitCfg(NET_SDK_INIT_CFG_SDK_PATH, &sp)) logf("SDK không nhận SDK_PATH %s", dir.c_str());
    static char crypto[4096], ssl[4096];
    snprintf(crypto, sizeof crypto, "%s/libcrypto.so", dir.c_str());
    snprintf(ssl, sizeof ssl, "%s/libssl.so", dir.c_str());
    const char *env = getenv("HIKD_CRYPTO");
    std::string cp = env && *env ? std::string(env) : dir + "/libhikcrypto.so";
    if (cp != "off" && cp.size() < sizeof crypto && access(cp.c_str(), R_OK) == 0) {
        snprintf(crypto, sizeof crypto, "%s", cp.c_str());
        logf("hikcrypto: %s", crypto);
    } else logf("hikcrypto: không dùng (%s)", cp.c_str());
    if (!NET_DVR_SetSDKInitCfg(NET_SDK_INIT_CFG_LIBEAY_PATH, crypto)) logf("SDK không nhận libcrypto %s", crypto);
    if (!NET_DVR_SetSDKInitCfg(NET_SDK_INIT_CFG_SSLEAY_PATH, ssl)) logf("SDK không nhận libssl %s", ssl);
}
#endif

int main() {
    signal(SIGPIPE, SIG_IGN);
    double t0 = now();
#ifdef __ANDROID__
    android_sdk_paths();
#else
    // Lớp hikcrypto (libhikcrypto.so cạnh hikd, hoặc HIKD_CRYPTO=đường dẫn; HIKD_CRYPTO=off để tắt): giữ khoá RSA
    // đã sinh, tránh luồng nền của SDK sinh lại khoá mỗi ~2 phút (dưới qemu tốn 100% một nhân). Xem hikcrypto.c.
    {
        std::string cp;
        const char *env = getenv("HIKD_CRYPTO");
        if (env && *env) cp = env;
        else {
            char exe[4096]; ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
            if (n > 0) { exe[n] = 0; cp = exe; size_t sl = cp.rfind('/'); cp = (sl == std::string::npos ? "." : cp.substr(0, sl)) + "/libhikcrypto.so"; }
        }
        if (cp != "off" && access(cp.c_str(), R_OK) == 0) {
            static char path[4096]; snprintf(path, sizeof path, "%s", cp.c_str());
            bool ok = NET_DVR_SetSDKInitCfg(NET_SDK_INIT_CFG_LIBEAY_PATH, path);
            logf("hikcrypto: %s (%s)", path, ok ? "ok" : "SDK không nhận");
        } else logf("hikcrypto: không dùng (%s)", cp.c_str());
    }
#endif
    if (!NET_DVR_Init()) { logf("NET_DVR_Init lỗi %u", NET_DVR_GetLastError()); return 1; }
#ifdef __ANDROID__
    NET_DVR_SetLogToFile(0, NULL, TRUE);   // không cho SDK ghi log vào đâu cả (mức 0 = tắt)
#endif
    NET_DVR_SetConnectTime(5000, 1);
    NET_DVR_SetReconnect(10000, TRUE);
    NET_DVR_SetExceptionCallBack_V30(0, NULL, on_exc, NULL);
    NET_DVR_SetDVRMessageCallBack_V50(0, on_msg, NULL);
    std::thread wd(watchdog);
    logf("sẵn sàng sau %.2fs (SDK %08x)", now() - t0, NET_DVR_GetSDKVersion());
    out(std::string("{\"ev\":\"ready\",\"ver\":") + jstr(VER) + "}");

    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.find_first_not_of(" \t\r") == std::string::npos) continue;
        Obj o;
        g_id = "null";
        if (!parse(line, o)) { std::fill(line.begin(), line.end(), 0); reply_err(-1, "JSON không hợp lệ"); continue; }
        std::fill(line.begin(), line.end(), 0);   // dòng có thể chứa mật khẩu
        if (has(o, "id")) {
            Val &v = o["id"];
            g_id = v.type == 2 ? num(v.n) : v.type == 1 ? jstr(v.s) : "null";
        }
        std::string op = gs(o, "op");
        if (op == "ping") reply_ok();
        else if (op == "login") op_login(o);
        else if (op == "logout") { std::string n = gs(o, "dev"); if (n.empty()) reply_err(-1, "thiếu dev"); else { do_logout(n); reply_ok(); } }
        else if (op == "ptz") op_ptz(o);
        else if (op == "preset") op_preset(o);
        else if (op == "snap") op_snap(o);
        else if (op == "arm") op_arm(o, true);
        else if (op == "disarm") op_arm(o, false);
        else if (op == "disk") op_disk(o);
        else if (op == "wifi") op_wifi(o);
        else if (op == "isapi") op_isapi(o);
        else if (op == "setwifi") op_setwifi(o);
        else if (op == "ezviz") op_ezviz(o);
        else if (op == "activate") op_activate(o);
        else if (op == "setezviz") op_setezviz(o);
        else reply_err(-1, "op không hỗ trợ");
        for (const char *sk : {"pw", "key", "vcode"}) { auto pi = o.find(sk); if (pi != o.end()) std::fill(pi->second.s.begin(), pi->second.s.end(), 0); }
    }

    logf("stdin đóng, thoát");
    g_quit = true; wd.join();
    std::vector<std::string> names;
    { std::lock_guard<std::mutex> l(g_devm); for (auto &kv : g_devs) names.push_back(kv.first); }
    for (auto &n : names) do_logout(n);
    // NET_DVR_Cleanup đôi khi treo lâu dưới qemu sau khi đã đăng nhập: cho tối đa 5 giây rồi thoát hẳn.
    std::atomic<bool> done{false};
    std::thread([&done] { NET_DVR_Cleanup(); done = true; }).detach();
    for (int i = 0; i < 50 && !done; i++) std::this_thread::sleep_for(std::chrono::milliseconds(100));
    logf("thoát%s", done ? "" : " (Cleanup chưa xong sau 5s, bỏ qua)");
    fflush(stdout); fflush(stderr);
    _exit(0);
}
