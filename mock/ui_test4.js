// HLS dự phòng cho H.265 (giả lập trình duyệt giải mã được hvc1 qua MSE nhưng WebRTC không có H.265)
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:'+(process.env.MOCK_PORT||8765);
let pass = 0, fail = 0;
const ok = (c, m) => { if (c) { pass++; console.log('PASS', m); } else { fail++; console.log('FAIL', m); } };
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.addInitScript(() => {
    const orig = MediaSource.isTypeSupported.bind(MediaSource);
    MediaSource.isTypeSupported = t => /hvc1|hev1/.test(t) ? true : orig(t);
    localStorage.maxlive = '9';
  });
  const pg = await ctx.newPage();
  const errs = []; pg.on('pageerror', e => errs.push(String(e)));
  await fetch(BASE + '/_clear');
  await pg.goto(BASE + '/');
  await pg.waitForTimeout(9000);
  const log = await (await fetch(BASE + '/_log')).json(); 
  ok(log.some(l => l.startsWith('GET /static/hls.min.js')), 'tải hls.js khi có camera H.265');
  ok(log.some(l => l.startsWith('GET /api/hls/sidecam_aac/index.m3u8')), 'sidecam (H.265) dùng HLS, qua luồng tiếng AAC');
  ok(!log.some(l => l === 'POST /api/whep/sidecam'), 'sidecam không thử WebRTC (trình duyệt không có H.265 WebRTC)');
  ok(log.some(l => l.startsWith('POST /api/whep/shopcam')), 'cam H.264 vẫn dùng WebRTC');
  const st = await pg.evaluate(() => ({ w: document.querySelector('#tile_sidecam video').videoWidth,
    hidden: document.querySelector('#tile_sidecam .msg').classList.contains('hidden'),
    tw: document.querySelector('#tile_tri video').videoWidth,
    ghost: [...document.querySelectorAll('#grid .tile.ghost[data-id="tri"] video')].map(v => !!v.srcObject),
    live: LIVE.sidecam && LIVE.sidecam.state }));
  ok(st.w === 640 && st.hidden && st.live === 'live', 'sidecam lên hình qua HLS: ' + JSON.stringify(st));
  // UI v3 chỉ phát ô đang hiện trên màn hình: cuộn tới camera nhiều góc rồi mới kiểm.
  await pg.evaluate(() => document.querySelector('#tile_tri').scrollIntoView({ block: 'start' }));
  await pg.waitForTimeout(4000);
  const st2 = await pg.evaluate(() => ({ tw: document.querySelector('#tile_tri video').videoWidth,
    ghost: [...document.querySelectorAll('#grid .tile.ghost[data-id="tri"] video')].map(v => !!v.srcObject) }));
  ok(st2.tw > 0 && st2.ghost.length > 0 && st2.ghost.every(Boolean), 'ô tách của camera HLS dùng chung luồng (captureStream): ' + JSON.stringify(st2));
  await pg.evaluate(() => window.scrollTo(0, 0));
  await pg.screenshot({ path: __dirname + '/11-hls.png' });
  // màn 1 camera
  await pg.evaluate(() => openFocus('sidecam'));
  await pg.waitForTimeout(5000);
  const f = await pg.evaluate(() => ({ w: document.querySelector('#focus video').videoWidth, hls: !!(FPC && FPC.hls),
    msg: document.querySelector('#focus .cmsg').classList.contains('hidden') }));
  ok(f.w === 640 && f.hls && f.msg, 'màn 1 camera phát HLS: ' + JSON.stringify(f));
  await pg.evaluate(() => closeFocus());
  await pg.waitForTimeout(500);
  // dừng ô: huỷ hls
  await pg.evaluate(() => stopLive('sidecam'));
  const s2 = await pg.evaluate(() => ({ src: document.querySelector('#tile_sidecam video').getAttribute('src'), L: !!LIVE.sidecam }));
  ok(!s2.src && !s2.L, 'dừng ô HLS thì huỷ luồng: ' + JSON.stringify(s2));
  ok(errs.length === 0, 'không lỗi JS: ' + errs.join(' | '));
  await b.close();
  console.log(`${pass} PASS, ${fail} FAIL`);
})();
