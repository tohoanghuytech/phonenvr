package io.github.phonenvr.tv;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.SurfaceTexture;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.opengl.GLES11Ext;
import android.opengl.GLES20;
import android.opengl.GLSurfaceView;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.util.Log;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.Surface;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.annotation.OptIn;
import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.MediaItem;
import androidx.media3.common.MimeTypes;
import androidx.media3.common.PlaybackException;
import androidx.media3.common.Player;
import androidx.media3.common.VideoSize;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.exoplayer.DecoderCounters;
import androidx.media3.exoplayer.DecoderReuseEvaluation;
import androidx.media3.exoplayer.DefaultLoadControl;
import androidx.media3.exoplayer.DefaultRenderersFactory;
import androidx.media3.exoplayer.ExoPlayer;
import androidx.media3.exoplayer.analytics.AnalyticsListener;
import androidx.media3.exoplayer.mediacodec.MediaCodecInfo;
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector;
import androidx.media3.exoplayer.mediacodec.MediaCodecUtil;
import androidx.media3.exoplayer.rtsp.RtspMediaSource;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

import javax.microedition.khronos.egl.EGLConfig;
import javax.microedition.khronos.opengles.GL10;

/**
 * App Android TV xem camera PhoneNVR, phát trực tiếp RTSP từ MediaMTX trên PhoneNVR (ExoPlayer), không qua WebView.
 *  - Đăng nhập bằng tài khoản web (quản trị hoặc người xem). Phiên (cookie cctv_s) dùng làm mật khẩu RTSP:
 *    MediaMTX hỏi cctv.py (/api/mtxauth) trước mỗi lượt đọc, nên TV chỉ xem được camera tài khoản đó được phép.
 *    TV không bao giờ biết mật khẩu camera.
 *  - Danh sách camera, nhóm, số góc (views) lấy từ /api/status: lúc mở, lúc quay lại app và mỗi phút.
 *    Camera nhiều góc: trên TV LUÔN tách mỗi góc một ô 16:9 (bỏ qua "Gộp 1 ô" của web – gộp thì góc quá nhỏ trên TV).
 *  - Mọi luồng vẽ lên một GLSurfaceView: giữ đúng tỉ lệ, cắt từng góc của camera nhiều góc.
 *  - Lưới dùng luồng phụ, giải mã phần mềm (ngân sách MAXSW phần ~640×360), H.264 khó thì phần cứng (MAXHW bộ).
 *    Chip TV giải H.265 bằng phần cứng không ổn định nên ở lưới H.265 chỉ giải phần mềm.
 *  - Xem lớn (OK): luồng chính HD bằng phần cứng, có tiếng. Lưới: không tiếng; OK 2 lần nhanh (hoặc ▶‖) bật tiếng ô đang chọn.
 * Phím: mũi tên chọn ô · ↑ ở hàng đầu = thanh nhóm · CH+/CH- đổi nhóm · OK xem lớn · OK×2 bật/tắt tiếng ·
 *       Menu tuỳ chọn · Back quay lại/thoát.
 */
@OptIn(markerClass = UnstableApi.class)
public class MainActivity extends Activity {
    static final String TAG = "PNVRTV";
    static final String DEFAULT_SERVER = "", COOKIE = "cctv_s", ALL = "Tất cả";
    static final int BG = 0xFF0B0D12, CARD = 0xFF151922, ACCENT = 0xFF4CC2FF, MUTED = 0xFF8A93A3, WARN = 0xFFFB923C;
    static final long REFRESH_MS = 60_000, RENEW_MS = 3L * 86400_000;

    // ---------- dữ liệu ----------
    static class Cam {
        String id, name, sub, main, subCodec = ""; int views; boolean split; List<String> groups = new ArrayList<>();
    }

    static class Stream {
        Cam cam; String path, mode; boolean hd, audio;
        boolean parked; long since;   // parked: chờ lượt (lưới quá sức TV) – giữ khung hình cuối, xoay vòng; since: lúc bắt đầu phát/dừng
        ExoPlayer p;
        int tex; SurfaceTexture st; Surface surf;
        final AtomicBoolean avail = new AtomicBoolean();
        final float[] tm = new float[16];
        volatile int vw, vh; volatile boolean hasFrame, released;
        String decoder = "", err = "", mime = ""; boolean firstFrame; int stuck;
        long lastRend; float fps, speed = 1f;
        Runnable onFirst;
    }

    static class Quad {          // một mảnh vẽ: góc k/n của luồng s vào hình chữ nhật (px, gốc trên trái)
        Stream s; int k, n; float l, t, r, b; boolean fit;
    }

    static class Tile {          // một ô chọn được: khung chữ + các mảnh vẽ
        Stream s; Cam cam; String sub = ""; float l, t, r, b; List<Quad> q = new ArrayList<>();
        View box; TextView label, msg, info;
    }

    final Handler h = new Handler(Looper.getMainLooper());
    final ExecutorService net = Executors.newSingleThreadExecutor();
    SharedPreferences prefs;
    String server, token;
    int maxSw = 6, maxHw = 2;
    boolean debug, netBad, started;
    String camSig = "";
    final List<Cam> cams = new ArrayList<>();
    final List<String> groups = new ArrayList<>();
    int gi;                       // nhóm đang xem
    final List<Stream> streams = new ArrayList<>();
    List<Tile> tiles = new ArrayList<>();
    volatile List<Quad> draw = Collections.emptyList();
    int sel;                      // ô đang chọn
    int barSel = -1;              // -1: đang ở lưới; 0..groups-1: nhóm; groups.size(): nút Tuỳ chọn
    Cam focus;                    // đang xem lớn
    String soundCam;              // ở lưới: camera đang bật tiếng
    int bigView;
    long lastBack, lastOk;
    boolean focusMuted;
    static final long DOUBLE_MS = 400;          // hai lần OK trong khoảng này = bấm đúp
    Runnable pendingOk;                          // lưới: OK 1 lần chờ xem có lần 2 không rồi mới xem lớn

    GLSurfaceView gl;
    Rend rend;
    FrameLayout root, over, loginPane;
    LinearLayout bar, chips;
    TextView clock, hint, netMsg, loginErr;
    EditText edServer, edUser, edPass;
    Button btnLogin;
    int W, H, barH;

    // ---------- khởi động ----------
    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        prefs = getSharedPreferences("tv", MODE_PRIVATE);
        server = prefs.getString("server", DEFAULT_SERVER);
        token = prefs.getString("token", null);
        maxSw = prefs.getInt("maxsw", 6);
        maxHw = prefs.getInt("maxhw", 2);
        focusMuted = prefs.getBoolean("fmute", false);

