// Tối ưu phát H.265: HLS qua luồng tiếng AAC (<id>_aac) + quay về luồng gốc khi lỗi; nhận được dữ liệu mà không giải mã được
// (màn đen trên Edge) -> báo cách sửa; mạng yếu khi xem HD -> tự hạ SD. Chạy trên server giả (mock/server.py).
// node tests/ui_stream.js
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:'+(process.env.MOCK_PORT||8765)+'/';
let fails = 0; const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const log = async () => (await (await fetch(BASE + '_log')).json());
// Chromium headless ARM không có HEVC: giả như máy giải mã được hvc1 qua MSE nhưng WebRTC không có H.265 (như Edge)
const HEVC_MSE = () => { const o = MediaSource.isTypeSupported.bind(MediaSource); MediaSource.isTypeSupported = t => /hvc1|hev1/.test(t) ? true : o(t); localStorage.maxlive = '9'; };

async function page(b, init) {
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.addInitScript(HEVC_MSE); if (init) await ctx.addInitScript(init);
  const pg = await ctx.newPage(); const errs = []; pg.on('pageerror', e => errs.push(String(e)));
  return { ctx, pg, errs };
}

(async () => {
  const b = await chromium.launch();
  try {
    // 1. HLS đi qua luồng tiếng AAC
    await fetch(BASE + '_clear');
    let { ctx, pg, errs } = await page(b);
    await pg.goto(BASE); await sleep(8000);
    let L = await log();
    ok(await pg.evaluate(() => ST.hls_aac === true), 'máy chủ báo có luồng tiếng AAC');
    ok(L.some(l => l.startsWith('GET /api/hls/sidecam_aac/index.m3u8')) && !L.some(l => l.startsWith('GET /api/hls/sidecam/index.m3u8')), 'H.265 qua HLS: dùng sidecam_aac (có tiếng)');
    ok(await pg.evaluate(() => LIVE.sidecam && LIVE.sidecam.state === 'live'), 'sidecam lên hình');
    ok(!errs.length, 'không lỗi JS' + (errs.length ? ': ' + errs.join(' | ') : ''));
    await ctx.close();

    // 2. Luồng AAC lỗi -> lần nối lại dùng luồng gốc
    await fetch(BASE + '_clear'); await fetch(BASE + '_noaac');
    ({ ctx, pg, errs } = await page(b));
    await pg.goto(BASE); await sleep(4000);
    await pg.evaluate(() => { const L = LIVE.sidecam; if (L && L.state !== 'live') { clearTimeout(L.to); } });
    for (let i = 0; i < 15 && !(await pg.evaluate(() => LIVE.sidecam && LIVE.sidecam.state === 'live')); i++) await sleep(1000);
    L = await log();
    ok(L.some(l => l.startsWith('GET /api/hls/sidecam_aac/index.m3u8')) && L.some(l => l.startsWith('GET /api/hls/sidecam/index.m3u8')), 'sidecam_aac lỗi -> chuyển sang luồng gốc sidecam');
    ok(await pg.evaluate(() => LIVE.sidecam && LIVE.sidecam.state === 'live' && AACBAD.has('sidecam')), 'vẫn lên hình (không tiếng), nhớ trong phiên');
    await ctx.close();

    // 3. Nhận đủ dữ liệu mà không giải mã được khung nào (Edge tắt tăng tốc đồ hoạ) -> báo cách sửa, không để màn đen
    await fetch(BASE + '_clear');
    ({ ctx, pg, errs } = await page(b, () => {
      Object.defineProperty(HTMLVideoElement.prototype, 'videoWidth', { get() { return 0; } });
      HTMLVideoElement.prototype.getVideoPlaybackQuality = () => ({ totalVideoFrames: 0, droppedVideoFrames: 0 });
    }));
    await pg.goto(BASE); await sleep(12000);
    const msg = await pg.evaluate(() => { const m = document.querySelector('#tile_sidecam .msg'); return { st: LIVE.sidecam && LIVE.sidecam.state, t: m && !m.classList.contains('hidden') ? m.textContent : '' }; });
    ok(msg.st === 'codec' && /tăng tốc đồ hoạ/.test(msg.t) && /HEVC Video Extensions/.test(msg.t), `màn đen: báo không giải mã được + cách sửa (${msg.st}: ${msg.t.slice(0, 80)}…)`);
    await ctx.close();

    // 4. Mạng yếu khi xem HD: netWatch gọi onBad; mạng tốt thì không
    await fetch(BASE + '_clear');
    ({ ctx, pg, errs } = await page(b));
    await pg.goto(BASE); await sleep(1500);
    const nw = (good, w) => pg.evaluate(([good, w]) => new Promise(res => {
      let d = 0, r = 0, l = 0, n = 0; const t0 = Date.now();
      const pc = { connectionState: 'connected', async getStats() { n++; const f = good || n < 4 ? 30 : 6; d += f; r += 100; l += good ? 0 : 1;
        return new Map([['v', { type: 'inbound-rtp', kind: 'video', framesDecoded: d, packetsReceived: r, packetsLost: l, freezeCount: 0 }]]); } };
      netWatch(pc, 'x', w, () => { pc.connectionState = 'closed'; res({ bad: true, ms: Date.now() - t0 }); });
      setTimeout(() => { pc.connectionState = 'closed'; res({ bad: false, ms: Date.now() - t0 }); }, 16000);
    }), [good, w]);
    let r = await nw(false, 'main');
    ok(r.bad && r.ms >= 6000 && r.ms <= 15000, `HD + khung hình tụt còn 1/5: tự hạ SD sau ${r.ms} ms`);
    r = await nw(true, 'main');
    ok(!r.bad, 'HD + mạng tốt: giữ HD');
    r = await nw(false, 'sub');
    ok(!r.bad, 'đang xem SD: không theo dõi');
    // tự hạ SD: ô lưới / màn 1 camera dùng luồng phụ; bấm HD lại thì bỏ
    const q = await pg.evaluate(() => { localStorage.tq_shopcam = 'main'; localStorage.fst_shopcam = 'main'; const a = [tq('shopcam'), fstOf('shopcam')];
      autoSd('shopcam', 'Garden'); const b = [tq('shopcam'), fstOf('shopcam')]; delete AUTOSD.shopcam; return { a, b, c: [tq('shopcam'), fstOf('shopcam')] }; });
    ok(q.a.join() === 'main,main' && q.b.join() === 'sub,sub' && q.c.join() === 'main,main', `tự hạ SD áp dụng cho ô và màn 1 camera (${JSON.stringify(q)})`);
    ok(/mạng yếu, tự chuyển sang SD/.test(await pg.$eval('#toast', e => e.textContent).catch(() => '')), 'báo cho người xem');
    ok(await pg.evaluate(() => REMOTE === false), 'mở bằng 127.0.0.1: coi là mạng nhà (đệm 250 ms)');
    ok(!errs.length, 'không lỗi JS' + (errs.length ? ': ' + errs.join(' | ') : ''));
    await ctx.close();
  } catch (e) { fails++; console.log('FAIL ngoại lệ: ' + e.message); }
  await b.close(); await fetch(BASE + '_clear');
  console.log(fails ? `CÓ ${fails} LỖI` : 'TẤT CẢ ĐẠT');
  process.exit(fails ? 1 : 0);
})();
