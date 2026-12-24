// PhoneNVR tự phát hiện người (Sửa camera › Nâng cao › Ảnh chuyển động): công tắc, khung giờ, khoảng cách, trạng thái, lưu.
// Server giả (mock/server.py). node tests/ui_live.js
const { chromium } = require('playwright');
let fails = 0;
const ok = (c, m) => { if (!c) fails++; console.log((c ? 'PASS ' : 'FAIL ') + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BASE = 'http://127.0.0.1:' + (process.env.MOCK_PORT || 8765) + '/';
const log = async () => (await (await fetch(BASE + '_log')).json());
const lastBody = async k => ((await log()).filter(x => x.startsWith('BODY ' + k + ' ')).pop() || '').slice(k.length + 6);
const vis = (pg, s) => pg.$eval(s, e => !e.closest('.hidden') && getComputedStyle(e).display !== 'none' && e.offsetParent !== null);
const txt = (pg, s) => pg.$eval(s, e => e.textContent);

async function run(b, W, H, tag) {
  console.log(`--- ${tag} ${W}x${H} ---`);
  await fetch(BASE + '_clear');
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, hasTouch: W <= 720 });
  const pg = await ctx.newPage();
  const errs = [];
  pg.on('pageerror', e => errs.push('pageerror: ' + e.message));
  pg.on('console', m => { if (m.type() === 'error' && !/404|502|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  pg.on('dialog', d => d.accept());
  await pg.goto(BASE); await pg.evaluate(() => { localStorage.clear(); localStorage.tab = 'live'; }); await pg.reload(); await sleep(1500);
  await pg.evaluate(() => go('set')); await sleep(200); await pg.evaluate(() => spShow('cams', false)); await sleep(300);

  await pg.evaluate(() => editCam('shopcam')); await sleep(300);
  await pg.click('#f_advgo'); await sleep(200);
  ok(!(await pg.$eval('#f_live', e => e.checked)), 'mặc định tắt');
  ok(!(await vis(pg, '#f_lh1')) && !(await vis(pg, '#f_sgap')), 'tắt: ẩn khung giờ, khoảng cách');
  ok(/0,3 nhân/.test(await txt(pg, '#pg_adv')) && /không ghi video/.test(await txt(pg, '#pg_adv')), 'chú thích: chi phí CPU, chỉ lưu ảnh');
  await pg.$eval('#f_live', e => e.click()); await sleep(50);
  ok(await vis(pg, '#f_lh1') && await vis(pg, '#f_lh2') && await vis(pg, '#f_sgap'), 'bật: hiện khung giờ + khoảng cách');
  ok(!(await vis(pg, '#f_sq')), 'không hiện "Chất lượng ảnh" (chỉ cho camera SDK)');
  ok(/PhoneNVR tự phát hiện người/.test(await txt(pg, '#f_advsum')), 'tóm tắt Nâng cao có "PhoneNVR tự phát hiện người"');
  await pg.fill('#f_lh1', '22:00'); await pg.fill('#f_lh2', '06:00'); await pg.fill('#f_sgap', '20');
  ok(await pg.$eval('#dlg', d => d.scrollWidth <= d.clientWidth + 1), 'hộp sửa camera không tràn ngang');
  if (W <= 720) { await pg.$eval('#f_live', e => e.scrollIntoView({ block: 'center' })); await pg.screenshot({ path: `${process.argv[2] || '/tmp'}/${tag}-live-edit.png` }).catch(() => {}); }
  await pg.click('#cform button[type=submit]'); await sleep(600);
  let cb = JSON.parse(await lastBody('/api/cameras') || '{}');
  ok(cb.live_detect === true && cb.live_hours === '22:00-06:00' && cb.snap_gap === 20, 'lưu: live_detect, live_hours, snap_gap: ' + JSON.stringify({ l: cb.live_detect, h: cb.live_hours, g: cb.snap_gap }));
  await pg.evaluate(() => refresh()); await sleep(500);
  await pg.evaluate(() => editCam('shopcam')); await sleep(300); await pg.click('#f_advgo'); await sleep(200);
  ok(await pg.$eval('#f_live', e => e.checked) && (await pg.$eval('#f_lh1', e => e.value)) === '22:00', 'mở lại: điền sẵn');
  ok(/đang theo dõi/.test(await txt(pg, '#f_livest')) && /2 lần có người/.test(await txt(pg, '#f_livest')), 'trạng thái: ' + await txt(pg, '#f_livest'));
  await pg.fill('#f_lh2', '');
  await pg.$eval('#f_live', e => e.click());
  await pg.click('#cform button[type=submit]'); await sleep(600);
  cb = JSON.parse(await lastBody('/api/cameras') || '{}');
  ok(cb.live_detect === false && cb.live_hours === '', 'tắt + thiếu giờ kết thúc: gửi false, khung giờ trống');
  ok(errs.length === 0, 'không lỗi JS: ' + errs.join(' | '));
  await ctx.close();
}

(async () => {
  const b = await chromium.launch();
  try {
    await run(b, 1280, 800, 'máy tính');
    await run(b, 390, 844, 'điện thoại');
  } finally { await b.close(); }
  console.log(fails ? `CÓ ${fails} TEST LỖI` : 'TẤT CẢ ĐẠT');
  process.exit(fails ? 1 : 0);
})();