        root = new FrameLayout(this);
        root.setBackgroundColor(BG);
        gl = new GLSurfaceView(this);
        gl.setEGLContextClientVersion(2);
        rend = new Rend();
        gl.setRenderer(rend);
        gl.setRenderMode(GLSurfaceView.RENDERMODE_WHEN_DIRTY);
        root.addView(gl, new FrameLayout.LayoutParams(-1, -1));
        over = new FrameLayout(this);
        root.addView(over, new FrameLayout.LayoutParams(-1, -1));
        buildBar();
        hint = text(18, MUTED, false);
        hint.setGravity(Gravity.CENTER);
        hint.setPadding(24, 10, 24, 10);
        hint.setBackground(round(0xCC151922, 999, 0, 0));
        hint.setVisibility(View.GONE);
        root.addView(hint, new FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL));
        buildLogin();
        setContentView(root);

        root.post(() -> {
            W = root.getWidth(); H = root.getHeight(); barH = Math.round(H * 0.075f);
            bar.getLayoutParams().height = barH; bar.requestLayout();
            if (token == null) { showLogin(null); return; }
            String cached = prefs.getString("cams", null);       // hiện ngay danh sách lần trước, rồi hỏi PhoneNVR
            if (cached != null) applyStatus(cached);
            refresh();
        });
        h.post(tick);
        h.postDelayed(stats, 5000);
        h.postDelayed(catchUp, 500);
        h.postDelayed(periodic, REFRESH_MS);
        h.postDelayed(rotate, 1000);
    }

    // ---------- nói chuyện với PhoneNVR (cctv.py) ----------
    static class Resp { int code; String body = "", cookie; }

    String base() {
        String s = server.trim();
        if (!s.startsWith("http://") && !s.startsWith("https://")) s = "http://" + s;
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        return s;
    }

    String rtspBase() {           // MediaMTX RTSP cùng máy với web, cổng 8554; mật khẩu = phiên đăng nhập
        String host = Uri.parse(base()).getHost();
        return "rtsp://tv:" + token + "@" + host + ":8554/";
    }

    Resp http(String method, String path, String json) throws Exception {   // chạy trên luồng net
        HttpURLConnection c = (HttpURLConnection) new URL(base() + path).openConnection();
        try {
            c.setConnectTimeout(5000); c.setReadTimeout(10000);
            c.setRequestMethod(method);
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            if (token != null) c.setRequestProperty("Cookie", COOKIE + "=" + token);
            if (json != null) {
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                OutputStream o = c.getOutputStream(); o.write(json.getBytes("UTF-8")); o.close();
            }
            Resp r = new Resp();
            r.code = c.getResponseCode();
            InputStream in = r.code >= 400 ? c.getErrorStream() : c.getInputStream();
            if (in != null) {
                ByteArrayOutputStream bo = new ByteArrayOutputStream(); byte[] buf = new byte[8192]; int n;
                while ((n = in.read(buf)) > 0) bo.write(buf, 0, n);
                in.close(); r.body = bo.toString("UTF-8");
            }
            Map<String, List<String>> hs = c.getHeaderFields();
            for (Map.Entry<String, List<String>> e : hs.entrySet()) {
                if (e.getKey() == null || !"set-cookie".equalsIgnoreCase(e.getKey())) continue;
                for (String v : e.getValue()) {
                    String kv = v.split(";", 2)[0].trim();
                    if (kv.startsWith(COOKIE + "=") && kv.length() > COOKIE.length() + 1) r.cookie = kv.substring(COOKIE.length() + 1);
                }
            }
            return r;
        } finally { c.disconnect(); }
    }

    static String errOf(Resp r, String dflt) {
        try { String e = new JSONObject(r.body).optString("error", ""); if (!e.isEmpty()) return e; } catch (Exception ignored) { }
        return dflt;
    }

    void saveToken(String t) {
        token = t;
        prefs.edit().putString("token", t).putLong("token_at", System.currentTimeMillis()).apply();
    }

    /** Lấy danh sách camera (và gia hạn phiên khi đã cũ). Kết quả áp dụng trên luồng giao diện. */
    void refresh() {
        if (token == null) return;
        final String tok = token;
        net.execute(() -> {
            try {
                if (System.currentTimeMillis() - prefs.getLong("token_at", 0) > RENEW_MS) {
                    Resp rn = http("POST", "/api/renew", "{}");
                    if (rn.code == 200 && rn.cookie != null) h.post(() -> { if (tok.equals(token)) saveToken(rn.cookie); });
                }
                Resp r = http("GET", "/api/status", null);
                h.post(() -> {
                    if (!tok.equals(token)) return;
                    if (r.code == 401) { logout(false); showLogin("Phiên đăng nhập đã hết hạn hoặc bị thu hồi. Đăng nhập lại."); return; }
                    if (r.code != 200) { setNetBad(true); return; }
                    setNetBad(false);
                    applyStatus(r.body);
                });
            } catch (Exception e) {
                Log.w(TAG, "refresh: " + e);
                h.post(() -> setNetBad(true));
            }
        });
    }

    final Runnable periodic = new Runnable() {
        @Override public void run() { if (started) refresh(); h.postDelayed(this, REFRESH_MS); }
    };

    void setNetBad(boolean bad) {
        netBad = bad;
        netMsg.setVisibility(bad ? View.VISIBLE : View.GONE);
        if (bad && cams.isEmpty() && loginPane.getVisibility() != View.VISIBLE)
            showHint("Không liên lạc được PhoneNVR (" + server + ") · đang thử lại…", 0);
    }

    /** /api/status → danh sách camera. Chỉ dựng lại khi thông tin hiển thị thay đổi (thêm/bớt/đổi tên/nhóm/góc). */
    void applyStatus(String body) {
        List<Cam> nc = new ArrayList<>();
        LinkedHashSet<String> gs = new LinkedHashSet<>();
        boolean noGroup = false;
        StringBuilder sig = new StringBuilder();
        try {
            JSONArray a = new JSONObject(body).getJSONArray("cams");
            for (int i = 0; i < a.length(); i++) {
                JSONObject o = a.getJSONObject(i);
                if (o.optBoolean("hidden")) continue;
                Cam c = new Cam();
                c.id = o.getString("id"); c.name = o.optString("name", c.id);
                c.views = o.optInt("views", 0); c.split = o.optBoolean("split");
                JSONObject p = o.optJSONObject("paths");
                c.sub = p == null ? null : nz(p.optString("sub", null));
                c.main = p == null ? null : nz(p.optString("main", null));
                if (c.sub == null) c.sub = c.main != null ? c.main : c.id;
                if (c.main == null) c.main = c.sub;
                JSONObject cd = o.optJSONObject("codecs");      // "H264"/"H265"/"" (chưa biết: PhoneNVR chưa mở luồng đó lần nào)
                if (cd != null) c.subCodec = cd.optString(p != null && p.optString("sub", "").equals(c.sub) ? "sub" : "main", "");
                JSONArray g = o.optJSONArray("groups");
                if (g != null) for (int j = 0; j < g.length(); j++) { String x = g.getString(j); if (!x.isEmpty()) { c.groups.add(x); gs.add(x); } }
                if (c.groups.isEmpty()) noGroup = true;
                nc.add(c);
                sig.append(c.id).append('|').append(c.name).append('|').append(c.sub).append('|').append(c.main).append('|')
                        .append(c.views).append('|').append(c.split).append('|').append(c.groups).append('\n');
            }
        } catch (Exception e) { Log.w(TAG, "status: " + e); return; }
        prefs.edit().putString("cams", body).apply();
        if (sig.toString().equals(camSig) && started) return;
        camSig = sig.toString();
        String curGroup = groups.isEmpty() ? prefs.getString("group", null) : groups.get(gi);
        String focusId = focus == null ? null : focus.id;
        cams.clear(); cams.addAll(nc);
        groups.clear(); groups.addAll(gs);
        if (groups.size() != 1 || noGroup) groups.add(ALL);
        gi = Math.max(0, curGroup == null ? 0 : groups.indexOf(curGroup));
        hint.setVisibility(View.GONE);
        if (cams.isEmpty()) {
            releaseAll(); focus = null; setTiles(new ArrayList<>(), true); renderChips();
            bar.setVisibility(View.VISIBLE);
            showHint("Tài khoản này chưa được xem camera nào", 0);
            started = true;
            return;
        }
        boolean wasStarted = started;
        started = true;
        Cam f = null;
        for (Cam c : cams) if (c.id.equals(focusId)) f = c;
        if (focusId != null && f != null) {      // đang xem lớn: giữ nguyên, chỉ cập nhật thông tin camera
            focus = f;
            for (Stream s : streams) s.cam = f;
            layoutFocus();
            return;
        }
        if (wasStarted && focusId != null) showHint("Camera đang xem đã bị gỡ khỏi danh sách", 4000);
        focus = null;
        startGroup();
    }

    static String nz(String s) { return s == null || s.isEmpty() || "null".equals(s) ? null : s; }

    // ---------- đăng nhập ----------
    void buildLogin() {
        loginPane = new FrameLayout(this);
        loginPane.setBackgroundColor(BG);
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(48, 40, 48, 40);
        card.setBackground(round(0xFF1B1F27, 24, 2, 0xFF2C323D));
        TextView t = text(34, Color.WHITE, true);
        t.setText("📹  Camera nhà");
        card.addView(t);
        TextView s = text(20, MUTED, false);
        s.setText("Đăng nhập bằng tài khoản web PhoneNVR. Nên tạo riêng một tài khoản người xem cho TV.");
        s.setPadding(0, 10, 0, 24);
        card.addView(s);
        edServer = field("Địa chỉ PhoneNVR (VD: 192.168.0.10:8090)", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        edUser = field("Tên đăng nhập (quản trị: để trống)", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        edPass = field("Mật khẩu", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        edPass.setImeOptions(EditorInfo.IME_ACTION_DONE);
        edPass.setOnEditorActionListener((v, id, ev) -> { doLogin(); return true; });
        card.addView(label("Địa chỉ PhoneNVR")); card.addView(edServer);
        card.addView(label("Tên đăng nhập")); card.addView(edUser);
        card.addView(label("Mật khẩu")); card.addView(edPass);
        btnLogin = new Button(this);
        btnLogin.setText("Đăng nhập");
        btnLogin.setTextSize(20 * 0.75f * 1.3f);
        btnLogin.setAllCaps(false);
        btnLogin.setOnClickListener(v -> doLogin());
        LinearLayout.LayoutParams bl = new LinearLayout.LayoutParams(-1, -2);
        bl.topMargin = 24;
        card.addView(btnLogin, bl);
        loginErr = text(20, WARN, false);
        loginErr.setPadding(0, 16, 0, 0);
        card.addView(loginErr);
        FrameLayout.LayoutParams cl = new FrameLayout.LayoutParams(-2, -2, Gravity.CENTER);
        loginPane.addView(card, cl);
        card.setMinimumWidth(820);
        loginPane.setVisibility(View.GONE);
        root.addView(loginPane, new FrameLayout.LayoutParams(-1, -1));
    }

    TextView label(String s) {
        TextView t = text(18, 0xFFC9D1DD, false);
        t.setText(s); t.setPadding(4, 14, 0, 6);
        return t;
    }

    EditText field(String hintText, int type) {
        EditText e = new EditText(this);
        e.setHint(hintText); e.setInputType(type); e.setSingleLine(true);
        e.setTextColor(Color.WHITE); e.setHintTextColor(0xFF5C6370);
        e.setTextSize(22 * 0.75f * 1.3f);
        e.setImeOptions(EditorInfo.IME_ACTION_NEXT);
        e.setPadding(24, 16, 24, 16);
        e.setOnFocusChangeListener((v, f) -> v.setBackground(round(0xFF12151B, 12, f ? 4 : 2, f ? ACCENT : 0xFF2C323D)));
        e.setBackground(round(0xFF12151B, 12, 2, 0xFF2C323D));
        return e;
    }

    void showLogin(String why) {
        releaseAll(); focus = null; started = false; camSig = "";
        cams.clear(); groups.clear(); setTiles(new ArrayList<>(), true);
        bar.setVisibility(View.GONE); hint.setVisibility(View.GONE);
        edServer.setText(server);
        edUser.setText(prefs.getString("user", ""));
        edPass.setText("");
        loginErr.setText(why == null ? "" : why);
        loginPane.setVisibility(View.VISIBLE);
        (edServer.getText().length() > 0 ? edPass : edServer).requestFocus();
    }

    void doLogin() {
        final String srv = edServer.getText().toString().trim(), user = edUser.getText().toString().trim(),
                pw = edPass.getText().toString();
        if (srv.isEmpty() || pw.isEmpty()) { loginErr.setText("Nhập địa chỉ PhoneNVR và mật khẩu"); return; }
        server = srv; token = null;
        btnLogin.setEnabled(false); loginErr.setText("Đang đăng nhập…");
        net.execute(() -> {
            String err = null, tok = null;
            try {
                JSONObject j = new JSONObject(); j.put("username", user); j.put("password", pw);
                Resp r = http("POST", "/api/login", j.toString());
                if (r.code == 200 && r.cookie != null) tok = r.cookie;
                else err = errOf(r, "Đăng nhập không được (mã " + r.code + ")");
            } catch (Exception e) { err = "Không kết nối được " + srv + " – kiểm tra địa chỉ và mạng"; }
            final String e2 = err, t2 = tok;
            h.post(() -> {
                btnLogin.setEnabled(true);
                if (t2 == null) { loginErr.setText(e2); return; }
                prefs.edit().putString("server", srv).putString("user", user).apply();
                saveToken(t2);
                loginPane.setVisibility(View.GONE);
                edPass.setText("");
                showHint("Đang tải danh sách camera…", 0);
                refresh();
            });
        });
    }

    void logout(boolean tellServer) {
        final String tok = token;
        if (tellServer && tok != null) net.execute(() -> { try { http("POST", "/api/logout", "{}"); } catch (Exception ignored) { } });
        token = null;
        prefs.edit().remove("token").remove("token_at").remove("cams").apply();
    }

    // ---------- lưới ----------
    List<Cam> groupCams() {
        List<Cam> out = new ArrayList<>();
        String g = groups.isEmpty() ? ALL : groups.get(gi);
        for (Cam c : cams) if (ALL.equals(g) || c.groups.contains(g)) out.add(c);
        return out;
    }

    int viewsOf(Cam c) {   // số góc: cấu hình, hoặc tự đoán theo tỉ lệ hình (như web), nhớ lại
        if (c.views > 0) return c.views;
        return prefs.getInt("vdet_" + c.id, 1);
    }

    void startGroup() {
        focus = null;
        releaseAll();
        if (groups.isEmpty()) return;
        prefs.edit().putString("group", groups.get(gi)).apply();
        // ngân sách giải mã phần mềm tính theo khối lượng hình: mỗi góc ~640×360 = 1 phần (đo trên TV: 5–6 phần mượt, 8 quá tải)
        // Phần cứng (2 bộ) ưu tiên camera H.264 – phần cứng TV giải H.265 hỏng; phần mềm để dành cho H.265.
        // Vượt ngân sách: ô vẫn hiện, chờ lượt và xoay vòng (rotate), ô đang chọn/đang bật tiếng được ưu tiên.
        List<Cam> gc = groupCams();
        int hw = 0;
        for (Cam c : gc) {
            Stream s = new Stream(); s.cam = c; s.path = c.sub; s.audio = c.id.equals(soundCam);
            boolean h264 = "H264".equals(c.subCodec) || "hw".equals(prefs.getString("dec_" + c.id, "sw"));
            if (h264 && !"H265".equals(c.subCodec) && hw < maxHw) { s.mode = "hw"; hw++; }
            else { s.mode = "sw"; s.parked = true; }
            streams.add(s);
        }
        int sw = 0;
        for (Stream s : streams) {             // phần mềm: ô có tiếng trước, rồi theo thứ tự
            if (!s.parked) continue;
            int u = viewsOf(s.cam);
            if (s.audio && sw + u <= maxSw) { s.parked = false; sw += u; }
        }
        for (Stream s : streams) {
            if (!s.parked || !"sw".equals(s.mode) || s.audio) continue;
            int u = viewsOf(s.cam);
            if (sw + u <= maxSw) { s.parked = false; sw += u; }
        }
        long now = System.currentTimeMillis();
        for (Stream s : streams) { s.since = now; if (!s.parked) open(s); }
        renderChips();
        layoutGrid();
        showHint("OK xem lớn  ·  OK 2 lần: bật/tắt tiếng  ·  ↑ chọn nhóm  ·  Menu tuỳ chọn", 5000);
    }

    void layoutGrid() {
        List<Tile> ts = new ArrayList<>();
        for (Stream s : streams) {
            int n = viewsOf(s.cam);
            for (int k = 0; k < n; k++) {        // mỗi góc một ô riêng (cùng một luồng, cắt bằng GL)
                Tile t = new Tile(); t.s = s; t.cam = s.cam; t.sub = n > 1 ? "  ·  Góc " + (k + 1) : "";
                Quad q = new Quad(); q.s = s; q.k = k; q.n = n; t.q.add(q); ts.add(t);
            }
        }
        int N = Math.max(1, ts.size()), g = Math.round(H * 0.008f);
        float aw = W - 2 * g, ah = H - barH - g, bestW = 0, bestH = 0; int bc = 1;
        for (int c = 1; c <= N; c++) {
            int r = (N + c - 1) / c;
            float cw = (aw - (c - 1) * g) / c, ch = cw * 9 / 16;
            if (r * ch + (r - 1) * g > ah) { ch = (ah - (r - 1) * g) / r; cw = ch * 16 / 9; }
            if (cw * ch > bestW * bestH) { bestW = cw; bestH = ch; bc = c; }
        }
        int rows = (N + bc - 1) / bc;
        float top = barH + (ah - (rows * bestH + (rows - 1) * g)) / 2;
        for (int i = 0; i < ts.size(); i++) {
            int r = i / bc, c = i % bc, inRow = Math.min(bc, ts.size() - r * bc);
            float left = (W - (inRow * bestW + (inRow - 1) * g)) / 2;
            Tile t = ts.get(i);
            t.l = left + c * (bestW + g); t.t = top + r * (bestH + g); t.r = t.l + bestW; t.b = t.t + bestH;
            int m = t.q.size();
            if (m == 1) { Quad q = t.q.get(0); q.l = t.l; q.t = t.t; q.r = t.r; q.b = t.b; q.fit = false; }
            else for (int k = 0; k < m; k++) {   // m góc cạnh nhau, mỗi góc giữ tỉ lệ (fit) trong 1/m bề ngang
                Quad q = t.q.get(k); float w = (t.r - t.l) / m;
                q.l = t.l + k * w; q.r = q.l + w; q.t = t.t; q.b = t.b; q.fit = true;
            }
        }
        setTiles(ts, true);
        sel = Math.min(sel, Math.max(0, ts.size() - 1));
        bar.setVisibility(View.VISIBLE);
        updateSel();
    }

    // ---------- xem lớn ----------
    void openFocus(Cam c) {
        focus = c;
        bigView = prefs.getInt("big_" + c.id, 0);
        Stream keep = null;
        for (Stream s : new ArrayList<>(streams)) {
            if (s.cam == c && s.p != null && keep == null) keep = s; else release(s);
        }
        streams.clear();
        if (keep != null) streams.add(keep);
        boolean hdOk = c.main != null && !c.main.equals(c.sub) && !prefs.getBoolean("hdfail_" + c.id, false);
        if (!hdOk) {                       // chỉ có SD: phát SD có tiếng
            if (keep == null) { keep = sdStream(c); keep.audio = true; streams.add(keep); open(keep); }
            else if (!keep.audio) { keep.audio = true; reopen(keep, keep.mode); }
        } else {
            final Stream hd = new Stream(); hd.cam = c; hd.path = c.main; hd.mode = "hw"; hd.hd = true; hd.audio = true;
            final Stream sd = keep;
            if (sd != null && sd.audio) { sd.p.setVolume(0f); }   // tránh hai tiếng chồng nhau khi HD lên
            hd.onFirst = () -> {             // HD đã có hình: bỏ luồng SD
                if (focus != c) return;
                if (sd != null) { streams.remove(sd); release(sd); }
                layoutFocus();
            };
            streams.add(hd); open(hd);
        }
        bar.setVisibility(View.GONE);
        barSel = -1;
        layoutFocus();
        showHint("← → camera khác  ·  " + (viewsOf(c) == 3 ? "↑ ↓ đổi góc lớn  ·  " : "") + "OK 2 lần: tắt/bật tiếng  ·  Back về lưới", 4000);
    }

    void layoutFocus() {
        if (focus == null) return;
        Stream s = null;   // ưu tiên luồng HD đã có hình
        for (Stream x : streams) if (x.hd && x.firstFrame) s = x;
        if (s == null) for (Stream x : streams) if (!x.hd) s = x;
        if (s == null && !streams.isEmpty()) s = streams.get(0);
        if (s == null) { setTiles(new ArrayList<>(), false); return; }
        int n = viewsOf(focus); float g = Math.round(H * 0.008f);
        float ca = s.vw > 0 ? s.vw / (s.vh / (float) n) : 16 / 9f;     // tỉ lệ một góc
        List<Tile> ts = new ArrayList<>();
        if (n == 1) ts.add(tile(s, 0, 1, 0, 0, W, H));
        else if (n == 2) {                       // 2 góc cạnh nhau, căn giữa theo chiều dọc
            float cw = (W - g) / 2f, ch = Math.min(H, cw / ca), t0 = (H - ch) / 2;
            ts.add(tile(s, 0, 2, 0, t0, cw, t0 + ch)); ts.add(tile(s, 1, 2, cw + g, t0, W, t0 + ch));
        } else {                                 // 3 góc: góc lớn bên trái (2/3), 2 góc nhỏ xếp dọc bên phải
            int big = bigView % n;
            float bw = (W - g) * 2 / 3f, sw0 = W - g - bw, bh = bw / ca, sh0 = (bh - g) / 2;
            if (bh > H) { bh = H; bw = bh * ca; sh0 = (bh - g) / 2; sw0 = sh0 * ca; }
            float l0 = (W - (bw + g + sw0)) / 2, t0 = (H - bh) / 2;
            ts.add(tile(s, big, n, l0, t0, l0 + bw, t0 + bh));
            int j = 0;
            for (int k = 0; k < n; k++) if (k != big) {
                float tt = t0 + j * (sh0 + g);
                ts.add(tile(s, k, n, l0 + bw + g, tt, l0 + bw + g + sw0, tt + sh0)); j++;
            }
        }
        setTiles(ts, false);
    }

    Stream sdStream(Cam c) {
        Stream s = new Stream(); s.cam = c; s.path = c.sub;
        s.mode = "hw".equals(prefs.getString("dec_" + c.id, "sw")) ? "hw" : "sw";
        return s;
    }

    // HD không giải mã được (vd. 1920×3240 vượt khả năng chip TV): nhớ, quay về SD, không thử lại liên tục
    void hdFailed(Stream hd) {
        Cam c = hd.cam;
        prefs.edit().putBoolean("hdfail_" + c.id, true).apply();
        streams.remove(hd); release(hd);
        if (focus != c) return;
        Stream sd = null;
        for (Stream x : streams) if (!x.hd) sd = x;
        if (sd == null) { sd = sdStream(c); sd.audio = true; streams.add(sd); open(sd); }
        else if (!sd.audio) { sd.audio = true; reopen(sd, sd.mode); }
        layoutFocus();
        showHint("Camera này chỉ xem được SD trên TV (hình HD quá lớn cho chip TV)", 5000);
    }

    Tile tile(Stream s, int k, int n, float l, float t, float r, float b) {
        Tile x = new Tile(); x.s = s; x.cam = s.cam; x.l = l; x.t = t; x.r = r; x.b = b;
        x.sub = n > 1 ? "  ·  Góc " + (k + 1) : "";
        Quad q = new Quad(); q.s = s; q.k = k; q.n = n; q.l = l; q.t = t; q.r = r; q.b = b; q.fit = true;
        x.q.add(q);
        return x;
    }

    void closeFocus() {
        Cam c = focus; focus = null;
        releaseAll();
        startGroup();
        for (int i = 0; i < tiles.size(); i++) if (tiles.get(i).cam == c) { sel = i; break; }
        updateSel();
    }

    // ---------- âm thanh ----------
    // Xem lớn: có tiếng sẵn; OK 2 lần tắt/bật (nhớ lựa chọn). Chỉ đổi âm lượng, không mở lại luồng.
    void toggleFocusMute() {
        focusMuted = !focusMuted;
        prefs.edit().putBoolean("fmute", focusMuted).apply();
        boolean hdUp = false;                     // HD đã lên hình thì SD (sắp bỏ) giữ im lặng
        for (Stream s : streams) if (s.hd && s.firstFrame) hdUp = true;
        for (Stream s : streams) if (s.audio && s.p != null) s.p.setVolume(focusMuted || (hdUp && !s.hd) ? 0f : 1f);
        refreshTiles();
        showHint(focusMuted ? "🔇 Đã tắt tiếng" : "🔊 Đã bật tiếng (camera không có micro thì không có tiếng)", 2500);
    }

    // Lưới: một camera có tiếng một lúc
    void toggleSound() {
        if (focus != null || sel >= tiles.size()) return;
        Cam c = tiles.get(sel).cam;
        String prev = soundCam;
        soundCam = c.id.equals(prev) ? null : c.id;
        for (Stream s : new ArrayList<>(streams)) {
            boolean want = s.cam.id.equals(soundCam);
            if (s.audio != want) { s.audio = want; if (s.p != null) reopen(s, s.mode); }
        }
        refreshTiles();
        showHint(soundCam == null ? "Đã tắt tiếng" : "🔊 Tiếng: " + c.name + " (camera không có micro thì không có tiếng)", 3000);
    }

    // ---------- lớp chữ trên các ô ----------
    void setTiles(List<Tile> ts, boolean grid) {
        over.removeAllViews();
        List<Quad> qs = new ArrayList<>();
        for (Tile t : ts) {
            qs.addAll(t.q);
            FrameLayout box = new FrameLayout(this);
            FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(Math.round(t.r - t.l), Math.round(t.b - t.t));
            lp.leftMargin = Math.round(t.l); lp.topMargin = Math.round(t.t);
            over.addView(box, lp);
            t.box = box;
            float fs = grid ? Math.max(14, Math.min(22, (t.b - t.t) / 16f)) : 22;
            t.label = text(fs, Color.WHITE, true);
            t.label.setShadowLayer(6, 0, 1, Color.BLACK);
            t.label.setPadding(16, Math.round(fs * 1.6f), 16, 10);
            t.label.setBackground(new GradientDrawable(GradientDrawable.Orientation.BOTTOM_TOP, new int[]{0xB0000000, 0x00000000}));
            box.addView(t.label, new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM | Gravity.START));
            t.msg = text(fs, 0xFFD5DAE3, false);
            t.msg.setGravity(Gravity.CENTER);
            box.addView(t.msg, new FrameLayout.LayoutParams(-1, -2, Gravity.CENTER));
            t.info = text(13, 0xFFFFE08A, false);
            t.info.setShadowLayer(4, 0, 1, Color.BLACK);
            t.info.setPadding(12, 6, 12, 6);
            box.addView(t.info, new FrameLayout.LayoutParams(-2, -2, Gravity.TOP | Gravity.END));
        }
        tiles = ts;
        draw = qs;
        refreshTiles();
        gl.requestRender();
    }

    void refreshTiles() {
        for (Tile t : tiles) {
            Stream s = t.s;
            t.label.setText(t.cam.name + t.sub + (focus == null ? "" : s.hd ? "   HD" : "   SD") + (s.audio && s.p != null ? (focus != null && focusMuted ? "   🔇" : "   🔊") : ""));
            if (s.parked && s.hasFrame) t.label.append("   ⏸ " + new SimpleDateFormat("HH:mm:ss", Locale.US).format(new Date(s.since)));
            String m = s.parked && !s.hasFrame ? "Đang chờ lượt phát…\n(TV chỉ giải mã được " + maxSw + " góc H.265 cùng lúc)"
                    : s.mode == null && !s.hd ? "Tạm dừng\nTV không phát nổi thêm · chọn nhóm ít camera hơn"
                    : s.err.length() > 0 && !s.hasFrame ? "Mất kết nối · đang thử lại…"
                    : !s.hasFrame ? "Đang kết nối…" : "";
            t.msg.setText(m);
            t.msg.setVisibility(m.isEmpty() ? View.GONE : View.VISIBLE);
            t.info.setVisibility(debug ? View.VISIBLE : View.GONE);
            if (debug) t.info.setText(String.format(Locale.US, "%s%s %s %.0f fps %s",
                    s.hd ? "HD " : "SD ", s.mode == null ? "-" : s.mode, s.vw + "×" + s.vh, s.fps, s.err));
        }
        updateSel();
    }

    void updateSel() {
        for (int i = 0; i < tiles.size(); i++) {
            Tile t = tiles.get(i);
            boolean on = focus == null && barSel < 0 && i == sel;
            GradientDrawable d = new GradientDrawable();
            d.setColor(t.s.hasFrame ? 0 : CARD);
            d.setStroke(on ? 5 : 0, ACCENT);
            t.box.setBackground(d);
        }
    }

    // ---------- thanh trên: tên + nhóm + giờ ----------
    void buildBar() {
        bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(32, 0, 32, 0);
        TextView title = text(26, Color.WHITE, true);
        title.setText("📹  Camera nhà");
        bar.addView(title);
        chips = new LinearLayout(this);
        chips.setPadding(40, 0, 0, 0);
        bar.addView(chips, new LinearLayout.LayoutParams(0, -2, 1f));
        netMsg = text(20, WARN, true);
        netMsg.setText("⚠ Mất liên lạc PhoneNVR   ");
        netMsg.setVisibility(View.GONE);
        bar.addView(netMsg);
        clock = text(26, Color.WHITE, true);
        bar.addView(clock);
        root.addView(bar, new FrameLayout.LayoutParams(-1, 80, Gravity.TOP));
    }

    void renderChips() {
        chips.removeAllViews();
        for (int i = 0; i <= groups.size(); i++) {
            boolean opt = i == groups.size(), cur = !opt && i == gi;
            TextView c = text(20, cur ? 0xFF0B0D12 : 0xFFC9D1DD, cur);
            if (opt) c.setText("⚙  Tuỳ chọn");
            else {
                int n = 0; String g = groups.get(i);
                for (Cam x : cams) if (ALL.equals(g) || x.groups.contains(g)) n++;
                c.setText(g + "  " + n);
            }
            c.setPadding(26, 8, 26, 8);
            c.setBackground(round(cur ? 0xFFE8ECF2 : 0xFF1C212B, 999, barSel == i ? 4 : 0, ACCENT));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, -2);
            lp.rightMargin = 14;
            if (opt) lp.leftMargin = 26;
            chips.addView(c, lp);
        }
    }

    void showOptions() {
        List<String> items = new ArrayList<>();
        final List<Runnable> acts = new ArrayList<>();
        if (focus == null && sel < tiles.size()) {
            Cam c = tiles.get(sel).cam;
            items.add(c.id.equals(soundCam) ? "🔇  Tắt tiếng " + c.name : "🔊  Bật tiếng " + c.name);
            acts.add(this::toggleSound);
        }
        items.add("🔄  Tải lại danh sách camera"); acts.add(() -> { camSig = ""; refresh(); });
        items.add(debug ? "Ẩn thông số kỹ thuật" : "Hiện thông số kỹ thuật"); acts.add(() -> { debug = !debug; refreshTiles(); });
        items.add("Đăng xuất (" + (prefs.getString("user", "").isEmpty() ? "quản trị" : prefs.getString("user", "")) + " @ " + server + ")");
        acts.add(() -> { logout(true); showLogin(null); });
        new AlertDialog.Builder(this)
                .setTitle("Tuỳ chọn")
                .setItems(items.toArray(new String[0]), (d, w) -> acts.get(w).run())
                .setNegativeButton("Đóng", null)
                .show();
    }

    // ---------- phím ----------
    @Override
    public boolean onKeyDown(int k, KeyEvent e) {
        if (loginPane.getVisibility() == View.VISIBLE) return super.onKeyDown(k, e);
        if (k == KeyEvent.KEYCODE_MENU || k == KeyEvent.KEYCODE_SETTINGS) { showOptions(); return true; }
        if (k == KeyEvent.KEYCODE_BACK && tiles.isEmpty() && focus == null) { backToExit(); return true; }
        if (tiles.isEmpty() && focus == null && barSel < 0) return k == KeyEvent.KEYCODE_DPAD_UP ? enterBar() : true;
        switch (k) {
            case KeyEvent.KEYCODE_CHANNEL_UP: if (focus == null) switchGroup(1); return true;
            case KeyEvent.KEYCODE_CHANNEL_DOWN: if (focus == null) switchGroup(-1); return true;
            case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE: case KeyEvent.KEYCODE_MEDIA_PLAY: case KeyEvent.KEYCODE_MEDIA_PAUSE:
                if (focus == null && barSel < 0) toggleSound(); return true;
        }
        if (focus != null) {
            List<Cam> gc = groupCams(); int i = gc.indexOf(focus);
            switch (k) {
                case KeyEvent.KEYCODE_DPAD_LEFT: case KeyEvent.KEYCODE_DPAD_RIGHT:
                    if (gc.size() > 1) { Cam nx = gc.get((i + (k == KeyEvent.KEYCODE_DPAD_RIGHT ? 1 : gc.size() - 1)) % gc.size());
                        releaseAll(); focus = null; openFocus(nx); }
                    return true;
                case KeyEvent.KEYCODE_DPAD_UP: case KeyEvent.KEYCODE_DPAD_DOWN:
                    if (viewsOf(focus) == 3) { bigView = (bigView + (k == KeyEvent.KEYCODE_DPAD_DOWN ? 1 : 2)) % 3;
                        prefs.edit().putInt("big_" + focus.id, bigView).apply(); layoutFocus(); }
                    return true;
                case KeyEvent.KEYCODE_DPAD_CENTER: case KeyEvent.KEYCODE_ENTER: {
                    if (e.getRepeatCount() > 0) return true;
                    long now = System.currentTimeMillis();
                    if (now - lastOk < DOUBLE_MS) { lastOk = 0; toggleFocusMute(); } else lastOk = now;
                    return true;
                }
                case KeyEvent.KEYCODE_BACK: closeFocus(); return true;
            }
            return true;
        }
        if (barSel >= 0) {
            switch (k) {
                case KeyEvent.KEYCODE_DPAD_LEFT:
                    if (barSel == groups.size()) { barSel = gi; renderChips(); } else switchGroup(-1);
                    return true;
                case KeyEvent.KEYCODE_DPAD_RIGHT:
                    if (barSel == groups.size() - 1 || groups.size() < 2) { barSel = groups.size(); renderChips(); } else if (barSel < groups.size()) switchGroup(1);
                    return true;
                case KeyEvent.KEYCODE_DPAD_CENTER: case KeyEvent.KEYCODE_ENTER:
                    if (barSel == groups.size()) { showOptions(); return true; }
                    // rơi xuống: về lưới
                case KeyEvent.KEYCODE_DPAD_DOWN: case KeyEvent.KEYCODE_BACK:
                    barSel = -1; renderChips(); updateSel(); return true;
            }
            return true;
        }
        int cols = gridCols();
        switch (k) {
            case KeyEvent.KEYCODE_DPAD_LEFT: if (sel > 0) sel--; updateSel(); return true;
            case KeyEvent.KEYCODE_DPAD_RIGHT: if (sel < tiles.size() - 1) sel++; updateSel(); return true;
            case KeyEvent.KEYCODE_DPAD_UP:
                if (sel - cols >= 0) { sel -= cols; updateSel(); return true; }
                return enterBar();
            case KeyEvent.KEYCODE_DPAD_DOWN: if (sel + cols < tiles.size()) sel += cols; else sel = tiles.size() - 1; updateSel(); return true;
            case KeyEvent.KEYCODE_DPAD_CENTER: case KeyEvent.KEYCODE_ENTER: {
                if (e.getRepeatCount() > 0 || sel >= tiles.size()) return true;
                if (pendingOk != null) {                  // lần 2: bật/tắt tiếng, không xem lớn
                    h.removeCallbacks(pendingOk); pendingOk = null;
                    toggleSound();
                    return true;
                }
                final Cam c = tiles.get(sel).cam;
                pendingOk = () -> { pendingOk = null; if (focus == null && barSel < 0 && cams.contains(c)) openFocus(c); };
                h.postDelayed(pendingOk, DOUBLE_MS);
                return true;
            }
            case KeyEvent.KEYCODE_BACK: backToExit(); return true;
        }
        return super.onKeyDown(k, e);
    }

    boolean enterBar() {
        barSel = groups.isEmpty() ? 0 : gi; renderChips(); updateSel();
        showHint("← → đổi nhóm  ·  ⚙ Tuỳ chọn ở cuối  ·  ↓ về lưới", 3000);
        return true;
    }

    void backToExit() {
        long now = System.currentTimeMillis();
        if (now - lastBack < 2500) { finish(); return; }
        lastBack = now; showHint("Bấm Back lần nữa để thoát", 2500);
    }

    int gridCols() {
        if (tiles.size() < 2) return 1;
        float t0 = tiles.get(0).t; int c = 0;
        for (Tile t : tiles) if (Math.abs(t.t - t0) < 1) c++;
        return Math.max(1, c);
    }

    void switchGroup(int d) {
        if (groups.size() < 2) return;
        gi = (gi + d + groups.size()) % groups.size();
        sel = 0;
        if (barSel >= 0) barSel = gi;
        startGroup();
    }

    // ---------- phát ----------
    static MediaCodecSelector selector(final String mode) {
        return (mime, secure, tunneling) -> {
            List<MediaCodecInfo> all = MediaCodecUtil.getDecoderInfos(mime, secure, tunneling);
            if (!mime.startsWith("video/")) return all;            // âm thanh: bộ nào cũng được
            List<MediaCodecInfo> out = new ArrayList<>();
            for (MediaCodecInfo i : all) {
                boolean sw = i.softwareOnly || i.name.startsWith("c2.android.") || i.name.startsWith("OMX.google.");
                if ("sw".equals(mode) == sw) out.add(i);
            }
            return out;
        };
    }

    void open(final Stream s) {
        s.released = false;
        DefaultRenderersFactory rf = new DefaultRenderersFactory(this)
                .setMediaCodecSelector(selector(s.mode)).setEnableDecoderFallback(true);
        DefaultLoadControl lc = new DefaultLoadControl.Builder().setBufferDurationsMs(500, 2000, 250, 500).build();
        s.p = new ExoPlayer.Builder(this, rf).setLoadControl(lc).build();
        s.p.setTrackSelectionParameters(s.p.getTrackSelectionParameters().buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_AUDIO, !s.audio).build());   // không tiếng thì khỏi giải mã tiếng
        s.p.setVolume(s.audio && !(focus != null && focusMuted) ? 1f : 0f);
        s.p.addAnalyticsListener(new AnalyticsListener() {
            @Override public void onVideoDecoderInitialized(EventTime et, String name, long ts, long dur) {
                s.decoder = name; Log.i(TAG, "DECODER " + s.path + " " + name);
            }
            @Override public void onVideoInputFormatChanged(EventTime et, Format f, DecoderReuseEvaluation r) {
                s.mime = f.sampleMimeType == null ? "" : f.sampleMimeType;
                // phần cứng TV giải H.265 không ổn định (hình xanh/đứng với camera mất gói, GOP dài): ở lưới chỉ dùng cho H.264
                if ("hw".equals(s.mode) && !s.hd && focus == null && MimeTypes.VIDEO_H265.equals(s.mime)) h.post(() -> hevcOnHw(s));
            }
        });
        s.p.addListener(new Player.Listener() {
            @Override public void onVideoSizeChanged(VideoSize v) {
                if (v.width == 0) return;
                boolean first = s.vw == 0;
                s.vw = v.width; s.vh = v.height;
                if (first && focus != null && focus == s.cam) layoutFocus();
                if (s.cam.views == 0 && !s.hd) {          // tự đoán số góc như web: round(h/w*16/9)
                    int n = Math.max(1, Math.min(3, Math.round(v.height / (float) v.width * 16 / 9)));
                    if (n != prefs.getInt("vdet_" + s.cam.id, 1)) {
                        prefs.edit().putInt("vdet_" + s.cam.id, n).apply();
                        if (focus == null) layoutGrid(); else layoutFocus();
                    }
                }
            }
            @Override public void onRenderedFirstFrame() {
                s.firstFrame = true; s.err = "";
                if (s.onFirst != null) { Runnable r = s.onFirst; s.onFirst = null; r.run(); }
            }
            @Override public void onPlayerError(PlaybackException e) {
                s.err = e.getErrorCodeName().replace("ERROR_CODE_", "");
                Log.w(TAG, "ERROR " + s.path + " " + s.mode + " " + e.getErrorCodeName());
                boolean dec = e.errorCode == PlaybackException.ERROR_CODE_DECODING_FAILED
                        || e.errorCode == PlaybackException.ERROR_CODE_DECODER_INIT_FAILED;
                if (dec && s.hd) { hdFailed(s); return; }
                if (dec && "sw".equals(s.mode) && !s.hd && hwFree() && !MimeTypes.VIDEO_H265.equals(s.mime)) {   // phần mềm không giải được: nhớ, chuyển phần cứng
                    prefs.edit().putString("dec_" + s.cam.id, "hw").apply();
                    reopen(s, "hw");
                    return;
                }
                // mất kết nối/bị từ chối: thử lại; nếu phiên đã bị thu hồi, lần hỏi /api/status kế tiếp sẽ đưa về màn đăng nhập
                h.postDelayed(() -> { if (!s.released && s.p != null) { s.p.prepare(); s.p.play(); } }, 3000);
            }
        });
        s.p.setMediaSource(new RtspMediaSource.Factory().setForceUseRtpTcp(true).setTimeoutMs(8000)
                .createMediaSource(MediaItem.fromUri(Uri.parse(rtspBase() + s.path))));
        s.p.setPlayWhenReady(true);
        s.p.prepare();
        final ExoPlayer p = s.p;
        if (s.surf != null) { p.setVideoSurface(s.surf); return; }   // tiếp tục sau khi chờ lượt: giữ texture (còn khung cũ)
        gl.queueEvent(() -> {                  // texture + SurfaceTexture tạo trên luồng GL
            if (s.released || s.p != p) return;     // đã mở lại/đóng trước khi tới lượt
            int[] t = new int[1];
            GLES20.glGenTextures(1, t, 0);
            s.tex = t[0];
            GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, s.tex);
            GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_LINEAR);
            GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_MAG_FILTER, GLES20.GL_LINEAR);
            GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE);
            GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE);
            final SurfaceTexture st = new SurfaceTexture(s.tex);
            st.setOnFrameAvailableListener(x -> { s.avail.set(true); gl.requestRender(); });
            final Surface sf = new Surface(st);
            s.st = st; s.surf = sf;
            h.post(() -> { if (!s.released && s.p == p && p != null) p.setVideoSurface(sf); });
        });
    }

    // ---------- xoay vòng khi lưới vượt sức giải mã của TV ----------
    static final long ROT_MS = 20_000, MIN_LIVE_MS = 6_000;

    void park(Stream s) {              // dừng giải mã nhưng giữ texture: ô vẫn hiện khung hình cuối
        if (s.p != null) { s.p.release(); s.p = null; }
        s.parked = true; s.since = System.currentTimeMillis(); s.fps = 0; s.speed = 1f; s.stuck = 0;
    }

    Stream selStream() { return focus == null && sel < tiles.size() ? tiles.get(sel).s : null; }

    final Runnable rotate = new Runnable() {
        @Override public void run() {
            h.postDelayed(this, 1000);
            if (focus != null || streams.isEmpty()) return;
            long now = System.currentTimeMillis();
            Stream pick = null, selS = selStream();
            boolean urgent = false;
            for (Stream x : streams) {
                if (!x.parked || x.released) continue;
                if (x == selS || x.audio) { pick = x; urgent = true; break; }      // ô đang chọn / có tiếng: phát ngay
                if (pick == null || x.since < pick.since) pick = x;             // chờ lâu nhất
            }
            if (pick == null) return;
            int need = viewsOf(pick.cam);
            List<Stream> live = new ArrayList<>();
            for (Stream x : streams)
                if ("sw".equals(x.mode) && !x.parked && x.p != null && !x.hd && x != selS && !x.audio
                        && now - x.since >= (urgent ? MIN_LIVE_MS : ROT_MS)) live.add(x);
            Collections.sort(live, (a, b) -> Long.compare(a.since, b.since));
            int free = maxSw - swUsed(), i = 0;
            List<Stream> out = new ArrayList<>();
            while (free < need && i < live.size()) { out.add(live.get(i)); free += viewsOf(live.get(i).cam); i++; }
            if (free < need) return;                                         // chưa đến lượt
            for (Stream x : out) { Log.i(TAG, "ROT park " + x.path); park(x); }
            Log.i(TAG, "ROT play " + pick.path);
            pick.parked = false; pick.since = now; pick.err = "";
            open(pick);
            refreshTiles();
        }
    };

    int swUsed() {
        int n = 0;
        for (Stream x : streams) if ("sw".equals(x.mode) && x.p != null && !x.hd) n += viewsOf(x.cam);
        return n;
    }

    void hevcOnHw(Stream s) {
        if (s.released || !"hw".equals(s.mode) || focus != null) return;
        int u = viewsOf(s.cam);
        if (swUsed() + u <= maxSw) { Log.i(TAG, "HEVC-HW->SW " + s.path); reopen(s, "sw"); return; }
        Log.i(TAG, "HEVC-HW->PARK " + s.path);
        s.mode = "sw"; park(s);
        refreshTiles();
    }

    boolean hwFree() {
        int n = 0;
        for (Stream x : streams) if ("hw".equals(x.mode) && x.p != null) n++;
        return n < maxHw;
    }

    void reopen(Stream s, String mode) {
        if (s.p != null) { s.p.release(); s.p = null; }
        final SurfaceTexture st = s.st; final Surface sf = s.surf; final int tex = s.tex;
        s.st = null; s.surf = null; s.tex = 0; s.hasFrame = false; s.firstFrame = false;
        gl.queueEvent(() -> freeGl(st, sf, tex));
        s.mode = mode; s.err = "";
        open(s);
    }

    void release(Stream s) {
        s.released = true;
        if (s.p != null) { s.p.release(); s.p = null; }
        final SurfaceTexture st = s.st; final Surface sf = s.surf; final int tex = s.tex;
        s.st = null; s.surf = null; s.tex = 0;
        gl.queueEvent(() -> freeGl(st, sf, tex));
    }

    static void freeGl(SurfaceTexture st, Surface sf, int tex) {
        if (sf != null) sf.release();
        if (st != null) st.release();
        if (tex != 0) GLES20.glDeleteTextures(1, new int[]{tex}, 0);
    }

    void releaseAll() {
        draw = Collections.emptyList();
        for (Stream s : streams) release(s);
        streams.clear();
    }

    // ---------- định kỳ ----------
    final Runnable tick = new Runnable() {
        @Override public void run() {
            clock.setText(new SimpleDateFormat("HH:mm", Locale.US).format(new Date()));
            boolean ch = false;
            for (Tile t : tiles) if (t.s.hasFrame && t.msg.getVisibility() == View.VISIBLE) ch = true;
            if (ch) refreshTiles();
            h.postDelayed(this, 1000);
        }
    };

    final Runnable stats = new Runnable() {
        @Override public void run() {
            for (Stream s : streams) {
                if (s.p == null) continue;
                DecoderCounters dc = s.p.getVideoDecoderCounters();
                long rend = 0;
                if (dc != null) { dc.ensureUpdated(); rend = dc.renderedOutputBufferCount; }
                s.fps = rend >= s.lastRend ? (rend - s.lastRend) / 5f : 0; s.lastRend = rend;
                long buf = s.p.getTotalBufferedDuration();
                s.stuck = s.fps == 0 && buf > 2000 ? s.stuck + 1 : 0;
                if (s.stuck >= 2) {            // 10 giây không ra khung mà đệm vẫn dồn: bộ giải mã kẹt
                    s.stuck = 0;
                    boolean toHw = "sw".equals(s.mode) && !s.hd && hwFree() && !MimeTypes.VIDEO_H265.equals(s.mime);
                    Log.w(TAG, "STUCK " + s.path + " " + s.mode + (toHw ? " -> hw" : " -> mở lại"));
                    if (toHw) prefs.edit().putString("dec_" + s.cam.id, "hw").apply();
                    final Stream x = s; final String m = toHw ? "hw" : s.mode;
                    h.post(() -> { if (!x.released && !x.parked && x.mode != null) reopen(x, m); });
                    continue;
                }
                if (debug) Log.i(TAG, String.format(Locale.US, "STAT %s %s %s fps=%.1f buf=%d x%.2f %s",
                        s.path, s.mode, s.decoder, s.fps, buf, s.speed, s.err));
            }
            refreshTiles();
            h.postDelayed(this, 5000);
        }
    };

    // xem trực tiếp: đệm dồn lại thì phát nhanh hơn chút để đuổi kịp
    final Runnable catchUp = new Runnable() {
        @Override public void run() {
            for (Stream s : streams) {
                if (s.p == null || s.p.getPlaybackState() != Player.STATE_READY) continue;
                long buf = s.p.getTotalBufferedDuration();
                float want = buf > 3000 ? 1.5f : buf > 1000 ? 1.2f : buf < 400 ? 1f : s.speed;
                if (want != s.speed) { s.speed = want; s.p.setPlaybackSpeed(want); }
            }
            h.postDelayed(this, 500);
        }
    };

    void showHint(String s, long ms) {
        hint.setText(s); hint.setVisibility(View.VISIBLE);
        h.removeCallbacks(hideHint);
        if (ms > 0) h.postDelayed(hideHint, ms);
    }
    final Runnable hideHint = () -> hint.setVisibility(View.GONE);

    TextView text(float sp, int color, boolean bold) {
        TextView t = new TextView(this);
        t.setTextSize(sp * 0.75f);
        t.setTextColor(color);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    static GradientDrawable round(int color, float r, int stroke, int sc) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color); d.setCornerRadius(r);
        if (stroke > 0) d.setStroke(stroke, sc);
        return d;
    }

    @Override protected void onResume() { super.onResume(); gl.onResume(); }
    @Override protected void onPause() { gl.onPause(); super.onPause(); }

    @Override
    protected void onStop() {          // ra màn hình chính TV: dừng hết cho nhẹ máy và mạng
        super.onStop();
        if (pendingOk != null) { h.removeCallbacks(pendingOk); pendingOk = null; }
        if (!isFinishing()) { focus = null; releaseAll(); tiles = new ArrayList<>(); over.removeAllViews(); }
    }

    @Override
    protected void onRestart() {
        super.onRestart();
        if (token == null) return;
        if (!cams.isEmpty()) startGroup();
        refresh();
    }

    @Override
    protected void onDestroy() {
        h.removeCallbacksAndMessages(null);
        for (Stream s : streams) if (s.p != null) s.p.release();
        net.shutdownNow();
        super.onDestroy();
    }

    // ---------- OpenGL: vẽ từng mảnh, cắt đúng góc, giữ tỉ lệ ----------
    class Rend implements GLSurfaceView.Renderer {
        int prog, aPos, aTex, uTexM;
        final FloatBuffer pos = fb(8), uv = fb(8);
        int sw, shh;

        FloatBuffer fb(int n) { return ByteBuffer.allocateDirect(n * 4).order(ByteOrder.nativeOrder()).asFloatBuffer(); }

        @Override public void onSurfaceCreated(GL10 g, EGLConfig c) {
            String vs = "attribute vec2 aPos; attribute vec2 aTex; uniform mat4 uTexM; varying vec2 vTex;"
                    + "void main(){ gl_Position=vec4(aPos,0.0,1.0); vTex=(uTexM*vec4(aTex,0.0,1.0)).xy; }";
            String fs = "#extension GL_OES_EGL_image_external : require\n"
                    + "precision mediump float; varying vec2 vTex; uniform samplerExternalOES uTex;"
                    + "void main(){ gl_FragColor=texture2D(uTex,vTex); }";
            prog = GLES20.glCreateProgram();
            GLES20.glAttachShader(prog, sh(GLES20.GL_VERTEX_SHADER, vs));
            GLES20.glAttachShader(prog, sh(GLES20.GL_FRAGMENT_SHADER, fs));
            GLES20.glLinkProgram(prog);
            aPos = GLES20.glGetAttribLocation(prog, "aPos");
            aTex = GLES20.glGetAttribLocation(prog, "aTex");
            uTexM = GLES20.glGetUniformLocation(prog, "uTexM");
        }

        int sh(int type, String src) {
            int s = GLES20.glCreateShader(type);
            GLES20.glShaderSource(s, src); GLES20.glCompileShader(s);
            return s;
        }

        @Override public void onSurfaceChanged(GL10 g, int w, int hh) { sw = w; shh = hh; GLES20.glViewport(0, 0, w, hh); }

        @Override public void onDrawFrame(GL10 g) {
            float r = ((BG >> 16) & 255) / 255f, gg = ((BG >> 8) & 255) / 255f, b = (BG & 255) / 255f;
            GLES20.glClearColor(r, gg, b, 1f);
            GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT);
            List<Quad> qs = draw;
            for (Quad q : qs) {
                Stream s = q.s; SurfaceTexture st = s.st;
                if (st != null && !s.released && s.avail.getAndSet(false)) {
                    try { st.updateTexImage(); st.getTransformMatrix(s.tm); s.hasFrame = true; } catch (Exception e) { /* đã giải phóng */ }
                }
            }
            GLES20.glUseProgram(prog);
            for (Quad q : qs) {
                Stream s = q.s;
                if (!s.hasFrame || s.released || s.st == null || s.vw == 0) continue;
                quad(q, s);
            }
        }

        void quad(Quad t, Stream s) {
            float vw = s.vw, vh = s.vh / (float) t.n;              // một góc của hình
            float y0 = t.k * vh, x0 = 0, cw = vw, chh = vh;           // vùng hình (gốc trên trái)
            float dl = t.l, dt = t.t, dr = t.r, db = t.b, dw = dr - dl, dh = db - dt;
            float ca = cw / chh, da = dw / dh, ratio = ca / da;
            boolean cover = !t.fit && Math.abs(Math.log(ratio)) < Math.log(1.25);   // tỉ lệ gần nhau: lấp đầy, lệch nhiều: giữ nguyên + viền
            if (cover) {
                if (ratio > 1) { float v = chh * da; x0 += (cw - v) / 2; cw = v; }
                else { float v = cw / da; y0 += (chh - v) / 2; chh = v; }
            } else {
                if (ratio > 1) { float v = dw / ca; dt += (dh - v) / 2; db = dt + v; }
                else { float v = dh * ca; dl += (dw - v) / 2; dr = dl + v; }
            }
            float u0 = x0 / s.vw, u1 = (x0 + cw) / s.vw;
            float vb = 1 - (y0 + chh) / s.vh, vt = 1 - y0 / s.vh;     // toạ độ texture gốc dưới trái
            float L = dl / sw * 2 - 1, R = dr / sw * 2 - 1, T = 1 - dt / shh * 2, B = 1 - db / shh * 2;
            pos.clear(); pos.put(new float[]{L, B, R, B, L, T, R, T}).position(0);
            uv.clear(); uv.put(new float[]{u0, vb, u1, vb, u0, vt, u1, vt}).position(0);
            GLES20.glActiveTexture(GLES20.GL_TEXTURE0);
            GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, s.tex);
            GLES20.glUniformMatrix4fv(uTexM, 1, false, s.tm, 0);
            GLES20.glEnableVertexAttribArray(aPos);
            GLES20.glVertexAttribPointer(aPos, 2, GLES20.GL_FLOAT, false, 0, pos);
            GLES20.glEnableVertexAttribArray(aTex);
            GLES20.glVertexAttribPointer(aTex, 2, GLES20.GL_FLOAT, false, 0, uv);
            GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4);
        }
    }
}
